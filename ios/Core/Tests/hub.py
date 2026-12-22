"""A real PhotoBridge hub for the Swift tests: hub.py <folder> <port>. Prints the port, then a pairing code per line read."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from core import Engine
from gateway import Gateway
base=Path(sys.argv[1]);lib=base/"library";lib.mkdir(parents=True,exist_ok=True)
hub=Gateway(Engine(base/"db.sqlite3"),base/"identity",lambda:str(lib) if lib.is_dir() else "");hub.start("127.0.0.1",int(sys.argv[2]),test=True)
print(hub.port,flush=True)
for _ in sys.stdin:print(hub.pair_code("iphone"),flush=True)
