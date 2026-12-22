"""Run the real PhotoBridge hub on a Mac or Linux machine for testing the iPhone app.

    pip3 install cryptography pillow pillow-heif zeroconf
    python3 tools/dev_hub.py            # simulator, 127.0.0.1
    python3 tools/dev_hub.py --lan      # real iPhone on the same Wi-Fi

Files go to ./dev-hub (ignored by git). This never touches the Windows library.
"""
import sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import Engine
from gateway import Gateway,PORT,addresses
base=ROOT/"dev-hub";lib=base/"library";lib.mkdir(parents=True,exist_ok=True)
engine=Engine(base/"library.sqlite3");hub=Gateway(engine,base/"identity",lambda:str(lib))
if "--lan" in sys.argv:
    found=addresses()
    if not found:sys.exit("No home network address found.")
    hub.start(found[0])
else:hub.start("127.0.0.1",PORT,test=True)
print("Pairing code (10 minutes, one use):\n\n"+hub.pair_code("iphone")+"\n\nPress Return for a new code, Ctrl-C to stop.",flush=True)
import threading
def codes():
    for _ in sys.stdin:print(hub.pair_code("iphone"),flush=True)
threading.Thread(target=codes,daemon=True).start()
seen=0
try:
    while True:
        rows=engine.events(200)
        for x in reversed(rows):
            if x["id"]>seen:seen=x["id"];print(x["level"],x["message"],flush=True)
        time.sleep(1)
except KeyboardInterrupt:hub.stop()
