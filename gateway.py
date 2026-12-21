"""PhotoBridge v1 LAN gateway: manually enabled, TLS-pinned and read-only archive delivery."""
from __future__ import annotations
import datetime as dt
import hashlib, hmac, ipaddress, json, mimetypes, re, secrets, socket, ssl, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from core import stamp

PORT=8765
SHA=re.compile(r"^[a-f0-9]{64}$")
LAN=[ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")]
MIME={".heic":"image/heic",".heif":"image/heif",".dng":"image/x-adobe-dng",".mov":"video/quicktime",".m4v":"video/mp4",".jpg":"image/jpeg",".jpeg":"image/jpeg",".mp4":"video/mp4"}
def private_ip(value,loopback=False):
    try:
        ip=ipaddress.IPv4Address(value)
        return (loopback and ip.is_loopback) or any(ip in n for n in LAN)
    except ValueError:return False
def addresses():
    found=[]
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1",9));found.append(s.getsockname()[0])
    except OSError:pass
    try:found.extend(x[4][0] for x in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
    except OSError:pass
    return list(dict.fromkeys(x for x in found if private_ip(x)))
def digest(s):return hashlib.sha256(s.encode("utf-8")).hexdigest()
def ensure_cert(folder):
    folder.mkdir(parents=True,exist_ok=True)
    key,cert=folder/"gateway-key.pem",folder/"gateway-cert.pem"
    if not key.exists() and not cert.exists():
        private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        now=dt.datetime.now(dt.timezone.utc)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"PhotoBridge Local Gateway")])
        obj=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(days=1)).not_valid_after(now+dt.timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).sign(private,hashes.SHA256()))
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        try:key.chmod(0o600)
        except OSError:pass
        cert.write_bytes(obj.public_bytes(serialization.Encoding.PEM))
    elif not key.exists() or not cert.exists():
        raise RuntimeError("Gateway TLS identity is incomplete. Restore both gateway certificate files from your backup or reset pairing.")
    obj=x509.load_pem_x509_certificate(cert.read_bytes())
    return key,cert,obj.fingerprint(hashes.SHA256()).hex()
class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def get_request(self):
        sock,addr=self.socket.accept()
        try:
            sock.settimeout(45)
            return self.context.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),addr
        except Exception:sock.close();raise

class Gateway:
    def __init__(self,engine,folder):
        self.engine=engine;self.folder=Path(folder);self.lock=threading.RLock()
        self.server=None;self.pair_token=None;self.pair_expiry=0;self.fingerprint="";self.host="";self.port=PORT;self.loopback=False
        with engine.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS gateway_device (id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT NOT NULL,last_seen REAL NOT NULL,free_bytes INTEGER DEFAULT 0,battery INTEGER DEFAULT -1)""")
            c.execute("""CREATE TABLE IF NOT EXISTS gateway_receipt (sha TEXT PRIMARY KEY,device_id TEXT NOT NULL,received TEXT NOT NULL,bytes INTEGER NOT NULL)""")
    def start(self,host,port=PORT,test=False):
        if not private_ip(host,test):raise ValueError("Choose a private LAN IPv4 address.")
        with self.lock:
            if self.server:
                if self.host==host and self.port==port:return
                raise ValueError("Stop the gateway before changing the address.")
            key,cert,self.fingerprint=ensure_cert(self.folder)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cert,key)
            server=Server((host,port),Handler);server.context=ctx;server.gateway=self
            self.server=server;self.host=host;self.port=server.server_port;self.loopback=test
            threading.Thread(target=server.serve_forever,daemon=True,name="PhotoBridge LAN").start()
            self.engine.log("Pixel gateway listening on "+host+":"+str(self.port))
    def stop(self):
        with self.lock:
            server=self.server;self.server=None;self.pair_token=None;self.pair_expiry=0
        if server:server.shutdown();server.server_close()
    def pair_code(self):
        with self.lock:
            if not self.server:raise ValueError("Start the gateway first.")
            self.pair_token=secrets.token_urlsafe(32);self.pair_expiry=time.time()+600
            return f"PB1|https://{self.host}:{self.port}|{self.fingerprint}|{self.pair_token}"
    def revoke(self):
        with self.lock:
            with self.engine.db() as c:c.execute("DELETE FROM gateway_device")
            self.pair_token=None;self.pair_expiry=0
        self.engine.log("Pixel pairing revoked.")
    def pair(self,data):
        device=str(data.get("device_id",""));name=str(data.get("name","Pixel"))[:80]
        token=str(data.get("code",""))
        if not re.fullmatch(r"[A-Za-z0-9-]{15,80}",device):raise ValueError("Invalid device ID")
        with self.lock:
            if not self.pair_token or time.time()>self.pair_expiry or not hmac.compare_digest(token,self.pair_token):raise PermissionError("Invalid or expired pairing code")
            secret=secrets.token_urlsafe(32)
            with self.engine.db() as c:
                c.execute("DELETE FROM gateway_device")
                c.execute("INSERT INTO gateway_device(id,name,token_hash,last_seen) VALUES(?,?,?,?)",(device,name,digest(secret),time.time()))
            self.pair_token=None;self.pair_expiry=0
        self.engine.log("Pixel paired: "+name)
        return {"token":secret,"protocol":1}
    def auth(self,header):
        if not header.startswith("Bearer ") or len(header)>150:raise PermissionError("Pair your Pixel first")
        hashed=digest(header[7:])
        with self.engine.db() as c:
            row=c.execute("SELECT * FROM gateway_device").fetchone()
            if not row or not hmac.compare_digest(row["token_hash"],hashed):raise PermissionError("Pairing is invalid or revoked")
            c.execute("UPDATE gateway_device SET last_seen=? WHERE id=?",(time.time(),row["id"]))
        return row["id"]
    def report(self,device,data):
        free=int(data.get("free_bytes",0));battery=int(data.get("battery",-1))
        if free<0 or not -1<=battery<=100:raise ValueError("Invalid device report")
        with self.engine.db() as c:c.execute("UPDATE gateway_device SET free_bytes=?,battery=? WHERE id=?",(free,battery,device))
    def status(self):
        with self.engine.db() as c:
            d=c.execute("SELECT id,name,last_seen,free_bytes,battery FROM gateway_device").fetchone()
            delivered=c.execute("SELECT COUNT(*),COALESCE(SUM(bytes),0) FROM gateway_receipt").fetchone()
        device=dict(d) if d else None
        if device:device["online"]=bool(self.server and time.time()-device["last_seen"]<45)
        return dict(running=self.server is not None,addresses=addresses(),host=self.host,port=self.port,device=device,delivered=delivered[0],delivered_bytes=delivered[1])
    def manifest(self):
        with self.engine.db() as c:
            rows=c.execute("SELECT sha,name,size,kind,media_date FROM media WHERE queue_state='queued' AND integrity='verified' AND kind IN ('Photo','Video') ORDER BY added,sha LIMIT 50").fetchall()
        result=[]
        for row in rows:
            x=dict(row);x["mime"]=MIME.get(Path(x["name"]).suffix.lower(),mimetypes.guess_type(x["name"])[0] or "application/octet-stream")
            result.append(x)
        return {"files":result}
    def entry(self,sha):
        if not SHA.fullmatch(sha):raise ValueError("Invalid identifier")
        with self.engine.db() as c:
            row=c.execute("SELECT * FROM media WHERE sha=? AND queue_state='queued' AND integrity='verified' AND kind IN ('Photo','Video')",(sha,)).fetchone()
        if not row:raise FileNotFoundError("Not available in queue")
        p=Path(row["path"])
        if not p.is_file() or p.stat().st_size!=row["size"]:raise FileNotFoundError("Archive copy unavailable or changed")
        return row
    def receipt(self,device,data):
        sha=str(data.get("sha",""));size=int(data.get("size",-1))
        if not SHA.fullmatch(sha) or size<0:raise ValueError("Invalid receipt")
        with self.engine.db() as c:
            row=c.execute("SELECT size,queue_state,integrity FROM media WHERE sha=?",(sha,)).fetchone()
            if not row or row["size"]!=size:raise ValueError("Receipt mismatch")
            if row["queue_state"]=="delivered":return {"received":True,"already_recorded":True}
            if row["queue_state"]!="queued" or row["integrity"]!="verified":raise ValueError("File is no longer eligible for delivery")
            c.execute("UPDATE media SET queue_state='delivered' WHERE sha=?",(sha,))
            c.execute("INSERT OR REPLACE INTO gateway_receipt VALUES(?,?,?,?)",(sha,device,stamp(),size))
            self.engine.log("Pixel verified delivery: "+sha[:12],c=c)
        return {"received":True,"already_recorded":False}

class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*args):pass
    def send_json(self,status,data):
        raw=json.dumps(data,separators=(",",":")).encode("utf-8")
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(raw)
    def body(self):
        if self.headers.get("Transfer-Encoding"):raise ValueError("Unsupported transfer encoding")
        n=int(self.headers.get("Content-Length","0"))
        if not 0<n<=8192:raise ValueError("Invalid request size")
        data=json.loads(self.rfile.read(n).decode("utf-8"))
        if not isinstance(data,dict):raise ValueError("Invalid body")
        return data
    def run_request(self,method):
        g=self.server.gateway
        if not private_ip(self.client_address[0],g.loopback):raise PermissionError("Private network only")
        path=urlsplit(self.path).path
        if method=="POST" and path=="/v1/pair":return self.send_json(200,g.pair(self.body()))
        device=g.auth(self.headers.get("Authorization",""))
        if method=="GET" and path=="/v1/status":return self.send_json(200,{"protocol":1,"pending":g.engine.stats()["pending"]})
        if method=="POST" and path=="/v1/heartbeat":
            g.report(device,self.body());return self.send_json(200,{"protocol":1,"pending":g.engine.stats()["pending"]})
        if method=="GET" and path=="/v1/manifest":return self.send_json(200,g.manifest())
        if method=="POST" and path=="/v1/receipt":return self.send_json(200,g.receipt(device,self.body()))
        if method=="GET" and path.startswith("/v1/file/"):
            row=g.entry(path.rsplit("/",1)[-1]);size=row["size"];offset=0;range_header=self.headers.get("Range","")
            if range_header:
                m=re.fullmatch(r"bytes=(\d+)-",range_header)
                if not m or int(m[1])>=size:return self.send_json(416,{"error":"Range not satisfiable"})
                offset=int(m[1])
            with open(row["path"],"rb") as f:
                f.seek(offset)
                self.send_response(206 if range_header else 200);self.send_header("Content-Type","application/octet-stream");self.send_header("Content-Length",str(size-offset));self.send_header("Accept-Ranges","bytes");self.send_header("ETag",'"'+row["sha"]+'"')
                if range_header:self.send_header("Content-Range",f"bytes {offset}-{size-1}/{size}")
                self.end_headers()
                remaining=size-offset
                while remaining:
                    chunk=f.read(min(1024*1024,remaining))
                    if not chunk:break
                    self.wfile.write(chunk);remaining-=len(chunk)
            return
        self.send_json(404,{"error":"Not found"})
    def dispatch(self,method):
        try:self.run_request(method)
        except PermissionError as e:self.send_json(401,{"error":str(e)})
        except FileNotFoundError as e:self.send_json(404,{"error":str(e)})
        except (ValueError,TypeError,OverflowError) as e:self.send_json(400,{"error":str(e)})
        except (BrokenPipeError,ConnectionResetError,ssl.SSLError,TimeoutError):pass
        except Exception:
            try:self.send_json(500,{"error":"Gateway operation failed"})
            except OSError:pass
    def do_GET(self):self.dispatch("GET")
    def do_POST(self):self.dispatch("POST")
