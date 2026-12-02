"""Source attribution is assigned by code, never by the language model."""
import concurrent.futures, hashlib, json, re, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from difflib import SequenceMatcher

class ArticleText(HTMLParser):
    def __init__(self):super().__init__();self.depth=0;self.active=[];self.buffers=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('br','img','hr','input','meta','link','source','wbr','area','embed','param','track','col'):return
        self.depth+=1
        attrs=dict(attrs);classes=attrs.get('class','').split()
        if set(classes).intersection({'entry-content','post-content','post_content','article','article-content','article__content','content_body'}):
            self.buffers.append([]);self.active.append((self.depth,self.buffers[-1]))
        if tag in ('script','style','nav','footer'):self.skip+=1
    def handle_endtag(self,tag):
        if tag in ('script','style','nav','footer'):self.skip=max(0,self.skip-1)
        self.active=[x for x in self.active if x[0]<self.depth];self.depth=max(0,self.depth-1)
    def handle_data(self,data):
        if not self.skip:
            for _,buf in self.active:buf.append(data)
def article_text(html,plain):
    p=ArticleText();p.feed(html)
    candidates=[re.sub(r'\s+',' ',' '.join(b)).strip() for b in p.buffers]
    good=[c for c in candidates if len(c)>=150]
    if good:return max(good,key=len)[:16000]
    match=re.search(r'<article\b[^>]*>(.*?)</article>',html,re.I|re.S) or re.search(r'<main\b[^>]*>(.*?)</main>',html,re.I|re.S)
    return plain(match.group(1) if match else html)[:16000]

REGISTRY=[
 ('OpenAI 官方','https://openai.com/news/rss.xml','official'),
 ('Google DeepMind 官方','https://deepmind.google/blog/rss.xml','official'),
 ('Google AI 官方','https://blog.google/technology/ai/rss/','official'),
 ('Google Research','https://research.google/blog/rss/','official'),
 ('MIT News AI','https://news.mit.edu/rss/topic/artificial-intelligence2','official'),
 ('Microsoft Research','https://www.microsoft.com/en-us/research/feed/','official'),
 ('NVIDIA 官方','https://blogs.nvidia.com/feed/','official'),
 ('Hugging Face 技术社区','https://huggingface.co/blog/feed.xml','research'),
 ('arXiv AI 预印本','https://export.arxiv.org/rss/cs.AI','research'),
 ('量子位','https://www.qbitai.com/feed','media'),
 ('IT之家','https://www.ithome.com/rss/','media')]
TOPICS=['大模型','开源生态','AI 应用','前沿研究','AI 编程']
KEYWORD_ALIASES={'交通':('交通','traffic','transportation','autonomous vehicle','autonomous driving','self-driving','parking','road network','自动驾驶','停车','出行','logistics','物流','车辆','红灯','绿灯','公交','车路云','拥堵','无人驾驶','traffic light','road safety','mobility')}

def keyword_passages(text,keywords):
    terms=[t for word,aliases in KEYWORD_ALIASES.items() if word in keywords for t in aliases]
    result=[]
    for sentence in re.split(r'(?<=[.!?。！？])\s*',text):
        positions=[sentence.lower().find(t) for t in terms if t in sentence.lower()]
        if positions:
            start=max(0,min(positions)-80) if len(sentence)>300 else 0
            result.append(sentence[start:start+280].strip())
    return result[:8]
def canonical(url):
    p=urlsplit(url);query=[(k,v) for k,v in parse_qsl(p.query) if not k.startswith('utm_') and k not in ('ref','source','oc')]
    path=p.path.rstrip('/')
    if p.hostname in ('arxiv.org','export.arxiv.org'):path=re.sub(r'v\d+$','',path)
    return urlunsplit(('https',p.netloc.lower(),path,urlencode(query),''))
def authority(url):
    host=(urlsplit(url).hostname or '').lower()
    if host in ('arxiv.org','export.arxiv.org'):return 2,'研究预印本 · 未同行评审'
    if host=='huggingface.co':return 2,'技术社区'
    if any(host==d or host.endswith('.'+d) for d in ('openai.com','deepmind.google','blog.google','research.google','microsoft.com','nvidia.com','anthropic.com','baidu.com','alibabacloud.com','aliyun.com')) or host.endswith(('.gov.cn','.gov','.ac.cn','.edu')):
        return 1,'官方 / 机构原始发布'
    return 3,'媒体 / 其他来源'
def stamp(value):
    try:d=parsedate_to_datetime(value)
    except (ValueError,TypeError):d=datetime.fromisoformat(value.replace('Z','+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
def parse_feed(raw,url,days,plain):
    root=ET.fromstring(raw);now=datetime.now(timezone.utc);cutoff=now-timedelta(days=days);result=[]
    atom={'a':'http://www.w3.org/2005/Atom'}
    nodes=root.findall('.//item') or root.findall('a:entry',atom)
    channel=root.findtext('./channel/title') or root.findtext('a:title',namespaces=atom) or urlsplit(url).hostname
    for n in nodes[:500]:
        is_atom=n.tag.endswith('}entry')
        title=n.findtext('a:title' if is_atom else 'title',default='',namespaces=atom)
        date=n.findtext('a:published' if is_atom else 'pubDate',default='',namespaces=atom) or n.findtext('a:updated',default='',namespaces=atom)
        try:d=stamp(date)
        except (ValueError,TypeError,OverflowError):continue
        if not cutoff<=d<=now+timedelta(minutes=10):continue
        if is_atom:
            links=n.findall('a:link',atom);link=next((l.get('href','') for l in links if l.get('rel','alternate')=='alternate'),'')
            content=n.findtext('a:summary',default='',namespaces=atom) or n.findtext('a:content',default='',namespaces=atom)
        else:
            link=n.findtext('link','');content=max([n.findtext('description',''),n.findtext('{http://purl.org/rss/1.0/modules/content/}encoded','')],key=len)
        if not link.startswith(('https://','http://')):continue
        excerpt=plain(content)[:2200];rank,label=authority(link)
        level='headline_only' if urlsplit(url).hostname=='news.google.com' or len(excerpt)<150 else 'rss_summary'
        result.append({'title':plain(title),'url':link,'published_at':d.isoformat(),'excerpt':excerpt,'source_name':channel,'source_rank':rank,'source_label':label,'evidence_level':level,'outside_24h':d<now-timedelta(days=1)})
    return result

class SourceClient:
    def __init__(self,fetch,plain,cache):self.fetch=fetch;self.plain=plain;self.cache=Path(cache);self.hits=0
    def text(self,url,ttl=600):
        self.cache.mkdir(parents=True,exist_ok=True);p=self.cache/(hashlib.sha256(url.encode()).hexdigest()+'.json')
        try:
            data=json.loads(p.read_text(encoding='utf-8'))
            if time.time()-data['saved']<ttl:self.hits+=1;return data['text']
        except (OSError,ValueError,KeyError):pass
        text=self.fetch(url)
        if len(text.strip())>150:
            temp=p.with_suffix('.tmp');temp.write_text(json.dumps({'saved':time.time(),'text':text},ensure_ascii=False),encoding='utf-8');temp.replace(p)
        return text
    def feeds(self,days=1,group='official',query=''):
        selected=[x for x in REGISTRY if group=='all' or x[2]==group]
        if not selected:raise ValueError('source_group must be official, research, media, or all')
        return self.collect([(name,url) for name,url,_ in selected],days,query)
    def collect(self,feeds,days,query=''):
        items=[];errors=[];success=0
        def get(pair):return parse_feed(self.text(pair[1]),pair[1],days,self.plain)
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            jobs={pool.submit(get,p):p for p in feeds}
            for f in concurrent.futures.as_completed(jobs):
                try:items.extend(f.result());success+=1
                except Exception as e:errors.append({'source':jobs[f][0],'error':type(e).__name__})
        if not success:raise RuntimeError('所有请求的新闻源不可用，请换来源重试。'+json.dumps(errors))
        terms=[t.lower() for t in re.split(r'[,，\s]+',query) if t]
        terms=list(dict.fromkeys(terms+[alias for word,aliases in KEYWORD_ALIASES.items() if word in query for alias in aliases]))
        def score(i):
            txt=(i['title']+' '+i['excerpt']).lower();hits=sum(t in txt for t in terms)
            return (-hits,i['source_rank'], -stamp(i['published_at']).timestamp())
        unique={canonical(i['url']):i for i in items};ranked=sorted(unique.values(),key=score);dedup=[]
        for i in ranked:
            title=re.sub(r'\W','',i['title'].lower())
            if any(SequenceMatcher(None,title,re.sub(r'\W','',j['title'].lower())).ratio()>.86 for j in dedup):continue
            dedup.append(i)
        return {'items':dedup[:30],'errors':errors,'source_count':success,'candidate_count':len(unique),'cache_hits':self.hits}
    def research(self,query,days):
        if len(query)>250:raise ValueError('query too long')
        start=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y%m%d0000');end=datetime.now(timezone.utc).strftime('%Y%m%d2359')
        search='('+query+') AND submittedDate:['+start+' TO '+end+']'
        url='https://export.arxiv.org/api/query?'+urlencode({'search_query':search,'start':0,'max_results':40,'sortBy':'submittedDate','sortOrder':'descending'})
        return self.collect([('arXiv 定向论文检索',url)],days)
