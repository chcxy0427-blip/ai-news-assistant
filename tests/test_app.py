import io,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import app,agent

class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.old_db=app.DB; self.old_root=app.ROOT
        app.DB=Path(self.temp.name)/'test.db'; app.ROOT=Path(self.temp.name)/'files'; app.init()
        self.client=TestClient(app.app)
    def tearDown(self):
        app.DB=self.old_db; app.ROOT=self.old_root; self.temp.cleanup()
    def test_demo_filters_and_persists(self):
        p=app.Preferences(topics=['AI 编程'],count=3).model_dump()
        self.assertEqual(self.client.put('/api/preferences',json=p).status_code,200)
        rid=self.client.post('/api/runs',json={'mode':'demo'}).json()['id']
        for _ in range(100):
            r=self.client.get('/api/runs').json()[0]
            if r['status']!='running':break
            time.sleep(.02)
        self.assertEqual(r['status'],'completed'); self.assertEqual(r['id'],rid)
        digest=self.client.get('/api/digests').json()[0]
        self.assertEqual(len(digest['items']),1); self.assertEqual(digest['items'][0]['topic'],'AI 编程')
        self.assertEqual(digest['delivery'],'not_sent')
    def test_invalid_preferences(self):
        self.assertEqual(self.client.put('/api/preferences',json={'count':99}).status_code,422)
        self.assertEqual(self.client.put('/api/preferences',json={'time':'99:99'}).status_code,422)
        self.assertEqual(self.client.put('/api/preferences',json={'enabled':True}).status_code,400)
    def test_live_requires_credentials(self):
        with patch.dict(os.environ,{'LLM_API_KEY':''}):
            self.assertEqual(self.client.post('/api/runs',json={'mode':'live'}).status_code,400)

def call(name,args): return {'role':'assistant','content':None,'tool_calls':[{'id':name,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
def response(msg): return io.BytesIO(json.dumps({'choices':[{'message':msg}]}).encode())
class AgentTests(unittest.TestCase):
    def test_model_controls_order_and_error_recovery(self):
        for order in [['bad_tool','fetch_feeds','list_dir','save_digest'],['list_dir','read_file','fetch_feeds','save_digest']]:
            logs=[]; a=agent.Agent({'count':5},logs.append,lambda items:'saved-id')
            a.attempted_groups={'all'};a.attempts={('test',1),('test',2),('test',3)};a.max_days=7
            args={'bad_tool':{},'fetch_feeds':{},'list_dir':{'path':'.'},'read_file':{'path':'missing-demo-test.md'},'save_digest':{'items':[],'shortfall_reason':'已检查官方来源并补充检索，当前没有符合条件的新闻。'}}
            replies=[response(call(n,args[n])) for n in order]+[response({'role':'assistant','content':'完成'})]
            with patch.dict(os.environ,{'LLM_BASE_URL':'https://model.example/v1','LLM_API_KEY':'test','LLM_MODEL':'test'}),patch('urllib.request.urlopen',side_effect=replies),patch('agent.SourceClient.feeds',return_value={'items':[],'errors':[]}):
                self.assertEqual(a.run(),'saved-id')
            self.assertEqual([l['tool'] for l in logs if l['tool']!='model_response' and l['status']!='running'],order)
            self.assertTrue(any(l['status']=='error' for l in logs))
    def test_malformed_model_arguments_do_not_poison_next_request(self):
        a=agent.Agent({'count':1},lambda e:None,lambda i:'saved');bad=call('list_dir',{})
        bad['tool_calls'][0]['function']['arguments']='{"path":"broken'
        calls=[]
        def reply(req,**kwargs):
            payload=json.loads(req.data);calls.append(payload)
            if len(calls)==1:return response(bad)
            for m in payload['messages']:
                for tool in m.get('tool_calls',[]):json.loads(tool['function']['arguments'])
            a.saved='saved';return response({'role':'assistant','content':'完成'})
        with patch.dict(os.environ,{'LLM_BASE_URL':'https://model.example/v1','LLM_API_KEY':'test','LLM_MODEL':'test'}),patch('urllib.request.urlopen',side_effect=reply):self.assertEqual(a.run(),'saved')
        self.assertEqual(len(calls),2)
    def test_unverified_source_rejected(self):
        a=agent.Agent({'count':5},lambda e:None,lambda i:'id')
        a.retrieved=True
        with self.assertRaises(ValueError):a.execute('save_digest',{'items':[dict.fromkeys(['title','summary','relevance','url','published_at','topic'],'invented')]})
    def test_path_and_shell_boundaries(self):
        with self.assertRaises(ValueError):agent.safe_path('../../secret')
        with self.assertRaises(ValueError):agent.Agent({},None,None).execute('bash',{'command':'python --version && whoami'})
    def test_loop_limit(self):
        a=agent.Agent({'count':5},lambda e:None,lambda i:'id')
        with patch.dict(os.environ,{'LLM_BASE_URL':'https://model.example/v1','LLM_API_KEY':'test','LLM_MODEL':'test'}),patch('urllib.request.urlopen',side_effect=lambda *args,**kw:response({'role':'assistant','content':'结束'})):
            with self.assertRaises(RuntimeError):a.run()
if __name__=='__main__':unittest.main()
