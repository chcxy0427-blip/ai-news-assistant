"""Start the local server and open the browser only after readiness."""
import json,socket,sys,threading,time,urllib.request,webbrowser
from pathlib import Path
BASE=Path(__file__).resolve().parent
def port_free(port):
    with socket.socket() as s:
        try:s.bind(('127.0.0.1',port));return True
        except OSError:return False
def main():
    import uvicorn
    port=next((p for p in range(8000,8010) if port_free(p)),None)
    if port is None:raise SystemExit('Ports 8000-8009 are busy. Close an earlier app and retry.')
    url=f'http://127.0.0.1:{port}'
    def open_when_ready():
        for _ in range(100):
            try:
                with urllib.request.urlopen(url+'/api/status',timeout=1) as r:
                    if json.load(r).get('version')=='0.3':webbrowser.open(url);return
            except Exception:time.sleep(.3)
    threading.Thread(target=open_when_ready,daemon=True).start()
    print('Opening '+url+' . Keep this window open; Ctrl+C stops the app.',flush=True)
    uvicorn.run('app:app',host='127.0.0.1',port=port)
if __name__=='__main__':main()
