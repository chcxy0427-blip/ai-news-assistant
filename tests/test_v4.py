import json,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
import agent,sources,pool,test_app
from pool import CandidatePool

def now():return datetime.now(timezone.utc).isoformat()

class KeywordTests(unittest.TestCase):
    def test_traffic_alias_expansion(self):
        terms=sources.expand_terms('交通')
        self.assertIn('自动驾驶',terms);self.assertIn('traffic',terms)
    def test_relevance_matches_model_aliases(self):
        hit=sources.relevance('A new large language model released by a research lab','大模型',['大模型'])
        self.assertGreater(hit['hits'],0)
        self.assertIn('large language model',hit['matched'])
    def test_community_and_institution_ranking(self):
        self.assertEqual(sources.authority('https://www.oschina.net/news/1')[0],2)
        self.assertEqual(sources.authority('https://www.caict.ac.cn/kxyj/1.htm')[0],1)
        self.assertEqual(sources.authority('https://openai.com.evil.example/a')[0],3)

class OfficialLinkTests(unittest.TestCase):
    def test_relative_and_spoofed_links(self):
        page='<a href="https://openai.com/index/x">OpenAI</a><a href="/news/2">院内新闻</a><a href="https://openai.com.evil.example/x">fake</a>'
        links=sources.official_links(page,'https://www.caict.ac.cn/')
        urls=[l['url'] for l in links]
        self.assertIn('https://openai.com/index/x',urls)
        self.assertIn('https://www.caict.ac.cn/news/2',urls)
        self.assertNotIn('https://openai.com.evil.example/x',urls)
        self.assertTrue(all(l['source_rank']==1 for l in links))

class FeedFormatTests(unittest.TestCase):
    def test_rss_one_and_dc_date_are_parsed(self):
        date=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        xml=('<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
             'xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
             '<channel><title>机构新闻</title></channel>'
             '<item><title>大模型用于交通调度</title><link>https://www.caict.ac.cn/a.htm</link>'
             '<description>'+'正文内容 '*40+'</description><dc:date>'+date+'</dc:date></item></rdf:RDF>')
        rows=sources.parse_feed(xml,'https://www.caict.ac.cn/rss',1,agent.plain)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['source_rank'],1)
        self.assertEqual(rows[0]['published_at'][:4],date[:4])

class PoolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.db=Path(self.temp.name)/'pool.db'
        self.pool=CandidatePool(self.db);self.pool.ensure()
    def tearDown(self):self.temp.cleanup()
    def test_remember_query_and_dedupe(self):
        url='https://www.qbitai.com/2026/12/model.html'
        self.pool.remember([{'url':url+'?utm_source=x','title':'交通大模型发布','excerpt':'交通 '*80,'published_at':now(),'source_rank':3}])
        self.pool.remember([{'url':url,'title':'交通大模型发布','excerpt':'短摘要','published_at':now(),'source_rank':3}])
        rows=self.pool.query(days=7,text='交通',limit=10)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['url'],sources.canonical(url))
        self.assertEqual(len(rows[0]['excerpt']),240);self.assertGreater(rows[0]['keyword_hits'],0)
        self.assertEqual(self.pool.count(7),1)
    def test_article_body_evidence_is_not_downgraded(self):
        url='https://openai.com/index/test'
        self.pool.remember([{'url':url,'title':'OpenAI','excerpt':'body '*50,'published_at':now(),'evidence_level':'article_body'}])
        self.pool.remember([{'url':url,'title':'OpenAI','excerpt':'rss','published_at':now(),'evidence_level':'rss_summary'}])
        row=self.pool.query(days=7,limit=5)[0]
        self.assertEqual(row['evidence_level'],'article_body')
    def test_old_candidates_are_pruned_and_excluded(self):
        old=(datetime.now(timezone.utc)-timedelta(days=10)).isoformat()
        self.pool.remember([{'url':'https://example.org/old','title':'旧闻','published_at':old}])
        self.assertEqual(self.pool.query(days=7,limit=5),[])
        self.assertEqual(self.pool.prune(8),1)
    def test_delivered_urls_can_be_excluded(self):
        self.pool.remember([{'url':'https://example.org/a','title':'A','published_at':now()}])
        self.assertEqual(self.pool.query(days=1,limit=5,exclude={'https://example.org/a'}),[])

class CandidateToolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.pool=CandidatePool(Path(self.temp.name)/'p.db');self.pool.ensure()
        self.pool.remember([{'url':'https://www.qbitai.com/2026/12/a.html','title':'交通大模型落地','excerpt':'交通场景 '+('内容'*90),'published_at':now(),'source_name':'量子位'}])
        self.a=agent.Agent({'count':3,'keywords':'交通','topics':['大模型'],'expand_days':True},lambda e:None,lambda items:'saved',pool=self.pool)
    def tearDown(self):self.temp.cleanup()
    def test_pool_supplies_sources_and_evidence(self):
        result=self.a.execute('candidate_pool',{'days':7,'limit':10})
        self.assertEqual(len(result['items']),1)
        url=result['items'][0]['url']
        self.assertIn(url,self.a.sources);self.assertIn(url,self.a.evidence)
        self.assertGreaterEqual(result['pool_size'],1)
    def test_pool_requires_storage(self):
        other=agent.Agent({'count':1},lambda e:None,lambda items:'saved')
        with self.assertRaisesRegex(ValueError,'unavailable'):other.execute('candidate_pool',{})
    def test_repeated_retrieval_is_rejected(self):
        self.a.execute('candidate_pool',{'days':7,'limit':10})
        with self.assertRaisesRegex(ValueError,'Identical call'):self.a.execute('candidate_pool',{'days':7,'limit':10})

class TraceOfficialTests(unittest.TestCase):
    def setUp(self):
        self.a=agent.Agent({'count':1,'keywords':'','topics':[],'expand_days':True},lambda e:None,lambda items:'saved')
        self.media='https://www.leiphone.com/category/ai/report.html'
        self.a.sources[self.media]={'title':'媒体报道','url':self.media,'published_at':now(),'source_name':'雷峰网','source_rank':3,'evidence_level':'rss_summary'}
    def test_trace_registers_publisher_original(self):
        media_page='<html><body><p>据官方消息</p><a href="https://openai.com/index/gpt-6">查看原文</a></body></html>'
        official='<html><body><article>'+('Official announcement text about the model. '*20)+'</article></body></html>'
        def text(url,ttl=21600):return media_page if 'leiphone' in url else official
        with patch.object(self.a.client,'text',side_effect=text):
            result=self.a.execute('trace_official',{'url':self.media})
        self.assertEqual(result['official_url'],'https://openai.com/index/gpt-6')
        self.assertEqual(self.a.sources[result['official_url']]['source_rank'],1)
        self.assertGreater(len(self.a.evidence[result['official_url']]),150)
        self.assertEqual(self.a.traced,[result['official_url']])
    def test_no_official_link_is_reported(self):
        with patch.object(self.a.client,'text',return_value='<html><body><a href="https://www.leiphone.com/other">更多</a></body></html>'):
            with self.assertRaisesRegex(ValueError,'no official publisher'):self.a.execute('trace_official',{'url':self.media})

class QuoteRepairTests(unittest.TestCase):
    def agent(self,count=1):
        a=agent.Agent({'count':count,'keywords':'交通','topics':['大模型'],'expand_days':True},lambda e:None,lambda items:'saved')
        a.retrieved=True;a.attempted_groups={'official','all'};a.max_days=7
        a.attempts={('fetch_feeds',1,'official',''),('fetch_feeds',7,'all',''),('search_news',7,'official','交通')}
        return a
    def test_quote_without_keyword_is_repaired_from_evidence(self):
        a=self.agent();url='https://www.qbitai.com/2026/12/drive.html'
        body='研究团队发布了阶段性成果，模型能力评估显示效果良好。我们重点测试了自动驾驶大模型在城市路口的决策表现。'
        a.sources[url]={'published_at':now(),'source_name':'量子位','evidence_level':'article_body'}
        a.evidence[url]=body
        item={'title':'自动驾驶大模型测试','summary':'团队公开了路口决策测试结果。','url':url,'published_at':'x','topic':'大模型','relevance':'面向交通方向的开发者可以评估模型在路口决策中的表现。','supporting_quote':'研究团队发布了阶段性成果，模型能力评估显示效果良好。'}
        a.execute('save_digest',{'items':[item]})
        self.assertIn('自动驾驶',item['supporting_quote']);self.assertTrue(item['quote_from_source'])
    def test_second_shortfall_attempt_uses_program_reason(self):
        a=self.agent(count=3);url='https://openai.com/index/x'
        a.sources[url]={'published_at':now(),'source_name':'OpenAI','evidence_level':'article_body'}
        a.evidence[url]='该模型用于交通场景研究。'
        item={'title':'交通模型','summary':'用于交通研究。','url':url,'published_at':'x','topic':'大模型','relevance':'面向交通方向的开发者可以评估模型能力。','supporting_quote':a.evidence[url]}
        with self.assertRaisesRegex(ValueError,'shortfall_reason'):a.execute('save_digest',{'items':[item]})
        a.execute('save_digest',{'items':[item]})
        self.assertEqual(a.meta['shortfall_reason_source'],'program')
        self.assertIn('次不同检索',a.meta['shortfall_reason'])

class SaveMetaTests(unittest.TestCase):
    def test_meta_reports_pool_and_trace_usage(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        storage=CandidatePool(Path(temp.name)/'m.db');storage.ensure()
        storage.remember([{'url':'https://www.qbitai.com/2026/12/b.html','title':'候选','excerpt':'交通 '*80,'published_at':now()}])
        a=agent.Agent({'count':1,'keywords':'交通','topics':['大模型'],'expand_days':True},lambda e:None,lambda items:'saved',pool=storage)
        a.retrieved=True;a.attempted_groups={'official','all'};a.max_days=7
        a.attempts={('fetch_feeds',1,'official',''),('fetch_feeds',7,'all',''),('search_news',7,'official','交通')}
        url='https://openai.com/index/x'
        a.sources[url]={'published_at':now(),'source_name':'OpenAI','evidence_level':'article_body'}
        a.evidence[url]='该模型用于交通场景研究。'
        item={'title':'交通模型','summary':'用于交通研究。','url':url,'published_at':'x','topic':'大模型','relevance':'面向交通方向的开发者可以评估模型能力。','supporting_quote':a.evidence[url]}
        a.execute('save_digest',{'items':[item]})
        self.assertGreaterEqual(a.meta['candidate_pool_size'],1)
        self.assertEqual(a.meta['official_traced'],0)
        self.assertIn('source_failures',a.meta)

class SourceEndpointTests(unittest.TestCase):
    setUp=test_app.AppTests.setUp
    tearDown=test_app.AppTests.tearDown
    def test_health_is_exposed_and_status_reports_version(self):
        module=test_app.app
        module.POOL.record_health([{'name':'OpenAI 官方','ok':True,'items':3,'elapsed_ms':120,'checked_at':now()},{'name':'量子位','ok':False,'items':0,'error':'HTTPError'}])
        rows=self.client.get('/api/sources').json()['items']
        self.assertEqual(len(rows),2)
        self.assertTrue(any(r['name']=='量子位' and r['ok']==0 for r in rows))
        status=self.client.get('/api/status').json()
        self.assertEqual(status['version'],'0.5');self.assertIn('candidates_7d',status)
