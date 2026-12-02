import unittest,json
from datetime import datetime
from pathlib import Path
from unittest.mock import patch,MagicMock
import app,agent,test_app
from instance import single_instance
class ReliabilityTests(unittest.TestCase):
    setUp=test_app.AppTests.setUp
    tearDown=test_app.AppTests.tearDown
    def test_scheduler_retries_only_after_cooldown_and_stops_at_three(self):
        p=app.Preferences(enabled=True,email='recipient@example.org').model_dump()
        with app.db() as c:
            c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',('r','2026-12-02T08:30:00+08:00','live','failed'))
            c.execute('INSERT INTO schedule_days(day,run_id,attempts) VALUES(?,?,?)',('2026-12-02','r',1))
        with patch('app.preferences',return_value=p),patch('app.configured',return_value=True),patch('app.begin',return_value={'id':'retry'}) as begin:
            self.assertIsNone(app.schedule_once(datetime(2026,12,2,8,34)))
            self.assertEqual(app.schedule_once(datetime(2026,12,2,8,35)),{'id':'retry'})
            with app.db() as c:c.execute('UPDATE schedule_days SET attempts=3')
            self.assertIsNone(app.schedule_once(datetime(2026,12,2,8,40)))
            begin.assert_called_once()
    def test_retry_endpoint_only_failed_runs(self):
        with app.db() as c:
            c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',('r',app.now(),'demo','failed'))
        with patch('app.begin',return_value={'id':'new'}) as begin:
            self.assertEqual(self.client.post('/api/runs/r/retry').json(),{'id':'new'})
            self.assertEqual(self.client.post('/api/runs/missing/retry').status_code,400)
            begin.assert_called_once_with('demo')
    def test_only_delivered_sources_are_excluded_on_regeneration(self):
        with app.db() as c:
            c.execute('INSERT INTO runs(id,created_at,mode,status) VALUES(?,?,?,?)',('r',app.now(),'live','running'))
            for key,state in [('sent','sent'),('preview','not_sent')]:
                c.execute('INSERT INTO digests(id,run_id,created_at,mode,payload,delivery) VALUES(?,?,?,?,?,?)',(key,'r',app.now(),'live',json.dumps([{'url':'https://example.org/'+key}]),state))
        engine=MagicMock();engine.run.side_effect=RuntimeError('stop after constructor')
        app.LOCK.acquire()
        with patch('app.Agent',return_value=engine) as constructor:app.work('r','live',app.Preferences().model_dump())
        self.assertEqual(constructor.call_args.kwargs['previous_urls'],{'https://example.org/sent'})
    def test_process_lock_released_after_context(self):
        path=Path(self.temp.name)/'service.lock'
        with single_instance(path):
            with self.assertRaises(RuntimeError):
                with single_instance(path):pass
        with single_instance(path):pass
