import json, os, sqlite3, threading, uuid, time, smtplib, ssl
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from email.message import EmailMessage
from contextlib import asynccontextmanager, contextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from agent import Agent, ROOT

BASE=Path(__file__).parent
load_dotenv(BASE/'.env')
DB=BASE/'data'/'brief.db'; DB.parent.mkdir(exist_ok=True)
LOCK=threading.Lock(); STOP=threading.Event()
def now(): return datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally: c.close()
def init():
    with db() as c: c.executescript((BASE/'schema.sql').read_text(encoding='utf-8'))
init()
class Preferences(BaseModel):
    name:str=Field(default='探索者',max_length=40)
    role:str=Field(default='开发者',max_length=60)
    topics:list[str]=Field(default=['大模型','开源生态'],max_length=8)
    keywords:str=Field(default='',max_length=200)
    exclude:str=Field(default='',max_length=200)
    count:int=Field(default=5,ge=1,le=10)
    email:str=Field(default='',max_length=200)
    time:str=Field(default='08:30',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    enabled:bool=False
def preferences():
    with db() as c: row=c.execute('SELECT payload FROM settings WHERE id=1').fetchone()
    return json.loads(row[0]) if row else Preferences().model_dump()
def configured(): return all(os.getenv(k) for k in ('LLM_BASE_URL','LLM_API_KEY','LLM_MODEL'))
def add_log(rid,event):
    with db() as c:
        logs=json.loads(c.execute('SELECT logs FROM runs WHERE id=?',(rid,)).fetchone()[0]); logs.append(event)
        c.execute('UPDATE runs SET logs=? WHERE id=?',(json.dumps(logs,ensure_ascii=False),rid))
def save(rid,mode,items):
    did=str(uuid.uuid4()); stamp=now()
    with db() as c: c.execute('INSERT INTO digests(id,run_id,created_at,mode,payload) VALUES(?,?,?,?,?)',(did,rid,stamp,mode,json.dumps(items,ensure_ascii=False)))
    ROOT.mkdir(parents=True,exist_ok=True)
    (ROOT/(did+'.md')).write_text(json.dumps({'date':stamp,'items':items},ensure_ascii=False,indent=2),encoding='utf-8')
    return did
def deliver(did,p):
    if not all(os.getenv(k) for k in ('SMTP_HOST','SMTP_FROM')): raise ValueError('SMTP 未配置，简报已保存但未发送')
    with db() as c:
        row=c.execute('SELECT * FROM digests WHERE id=?',(did,)).fetchone()
        if row['delivery']!='not_sent': return
        c.execute("UPDATE digests SET delivery='sending' WHERE id=?",(did,))
    try:
        items=json.loads(row['payload']); msg=EmailMessage(); msg['Subject']='知更 · 每日 AI 简报'; msg['From']=os.environ['SMTP_FROM']; msg['To']=p['email']
        msg['Message-ID']='<'+did+'@ai-brief.local>'
        msg.set_content('\n\n'.join(i['title']+'\n'+i['summary']+'\n'+i['url'] for i in items) or '最近24小时没有符合偏好的新闻。')
        host=os.environ['SMTP_HOST']; port=int(os.getenv('SMTP_PORT','587'))
        if os.getenv('SMTP_SSL','false').lower()=='true': server=smtplib.SMTP_SSL(host,port,timeout=20,context=ssl.create_default_context())
        else:
            server=smtplib.SMTP(host,port,timeout=20); server.starttls(context=ssl.create_default_context())
        with server:
            if os.getenv('SMTP_USER'): server.login(os.environ['SMTP_USER'],os.environ.get('SMTP_PASSWORD',''))
            server.send_message(msg)
        status='sent'
    except Exception:
        status='unknown'
        raise
    finally:
        with db() as c: c.execute('UPDATE digests SET delivery=? WHERE id=?',(status,did))
def work(rid,mode,p):
    try:
        if mode=='demo':
            items=json.loads((BASE/'dist'/'demo.json').read_text(encoding='utf-8'))
            words=[w.strip().lower() for w in p['keywords'].replace('，',',').split(',') if w.strip()]
            excluded=[w.strip().lower() for w in p['exclude'].replace('，',',').split(',') if w.strip()]
            items=[i for i in items if (not p['topics'] or i['topic'] in p['topics']) and (not words or any(w in json.dumps(i,ensure_ascii=False).lower() for w in words)) and not any(w in json.dumps(i,ensure_ascii=False).lower() for w in excluded)][:p['count']]
            add_log(rid,{'tool':'demo_fixture','status':'ok','result':'读取本地示例并按偏好筛选；未调用模型、搜索或邮件服务','elapsed_ms':0})
            save(rid,mode,items)
        else:
            did=Agent(p,lambda e:add_log(rid,e),lambda items:save(rid,mode,items)).run()
            if p['enabled']:
                try: deliver(did,p); add_log(rid,{'tool':'mail_delivery','status':'ok','result':'邮件服务已接受投递'})
                except Exception as e: add_log(rid,{'tool':'mail_delivery','status':'error','result':str(e)[:200]})
        with db() as c: c.execute("UPDATE runs SET status='completed' WHERE id=?",(rid,))
    except Exception as e:
        with db() as c: c.execute("UPDATE runs SET status='failed',error=? WHERE id=?",(str(e)[:300],rid))
    finally: LOCK.release()
def begin(mode,day=None):
    if mode=='live' and not configured(): raise HTTPException(400,'请先在 .env 配置模型地址、密钥和模型名')
    if not LOCK.acquire(blocking=False): raise HTTPException(409,'已有任务运行中')
    rid=str(uuid.uuid4())
    try:
        with db() as c:
            if day: c.execute('INSERT INTO schedule_days VALUES(?,?)',(day,rid))
            c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',(rid,now(),mode,'running'))
        threading.Thread(target=work,args=(rid,mode,preferences()),daemon=True).start()
    except Exception: LOCK.release(); raise
    return {'id':rid}
def scheduler():
    while not STOP.wait(30):
        p=preferences(); current=datetime.now(ZoneInfo('Asia/Shanghai')); day=current.date().isoformat()
        if p['enabled'] and configured() and current.strftime('%H:%M')>=p['time']:
            with db() as c: exists=c.execute('SELECT 1 FROM schedule_days WHERE day=?',(day,)).fetchone()
            if not exists:
                try: begin('live',day)
                except (HTTPException,sqlite3.IntegrityError): pass
@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute("UPDATE runs SET status='failed',error='服务重启中断了任务，请重新生成' WHERE status='running'")
        c.execute("UPDATE digests SET delivery='unknown' WHERE delivery='sending'")
    STOP.clear(); thread=threading.Thread(target=scheduler,daemon=True); thread.start()
    yield
    STOP.set(); thread.join(timeout=1)
app=FastAPI(title='知更 AI Brief',lifespan=lifespan)
@app.get('/api/status')
def status(): return {'live_ready':configured(),'smtp_ready':bool(os.getenv('SMTP_HOST') and os.getenv('SMTP_FROM')),'local_only':True}
@app.get('/api/preferences')
def get_preferences(): return preferences()
@app.put('/api/preferences')
def put_preferences(p:Preferences):
    if p.enabled and (not p.email or '@' not in p.email or '\n' in p.email or '\r' in p.email): raise HTTPException(400,'开启订阅前请填写有效邮箱')
    with db() as c: c.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(p.model_dump_json(),))
    return p
class RunRequest(BaseModel):
    mode:str=Field(default='demo',pattern='^(demo|live)$')
@app.post('/api/runs')
def create_run(request:RunRequest): return begin(request.mode)
@app.get('/api/runs')
def list_runs():
    with db() as c: rows=c.execute('SELECT * FROM runs ORDER BY created_at DESC LIMIT 30').fetchall()
    return [{**dict(r),'logs':json.loads(r['logs'])} for r in rows]
@app.get('/api/digests')
def list_digests():
    with db() as c: rows=c.execute('SELECT * FROM digests ORDER BY created_at DESC LIMIT 60').fetchall()
    return [{**dict(r),'items':json.loads(r['payload'])} for r in rows]
app.mount('/',StaticFiles(directory=BASE/'dist',html=True),name='frontend')
