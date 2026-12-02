import io,json,os,unittest
from unittest.mock import patch
import test_v3
import agent
class ReviewTests(unittest.TestCase):
    def setUp(self):
        # Reuse fixture setup without inheriting unrelated test methods.
        test_v3.TargetTests.setUp(self);self.a.verify_on_save=True
    def answer(self,approved=True):
        rows=[{'index':n,'approved':approved,'title':'核对后的模型报道'+str(n),'summary':'原文介绍了用于自动驾驶车辆的模型。','relevance':'开发者可以了解交通方向的模型研究。','reason':'' if approved else '原文未涉及订阅的大模型话题'} for n in range(3)]
        return io.BytesIO(json.dumps({'choices':[{'message':{'tool_calls':[{'function':{'arguments':json.dumps({'items':rows})}}]}}]}).encode())
    def env(self):return patch.dict(os.environ,{'LLM_BASE_URL':'https://model.example/v1','LLM_API_KEY':'test','LLM_MODEL':'test'})
    def test_review_rewrites_unsupported_draft_before_save(self):
        with self.env(),patch('urllib.request.urlopen',return_value=self.answer()):result=self.a.execute('save_digest',{'items':self.items})
        self.assertEqual(result['count'],3);self.assertTrue(self.a.meta['evidence_reviewed'])
        self.assertEqual(self.items[0]['title'],'核对后的模型报道0')
    def test_review_rejection_does_not_publish(self):
        with self.env(),patch('urllib.request.urlopen',return_value=self.answer(False)):
            with self.assertRaisesRegex(ValueError,'Evidence review rejected'):self.a.execute('save_digest',{'items':self.items})
        self.assertIsNone(self.a.saved)
