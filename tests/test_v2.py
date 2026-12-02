import json,os,smtplib,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from email.utils import format_datetime
from unittest.mock import patch,MagicMock
import agent,app
import test_app

class QualityTests(unittest.TestCase):
    def setUp(self):
        self.a=agent.Agent({'count':3,'topics':['大模型']},lambda e:None,lambda i:'saved')
        self.a.retrieved=True;self.a.attempted_groups={'official'};self.a.preferences['count']=1
        self.url='https://example.org/ai'
        self.a.sources[self.url]={'published_at':'2026-12-01T09:00:00+00:00','source_name':'Example','evidence_level':'rss_summary'}
        self.a.evidence[self.url]='A verified AI model release description. '*10
        self.item={'title':'新模型发布','summary':'来源报道了模型更新。','url':self.url,'published_at':'invented','topic':'大模型','relevance':'作为开发者，可以评估新模型在实际应用中的表现。','supporting_quote':'A verified AI model release description.'}
    def test_headline_only_cannot_be_saved(self):
        self.a.evidence.clear()
        with self.assertRaisesRegex(ValueError,'headline'):self.a.execute('save_digest',{'items':[self.item]})
    def test_unrelated_topic_cannot_be_saved(self):
        self.a.preferences['relax_when_short']=False
        self.item['topic']='AI 应用'
        with self.assertRaisesRegex(ValueError,'outside'):self.a.execute('save_digest',{'items':[self.item]})
    def test_rejected_relevance_cannot_be_saved(self):
        self.item['relevance']='该条新闻和用户偏好无实质关联，故不入选。'
        with self.assertRaisesRegex(ValueError,'rejects'):self.a.execute('save_digest',{'items':[self.item]})
    def test_dates_replaced_with_source_dates(self):
        self.a.execute('save_digest',{'items':[self.item]})
        self.assertEqual(self.item['published_at'],self.a.sources[self.url]['published_at'])
    def test_previous_url_and_exclusion(self):
        self.a.previous_urls.add(self.url)
        with self.assertRaisesRegex(ValueError,'prior'):self.a.execute('save_digest',{'items':[self.item]})
        self.a.previous_urls.clear();self.a.preferences['exclude']='更新'
        with self.assertRaisesRegex(ValueError,'excluded'):self.a.execute('save_digest',{'items':[self.item]})
    def test_empty_article_is_not_evidence(self):
        self.a.evidence.clear()
        with patch.object(self.a.client,'text',return_value='<html>Google News</html>'):
            with self.assertRaisesRegex(ValueError,'usable'):self.a.execute('fetch_article',{'url':self.url})
        self.assertNotIn(self.url,self.a.evidence)
    def test_failed_sources_are_not_no_news(self):
        self.a.retrieved=False
        with patch.object(self.a.client,'feeds',side_effect=RuntimeError('All requested sources failed')):
            with self.assertRaisesRegex(RuntimeError,'All requested'):self.a.execute('fetch_feeds',{})
        self.assertFalse(self.a.retrieved)
    def test_time_filter(self):
        now=datetime.now(timezone.utc)
        dates=[now-timedelta(hours=1),now-timedelta(hours=25),now+timedelta(days=1)]
        xml='<rss><channel><title>News</title>'+''.join('<item><title>AI</title><link>https://example.org/'+str(i)+'</link><pubDate>'+format_datetime(t)+'</pubDate><description>'+'real source text '*20+'</description></item>' for i,t in enumerate(dates))+'</channel></rss>'
        with patch('agent.fetch',return_value=xml):items=agent.feed_items('https://example.org/rss')
        self.assertEqual(len(items),1);self.assertEqual(items[0]['evidence_level'],'rss_summary')

class DeliveryTests(unittest.TestCase):
    setUp=test_app.AppTests.setUp
    tearDown=test_app.AppTests.tearDown
    def prepare(self,mode='live'):
        with app.db() as c:
            c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',('r',app.now(),mode,'completed'))
            c.execute('INSERT INTO digests(id,run_id,created_at,mode,payload) VALUES(?,?,?,?,?)',('d','r',app.now(),mode,'[]'))
    def state(self):
        with app.db() as c:return c.execute('SELECT delivery FROM digests WHERE id=?',('d',)).fetchone()[0]
    def test_failed_run_draft_hidden_and_not_deduplicated(self):
        with app.db() as c:c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',('r',app.now(),'live','failed'))
        did=app.save('r','live',[])
        self.assertEqual(self.client.get('/api/digests').json(),[])
        self.assertEqual(json.loads((app.ROOT/(did+'.md')).read_text(encoding='utf-8'))['mode'],'draft')
    def env(self):return patch.dict(os.environ,{'SMTP_HOST':'smtp.example.org','SMTP_FROM':'sender@example.org','SMTP_USER':'sender@example.org','SMTP_PASSWORD':'test','SMTP_SSL':'true','SMTP_PORT':'465'})
    def test_delivery_idempotent(self):
        self.prepare();server=MagicMock();server.__enter__.return_value=server
        with self.env(),patch('app.smtplib.SMTP_SSL',return_value=server):
            self.assertEqual(app.deliver('d',{'email':'recipient@example.org'}),'sent')
            self.assertEqual(app.deliver('d',{'email':'recipient@example.org'}),'sent')
        self.assertEqual(server.send_message.call_count,1)
    def test_auth_failure_can_retry(self):
        self.prepare();server=MagicMock();server.__enter__.return_value=server;server.login.side_effect=smtplib.SMTPAuthenticationError(535,b'failed')
        with self.env(),patch('app.smtplib.SMTP_SSL',return_value=server):
            with self.assertRaises(smtplib.SMTPAuthenticationError):app.deliver('d',{'email':'recipient@example.org'})
        self.assertEqual(self.state(),'failed');server.send_message.assert_not_called()
    def test_ambiguous_delivery_cannot_auto_repeat(self):
        self.prepare();server=MagicMock();server.__enter__.return_value=server;server.send_message.side_effect=TimeoutError()
        with self.env(),patch('app.smtplib.SMTP_SSL',return_value=server):
            with self.assertRaises(TimeoutError):app.deliver('d',{'email':'recipient@example.org'})
            self.assertEqual(app.deliver('d',{'email':'recipient@example.org'}),'unknown')
        self.assertEqual(server.send_message.call_count,1)
    def test_demo_cannot_be_mailed(self):
        self.prepare('demo')
        with self.env():
            with self.assertRaises(ValueError):app.deliver('d',{'email':'recipient@example.org'})
    def test_schedule_before_and_after_time(self):
        p=app.Preferences(enabled=True,email='recipient@example.org').model_dump()
        with patch('app.preferences',return_value=p),patch('app.configured',return_value=True),patch('app.begin',return_value={'id':'r'}) as begin:
            self.assertIsNone(app.schedule_once(datetime(2026,12,1,8,29)))
            self.assertEqual(app.schedule_once(datetime(2026,12,1,8,30)),{'id':'r'})
            begin.assert_called_once_with('live','2026-12-01',send_email=True)
    def test_reserved_day_not_run_twice(self):
        p=app.Preferences(enabled=True,email='recipient@example.org').model_dump()
        with app.db() as c:c.execute('INSERT INTO schedule_days(day,run_id) VALUES(?,?)',('2026-12-01','existing'))
        with patch('app.preferences',return_value=p),patch('app.configured',return_value=True),patch('app.begin') as begin:
            self.assertIsNone(app.schedule_once(datetime(2026,12,1,10,0)))
            begin.assert_not_called()
