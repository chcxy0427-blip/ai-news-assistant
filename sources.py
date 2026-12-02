"""Source attribution is assigned by code, never by the language model."""
import concurrent.futures, hashlib, json, re, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode,urljoin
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

# Expanded in v0.4 with Chinese technical communities and publishers. Every entry is
# a real RSS/Atom endpoint, because institutional sites rarely expose feeds and their
# HTML index pages are frequently script-generated or bot-protected.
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
 ('开源中国技术社区','https://www.oschina.net/news/rss','research'),
 ('量子位','https://www.qbitai.com/feed','media'),
 ('雷峰网','https://www.leiphone.com/feed','media'),
 ('极客公园','https://www.geekpark.net/rss','media'),
 ('爱范儿','https://www.ifanr.com/feed','media'),
 ('IT之家','https://www.ithome.com/rss/','media')]

TOPICS=['大模型','开源生态','AI 应用','前沿研究','AI 编程']

# Query expansion is deterministic and shared by ranking, the candidate pool and the
# tool descriptions. The model never invents these aliases at save time.
KEYWORD_ALIASES={
 '交通':('交通','traffic','transportation','autonomous vehicle','autonomous driving','self-driving','parking','road network','自动驾驶','智驾','智能驾驶','辅助驾驶','停车','出行','logistics','物流','车辆','红灯','绿灯','公交','车路云','拥堵','无人驾驶','无人车','无人配送','智能座舱','端到端','robotaxi','traffic light','road safety','mobility'),
 '大模型':('大模型','大语言模型','语言模型','基础模型','llm','large language model','foundation model','多模态模型','多模态','reasoning model','推理模型'),
 '开源生态':('开源','open source','open-source','开放权重','open weights','hugging face','github','模型权重'),
 'AI 应用':('智能体','agent','agentic','助手','assistant','copilot','落地','企业应用','工作流'),
 '前沿研究':('论文','paper','预印本','preprint','benchmark','基准','评测','实验'),
 'AI 编程':('编程','代码生成','coding','code generation','codex','copilot','ide','开发者工具','code review','程序')}

# Original publishers and public institutions whose own pages outrank coverage that
# merely reports on them.
OFFICIAL_HOSTS=('openai.com','deepmind.google','blog.google','research.google','microsoft.com','nvidia.com','anthropic.com','ai.meta.com','meta.com','x.ai','mistral.ai','cohere.com','stability.ai','runwayml.com','baidu.com','alibabacloud.com','aliyun.com','huawei.com','tencent.com','bytedance.com','jd.com','xiaomi.com','zhipuai.cn','zhipuai.com','moonshot.cn','moonshotai.cn','baichuan-ai.com','minimaxi.com','minimax.io','sensetime.com','stepfun.com','01.ai','deepseek.com','iflytek.com','modelbest.cn','shlab.org.cn','baai.ac.cn','caict.ac.cn','cas.cn','ict.ac.cn','tsinghua.edu.cn','pku.edu.cn','ustc.edu.cn','zhejiang.edu.cn','fudan.edu.cn','sjtu.edu.cn','nju.edu.cn')
COMMUNITY_HOSTS=('huggingface.co','github.com','gitee.com','oschina.net','infoq.cn','stackoverflow.com')

def host_matches(host,domains):return any(host==d or host.endswith('.'+d) for d in domains)
def authority(url):
    host=(urlsplit(url).hostname or '').lower()
    if host_matches(host,('arxiv.org',)):return 2,'研究预印本 · 未同行评审'
    if host_matches(host,COMMUNITY_HOSTS):return 2,'技术社区'
    if host_matches(host,OFFICIAL_HOSTS) or host.endswith(('.gov.cn','.gov','.ac.cn','.edu.cn','.edu')):return 1,'官方 / 机构原始发布'
    return 3,'媒体 / 其他来源'

def expand_terms(text):
    """Split a keyword string and add deterministic aliases for recognised topics."""
    raw=[t.strip().lower() for t in re.split(r'[,，、;；/\s]+',text or '') if t.strip()]
    out=list(dict.fromkeys(raw))
    low=(text or '').lower()
    for word,aliases in KEYWORD_ALIASES.items():
        if word.lower() in low or aliases[0] in low:out.extend(aliases)
    return list(dict.fromkeys(out))
def relevance(text,keywords='',topics=None):
    """Deterministic keyword relevance used for ranking and candidate filtering."""
    low=(text or '').lower()
    terms=expand_terms(' '.join([keywords or '',' '.join(topics or [])]))
    matched=[t for t in terms if len(t)>1 and t in low]
    return {'hits':len(matched),'matched':matched[:8]}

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
def stamp(value):
    try:d=parsedate_to_datetime(value)
    except (ValueError,TypeError):d=datetime.fromisoformat(value.replace('Z','+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

def _local(tag):return tag.rsplit('}',1)[-1].lower()
def _kids(node,name):return [c for c in list(node) if _local(c.tag)==name]
def _text(node,*names):
    for name in names:
        for child in _kids(node,name):
            value=''.join(child.itertext()).strip()
            if value:return value
    return ''
def parse_feed(raw,url,days,plain):
    """Parse RSS 2.0, RSS 1.0/RDF and Atom; dates are validated, never inferred."""
    root=ET.fromstring(raw);now=datetime.now(timezone.utc);cutoff=now-timedelta(days=days);result=[]
    nodes=[n for n in root.iter() if _local(n.tag) in ('item','entry')]
    channel=root.findtext('./channel/title') or ''.join(_text(root,'title'))
    for n in nodes[:500]:
        title=_text(n,'title')
        date=_text(n,'pubdate','published','updated','date')
        try:d=stamp(date)
        except (ValueError,TypeError,OverflowError):continue
        if not cutoff<=d<=now+timedelta(minutes=10):continue
        links=[c for c in _kids(n,'link')]
        link=''
        alternate=[c for c in links if c.get('href') and c.get('rel','alternate')=='alternate']
        if alternate:link=alternate[0].get('href','')
        elif links and links[0].get('href'):link=links[0].get('href','')
        elif links:link=''.join(links[0].itertext()).strip()
        if not link:link=_text(n,'guid')
        if not link.startswith(('https://','http://')):continue
        content=max([_text(n,'description'),_text(n,'summary'),_text(n,'content'),_text(n,'encoded')],key=len)
        excerpt=plain(content)[:2200];rank,label=authority(link)
        level='headline_only' if urlsplit(url).hostname=='news.google.com' or len(excerpt)<150 else 'rss_summary'
        result.append({'title':plain(title),'url':link,'published_at':d.isoformat(),'excerpt':excerpt,'source_name':channel or urlsplit(url).hostname,'source_rank':rank,'source_label':label,'evidence_level':level,'outside_24h':d<now-timedelta(days=1)})
    return result

class AnchorParser(HTMLParser):
    def __init__(self):super().__init__();self.links=[];self.href=None;self.buffer=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href')
            if href:self.href=href;self.buffer=[]
    def handle_data(self,data):
        if self.href is not None:self.buffer.append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.href is not None:
            self.links.append((self.href,re.sub(r'\s+',' ',''.join(self.buffer)).strip()))
            self.href=None;self.buffer=[]

def official_links(html,base,limit=6):
    """Links from a report to the original publisher or institution it cites."""
    p=AnchorParser();p.feed(html or '')
    seen=set();out=[]
    for href,text in p.links:
        url=urljoin(base,href).split('#')[0]
        if urlsplit(url).scheme not in ('http','https'):continue
        rank,label=authority(url)
        if rank!=1:continue
        key=canonical(url)
        if key in seen:continue
        seen.add(key)
        out.append({'url':url,'title':text[:120],'source_rank':rank,'source_label':label})
        if len(out)>=limit:break
    return out

def _norm_title(title):return re.sub(r'\W','',(title or '').lower())
def title_grams(title):
    normalized=_norm_title(title)
    return {normalized[i:i+3] for i in range(max(0,len(normalized)-2))}
def same_event(title_a,title_b):
    """Cheap event identity: near-identical or heavily overlapping headlines."""
    a,b=_norm_title(title_a),_norm_title(title_b)
    if not a or not b:return False
    if a==b:return True
    if min(len(a),len(b))<12:return False
    if SequenceMatcher(None,a,b).ratio()>0.85:return True
    grams_a,grams_b=title_grams(title_a),title_grams(title_b)
    if not grams_a or not grams_b:return False
    return len(grams_a&grams_b)/max(1,min(len(grams_a),len(grams_b)))>0.7
def suggest_queries(topics,keywords,limit=8):
    """Deterministic query matrix so the model does not have to invent searches."""
    words=[w.strip() for w in re.split(r'[,，、;；/\s]+',keywords or '') if w.strip()]
    topics=[t for t in (topics or []) if t]
    out=[]
    for word in words:
        for topic in topics[:2]:out.append(word+' '+topic)
        out.append(word+' AI 应用')
        out.append(word+' 典型案例')
        out.append(word+' 最新进展')
    for topic in topics[:2]:
        out.append(topic+' 开源 发布')
    if '交通' in words and '大模型' in topics:
        out.insert(0,'自动驾驶 大模型');out.insert(1,'智驾 端到端 模型')
    deduped=[]
    for query in out:
        if query not in deduped:deduped.append(query)
    return deduped[:limit]


class SourceClient:
    def __init__(self,fetch,plain,cache):
        self.fetch=fetch;self.plain=plain;self.cache=Path(cache);self.hits=0;self.health={};self.errors=[]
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
    def collect(self,feeds,days,query='',limit=30):
        items=[];errors=[];success=0
        def get(pair):
            started=time.monotonic()
            try:
                rows=parse_feed(self.text(pair[1]),pair[1],days,self.plain)
                self.health[pair[0]]={'ok':True,'items':len(rows),'elapsed_ms':int((time.monotonic()-started)*1000),'checked_at':datetime.now(timezone.utc).isoformat(),'error':''}
                return rows
            except Exception as e:
                self.health[pair[0]]={'ok':False,'items':0,'elapsed_ms':int((time.monotonic()-started)*1000),'checked_at':datetime.now(timezone.utc).isoformat(),'error':type(e).__name__}
                raise
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            jobs={executor.submit(get,pair):pair for pair in feeds}
            for future in concurrent.futures.as_completed(jobs):
                try:items.extend(future.result());success+=1
                except Exception as e:
                    error={'source':jobs[future][0],'error':type(e).__name__}
                    errors.append(error);self.errors.append(error)
        if not success:raise RuntimeError('所有请求的新闻源不可用，请换来源重试。'+json.dumps(errors))
        terms=expand_terms(query)
        def score(item):
            hit=relevance(item['title']+' '+item.get('excerpt',''),query)['hits']
            return (-hit,item['source_rank'],-stamp(item['published_at']).timestamp())
        unique={canonical(i['url']):i for i in items};ranked=sorted(unique.values(),key=score);dedup=[]
        for i in ranked:
            title=_norm_title(i['title'])
            if any(SequenceMatcher(None,title,_norm_title(j['title'])).ratio()>.86 for j in dedup):continue
            dedup.append(i)
        return {'items':dedup[:limit],'errors':errors,'source_count':success,'candidate_count':len(unique),'cache_hits':self.hits,'source_health':self.health_rows()}
    def health_rows(self):return [{'name':k,**v} for k,v in sorted(self.health.items())]
    def research(self,query,days):
        if len(query)>250:raise ValueError('query too long')
        start=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y%m%d0000');end=datetime.now(timezone.utc).strftime('%Y%m%d2359')
        search='('+query+') AND submittedDate:['+start+' TO '+end+']'
        url='https://export.arxiv.org/api/query?'+urlencode({'search_query':search,'start':0,'max_results':40,'sortBy':'submittedDate','sortOrder':'descending'})
        return self.collect([('arXiv 定向论文检索',url)],days,query)
