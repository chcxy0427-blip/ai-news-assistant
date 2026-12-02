import hashlib,subprocess,sys,venv
from pathlib import Path
base=Path(__file__).resolve().parent
runtime=base/'.venv';python=runtime/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
try:
    if not python.exists():venv.EnvBuilder(with_pip=True).create(runtime)
    lock=base/'requirements-lock.txt';signature=hashlib.sha256(lock.read_bytes()).hexdigest();stamp=runtime/'brief-dependencies.sha256'
    healthy=subprocess.run([str(python),'-c','import fastapi,uvicorn,dotenv,tzdata'],capture_output=True).returncode==0
    if not healthy or not stamp.exists() or stamp.read_text()!=signature:
        subprocess.run([str(python),'-m','pip','install','-r',str(lock)],check=True,cwd=base)
        stamp.write_text(signature)
    raise SystemExit(subprocess.call([str(python),str(base/'launch.py')],cwd=base))
except (OSError,subprocess.CalledProcessError):
    print('Setup failed. Check Python 3.11+ and internet access, then try again.')
    input('Press Enter to close.');raise SystemExit(1)
