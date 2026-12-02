import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import agent,sources
class TargetTests(unittest.TestCase):
    def setUp(self):
        self.a=agent.Agent({'count':3,'topics':['大模型'],'expand_days':True},lambda e:None,lambda items:'saved')
        self.a.retrieved=True;self.a.attempted_groups={'official','all'};self.items=[]
        for n in range(3):
            u='https://openai.com/news/test'+str(n)
            self.a.sources[u]={'published_at':'2026-12-02T00:00:00+00:00','source_name':'OpenAI','evidence_level':'rss_summary'}
            self.a.evidence[u]='This model supports autonomous vehicles and transportation research.'
            self.items.append({'title':'交通模型 '+str(n),'summary':'该模型用于交通研究。','url':u,'published_at':'x','topic':'大模型','relevance':'面向交通方向的开发者，可以评估模型在交通研究中的能力。','supporting_quote':self.a.evidence[u]})
    def test_short_result_requires_more_search(self):
        with self.assertRaisesRegex(ValueError,'Continue searching'):self.a.execute('save_digest',{'items':self.items[:1]})
    def test_exact_target_can_finish(self):
        self.assertEqual(self.a.execute('save_digest',{'items':self.items})['count'],3)
        self.assertEqual(self.a.meta['missing_count'],0)
    def test_partial_requires_explanation_after_expansion(self):
        self.a.attempts={('a',1),('b',2),('c',3)};self.a.max_days=7
        with self.assertRaisesRegex(ValueError,'shortfall_reason'):self.a.execute('save_digest',{'items':self.items[:1]})
        self.a.execute('save_digest',{'items':self.items[:1],'shortfall_reason':'已检查官方机构和最近七天来源，其余新闻不符合交通关键词。'})
        self.assertEqual(self.a.meta['missing_count'],2)
    def test_cannot_save_before_checking_official(self):
        self.a.attempted_groups.clear()
        with self.assertRaisesRegex(ValueError,'official'):self.a.execute('save_digest',{'items':self.items})
    def test_fabricated_quote_replaced_with_real_source(self):
        self.items[0]['supporting_quote']='This is a completely fabricated quotation from a nonexistent source.'
        self.a.execute('save_digest',{'items':self.items})
        self.assertIn(self.items[0]['supporting_quote'],self.a.evidence[self.items[0]['url']])
        self.assertTrue(self.items[0]['quote_from_source'])
    def test_typographic_apostrophe_does_not_reject_valid_quote(self):
        body="The company’s open model supports autonomous vehicles."
        self.a.evidence[self.items[0]['url']]=body
        self.items[0]['supporting_quote']=body.replace('’',"'")
        self.assertEqual(self.a.execute('save_digest',{'items':self.items})['count'],3)
    def test_generic_infrastructure_not_traffic(self):
        self.a.preferences['keywords']='交通';self.a.evidence[self.items[0]['url']]='Generic infrastructure foundation models for satellites.'
        self.items[0]['supporting_quote']=self.a.evidence[self.items[0]['url']]
        with self.assertRaisesRegex(ValueError,'Unsupported .* preference'):self.a.execute('save_digest',{'items':self.items})
    def test_additional_search_preserves_read_article_evidence(self):
        url=self.items[0]['url'];body=self.a.evidence[url]
        self.a.sources[url]['evidence_level']='article_body'
        row={'url':url,'excerpt':'shorter RSS summary','evidence_level':'rss_summary'}
        with patch.object(self.a.client,'feeds',return_value={'items':[row]}):self.a.execute('fetch_feeds',{'days':7})
        self.assertEqual(self.a.evidence[url],body)
        self.assertEqual(self.a.sources[url]['evidence_level'],'article_body')
    def test_empty_aggregator_is_not_repeated(self):
        url='https://news.google.com/rss/articles/test';self.a.sources[url]={}
        with patch.object(self.a.client,'text',return_value='<html>Google News</html>') as fetch:
            with self.assertRaisesRegex(ValueError,'No usable'):self.a.execute('fetch_article',{'url':url})
            with self.assertRaisesRegex(ValueError,'already returned'):self.a.execute('fetch_article',{'url':url})
            with self.assertRaisesRegex(ValueError,'unavailable'):self.a.execute('search_news',{'query':'交通'})
        self.assertEqual(fetch.call_count,1)
    def test_strict_day_disallows_week(self):
        self.a.preferences['expand_days']=False
        with self.assertRaisesRegex(ValueError,'not permitted'):self.a.execute('fetch_feeds',{'days':7})
class SourcesTests(unittest.TestCase):
    def test_domain_attribution_cannot_be_spoofed(self):
        self.assertEqual(sources.authority('https://openai.com/news/a')[0],1)
        self.assertEqual(sources.authority('https://openai.com.evil.example/a')[0],3)
        self.assertIn('未同行评审',sources.authority('https://arxiv.org/abs/123')[1])
    def test_tracking_parameters_removed(self):
        self.assertEqual(sources.canonical('https://example.org/post/?utm_source=x'),sources.canonical('https://example.org/post'))
    def test_cache_avoids_second_fetch(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            calls=[];c=sources.SourceClient(lambda u:calls.append(u) or ('body '*100),lambda x:x,tmp)
            c.text('https://example.org/a');c.text('https://example.org/a')
            self.assertEqual(len(calls),1);self.assertEqual(c.hits,1)
    def test_extract_article_excludes_related_navigation(self):
        text=sources.article_text('<nav>Traffic fake navigation</nav><div class="entry-content">'+'real article '*30+'</div><footer>traffic</footer>',agent.plain)
        self.assertNotIn('Traffic',text);self.assertNotIn('footer',text)
    def test_atom_feed_dates(self):
        from datetime import datetime,timezone
        date=datetime.now(timezone.utc).isoformat()
        xml='<feed xmlns="http://www.w3.org/2005/Atom"><title>Research</title><entry><title>Driving model</title><published>'+date+'</published><link href="https://arxiv.org/abs/test"/><summary>'+'source '*40+'</summary></entry></feed>'
        rows=sources.parse_feed(xml,'https://example.org/rss',1,agent.plain)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['source_rank'],2)
