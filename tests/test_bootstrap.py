import unittest,tempfile,runpy,hashlib,sys
from pathlib import Path
from unittest.mock import patch,MagicMock
class BootstrapTests(unittest.TestCase):
    def test_unchanged_healthy_environment_skips_pip(self):
        base=Path(__file__).resolve().parents[1]
        signature=hashlib.sha256((base/'requirements-lock.txt').read_bytes()).hexdigest()
        original_read=Path.read_text
        def read(path,*args,**kwargs):
            return signature if path.name=='brief-dependencies.sha256' else original_read(path,*args,**kwargs)
        with patch('pathlib.Path.exists',return_value=True),patch('pathlib.Path.read_text',read),patch('subprocess.run',return_value=MagicMock(returncode=0)) as run,patch('subprocess.call',return_value=0),patch('venv.EnvBuilder') as builder:
            with self.assertRaises(SystemExit) as result:runpy.run_path(str(base/'bootstrap.py'))
            self.assertEqual(result.exception.code,0);builder.assert_not_called()
            self.assertEqual(run.call_count,1)
            self.assertNotIn('pip',run.call_args.args[0])
