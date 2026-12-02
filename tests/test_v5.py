import json,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch,MagicMock
import agent,sources,pool,test_app
from pool import CandidatePool

def now():return datetime.now(timezone.utc).isoformat()

class FakeResponse:
    def __init__(self,data):self.data=data
    def read(self,*args):return self.data
    def __enter__(self):return self
    def __exit__(self,*args):return False

class GoogleResolveTests(unittest.TestCase):
    def test_signature_and_garturl_parsing(self):
        html='<c-wiz data-n-a-sg="SIG123" data-n-a-ts="1700000000"></c-wiz>'
        self.assertEqual(agent.google_signature(html),('SIG123','1700000000'))
        self.assertEqual(agent.google_signature('<div></div>'),('',''))
        body=')]}\'\n[["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://www.qbitai.com/2026/12/a.html\\",1]"]]'
        self.assertEqual(agent.garturl_from_response(body),'https://www.qbitai.com/2026/12/a.html')
        escaped='[["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://finance.sina.cn/a/b?vt\\u003d4\\",1]"]]'
        self.assertEqual(agent.garturl_from_response(escaped),'https://finance.sina.cn/a/b?vt=4')
        doubled='[["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://finance.sina.cn/a/b?vt\\\\u003d4\\",1]"]]'
        self.assertEqual(agent.garturl_from_response(doubled),'https://finance.sina.cn/a/b?vt=4')
        self.assertEqual(agent.garturl_from_response('nothing'),'')
    def test_resolve_reads_publisher_url(self):
        a=agent.Agent({'count':1},lambda e:None,lambda items:'x')
        page='<div data-n-a-sg="S" data-n-a-ts="1"></div>'
        reply=FakeResponse(')]}\'\n[["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://www.qbitai.com/2026/12/a.html\\",1]"]]'.encode())
        with patch.object(a,'client') as client,patch('agent.urllib.request.build_opener') as opener,patch('agent.public_url',return_value='ok'):
            client.text.return_value=page
            opener.return_value.open.return_value=reply
            url=a.resolve_google('https://news.google.com/rss/articles/ABC123?hl=zh-CN')
        self.assertEqual(url,'https://www.qbitai.com/2026/12/a.html')
    def test_non_google_url_is_returned_as_is(self):
        a=agent.Agent({'count':1},lambda e:None,lambda items:'x')
        self.assertEqual(a.resolve_google('https://openai.com/index/x'),'https://openai.com/index/x')

class HydrateTests(unittest.TestCase):
    def test_headline_only_google_item_gets_body(self):
        a=agent.Agent({'count':1},lambda e:None,lambda items:'x')
        item={'url':'https://news.google.com/rss/articles/ABC','title':'自动驾驶','evidence_level':'headline_only','source_rank':3}
        a.sources[item['url']]=item
        body='<article>'+('自动驾驶大模型测试内容。'*30)+'</article>'
        with patch.object(a,'resolve_google',return_value='https://www.qbitai.com/a.html'),patch.object(a.client,'text',return_value=body):
            a.hydrate([item])
        self.assertEqual(item['evidence_level'],'article_body')
        self.assertIn(item['url'],a.evidence)
        self.assertEqual(item['resolved_url'],'https://www.qbitai.com/a.html')

class RelaxTests(unittest.TestCase):
    def build(self,relax=True):
        a=agent.Agent({'count':1,'keywords':'交通','topics':['大模型'],'relax_when_short':relax},lambda e:None,lambda items:'saved')
        a.retrieved=True;a.attempted_groups={'official','all'};a.max_days=7
        a.attempts={('fetch_feeds',1,'official',''),('fetch_feeds',7,'all',''),('search_news',7,'official','交通')}
        url='https://www.ithome.com/1.htm'
        a.sources[url]={'published_at':now(),'source_name':'IT之家','evidence_level':'article_body'}
        a.evidence[url]='南京公交上线AI大模型调度，覆盖多条线路。'
        return a,{'title':'公交AI调度上线','summary':'公交线路使用 AI 模型调度。','url':url,'published_at':'x','topic':'AI 应用','relevance':'面向交通方向的开发者可以了解大模型在公交调度中的用法。','supporting_quote':a.evidence[url]}
    def test_topic_weak_item_is_accepted_and_marked(self):
        a,item=self.build();a.execute('save_digest',{'items':[item]})
        self.assertEqual(item['match_tier'],'related');self.assertEqual(a.meta['relaxed_count'],1)
    def test_relax_disabled_rejects_topic_mismatch(self):
        a,item=self.build(relax=False)
        with self.assertRaisesRegex(ValueError,'Topic is outside'):a.execute('save_digest',{'items':[item]})
    def test_relaxed_item_still_needs_ai_evidence(self):
        a,item=self.build();a.evidence[item['url']]='南京公交上线新的调度系统，覆盖多条线路。'
        with self.assertRaisesRegex(ValueError,'must still describe AI'):a.execute('save_digest',{'items':[item]})

class EventClusterTests(unittest.TestCase):
    def test_near_duplicate_headlines_collapse_in_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=CandidatePool(Path(tmp)/'e.db');p.ensure()
            p.remember([{'url':'https://www.qbitai.com/a','title':'自动驾驶大模型的六个问题：小米DriveFoundry解读','published_at':now(),'excerpt':'交通 '*80}])
            p.remember([{'url':'https://news.google.com/b','title':'自动驾驶大模型的六个问题，小米DriveFoundry解读','published_at':now(),'excerpt':'交通 '*80}])
            rows=p.query(days=7,text='交通',limit=10)
            self.assertEqual(len(rows),1)
    def test_same_event_helper(self):
        self.assertTrue(sources.same_event('小米发布自动驾驶大模型','小米发布自动驾驶大模型！'))
        self.assertFalse(sources.same_event('小米发布自动驾驶大模型','英伟达开源机器人模型'))

class CaseStoreTests(unittest.TestCase):
    def test_cases_are_recorded_newest_first_and_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=CandidatePool(Path(tmp)/'c.db');p.ensure()
            p.record_case('watch','ok',{'items':3})
            p.record_case('run','completed',{'meta':{'actual_count':2}},run_id='r1')
            rows=p.cases(10)
            self.assertEqual(len(rows),2);self.assertEqual(rows[0]['kind'],'run');self.assertEqual(rows[0]['payload']['meta']['actual_count'],2)
    def test_monitor_marker_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=CandidatePool(Path(tmp)/'m.db');p.ensure()
            self.assertEqual(p.monitor_last(),'')
            p.monitor_mark('2026-12-02T00:00:00+00:00')
            self.assertEqual(p.monitor_last(),'2026-12-02T00:00:00+00:00')

class QueryMatrixTests(unittest.TestCase):
    def test_suggestions_cover_narrow_intersection(self):
        rows=sources.suggest_queries(['大模型'],'交通')
        self.assertIn('自动驾驶 大模型',rows);self.assertTrue(any('交通' in r for r in rows))

class SourceNameTests(unittest.TestCase):
    def test_search_channel_name_is_replaced_with_host(self):
        a=agent.Agent({'count':1,'keywords':'交通','topics':['大模型']},lambda e:None,lambda items:'saved')
        a.retrieved=True;a.attempted_groups={'official','all'};a.max_days=7
        a.attempts={('fetch_feeds',1,'official',''),('fetch_feeds',7,'all',''),('search_news',7,'official','交通')}
        url='https://www.sina.cn/news/detail/1.html'
        a.sources[url]={'published_at':now(),'source_name':'"自动驾驶 大模型 when:1d" - Google 新闻','evidence_level':'article_body'}
        a.evidence[url]='自动驾驶大模型进入量产。'
        item={'title':'自动驾驶大模型量产','summary':'自动驾驶大模型进入量产阶段。','url':url,'published_at':'x','topic':'大模型','relevance':'面向交通方向的开发者可以关注量产进展。','supporting_quote':a.evidence[url]}
        a.execute('save_digest',{'items':[item]})
        self.assertEqual(item['source_name'],'www.sina.cn')

class CaseApiTests(unittest.TestCase):
    setUp=test_app.AppTests.setUp
    tearDown=test_app.AppTests.tearDown
    def test_cases_endpoint_and_version(self):
        module=test_app.app
        module.POOL.record_case('run','completed',{'meta':{'actual_count':1}})
        rows=self.client.get('/api/cases').json()['items']
        self.assertEqual(len(rows),1)
        self.assertEqual(self.client.get('/api/status').json()['version'],'0.5')
