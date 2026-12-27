"""PhotoBridge LAN gateway: manually enabled, TLS-pinned. Pixels download, iPhones upload; neither can delete."""
from __future__ import annotations
import datetime as dt
import hashlib, hmac, ipaddress, json, mimetypes, os, re, shutil, secrets, socket, ssl, threading, time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from thumbs import Thumbs
from core import stamp, safe_name, MEDIA, SIDECARS, SHA_RE, READY

PORT=8765
SHA=SHA_RE
ROLES=("pixel","iphone")
MAX_JSON=1024*1024
MAX_FILE=200*1024**3
ORIGINS=("camera","screenshot","added")
RESOURCES={"photo","video","pairedVideo","alternatePhoto","fullSizePhoto","fullSizeVideo","fullSizePairedVideo","adjustmentData","adjustmentBasePhoto","adjustmentBaseVideo","adjustmentBasePairedVideo"}
TAILSCALE=ipaddress.ip_network("100.64.0.0/10")
LAN=[ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")]
MIME={".heic":"image/heic",".heif":"image/heif",".dng":"image/x-adobe-dng",".mov":"video/quicktime",".m4v":"video/mp4",".jpg":"image/jpeg",".jpeg":"image/jpeg",".mp4":"video/mp4",".png":"image/png",".gif":"image/gif",".webp":"image/webp",".avif":"image/avif",".tif":"image/tiff",".tiff":"image/tiff",".bmp":"image/bmp",
      ".raw":"image/x-raw",".cr2":"image/x-canon-cr2",".cr3":"image/x-canon-cr3",".arw":"image/x-sony-arw",".nef":"image/x-nikon-nef",".raf":"image/x-fuji-raf",".rw2":"image/x-panasonic-rw2",
      ".3gp":"video/3gpp",".mts":"video/mp2t",".m2ts":"video/mp2t",".avi":"video/x-msvideo",".mkv":"video/x-matroska",".mpeg":"video/mpeg",".mpg":"video/mpeg"}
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
def allowed(value,loopback=False):
    """Home network, or the owner's own Tailscale network."""
    try:return private_ip(value,loopback) or ipaddress.IPv4Address(value) in TAILSCALE
    except ValueError:return False
def tailscale_address():
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(("100.100.100.100",9));ip=s.getsockname()[0]
        return ip if ipaddress.IPv4Address(ip) in TAILSCALE else None
    except OSError:return None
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

class Forbidden(Exception):pass
class Unavailable(Exception):pass
class Conflict(Exception):
    def __init__(self,message,**extra):super().__init__(message);self.extra=extra

class Announcer:
    """Lets the iPhone app find this PC again after its address changes. Optional."""
    def __init__(self):self.zc=None
    def start(self,host,port,fingerprint):
        self.stop()
        try:
            from zeroconf import ServiceInfo, Zeroconf
            zc=Zeroconf(interfaces=[host])
            try:zc.register_service(ServiceInfo("_photobridge._tcp.local.",f"PhotoBridge-{fingerprint[:8]}._photobridge._tcp.local.",addresses=[socket.inet_aton(host)],port=port,properties={"fp":fingerprint,"v":"2"},server=f"photobridge-{fingerprint[:8]}.local."),allow_name_change=True)
            except Exception:zc.close();raise
            self.zc=zc;return True
        except Exception:return False
    def stop(self):
        zc,self.zc=self.zc,None
        if zc:
            try:zc.unregister_all_services()
            except Exception:pass
            zc.close()

class Gateway:
    def __init__(self,engine,folder,library=lambda:"",thumbs=None):
        self.thumbs=thumbs or Thumbs(engine,Path(folder).parent/"thumbs")
        self.engine=engine;self.folder=Path(folder);self.lock=threading.RLock();self.library=library
        self.tailnet=None;self.tail_host="";self.announcer=Announcer();self.pair_role="pixel"
        self.uploads={};self.upload_locks={};self.active={}
        self.server=None;self.pair_token=None;self.pair_expiry=0;self.fingerprint="";self.host="";self.port=PORT;self.loopback=False
        with engine.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS gateway_device (id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT NOT NULL,last_seen REAL NOT NULL,free_bytes INTEGER DEFAULT 0,battery INTEGER DEFAULT -1)""")
            have={r["name"] for r in c.execute("PRAGMA table_info(gateway_device)")}
            if "role" not in have:c.execute("ALTER TABLE gateway_device ADD COLUMN role TEXT NOT NULL DEFAULT 'pixel'")
            if "waiting" not in have:c.execute("ALTER TABLE gateway_device ADD COLUMN waiting INTEGER DEFAULT -1")
            if "charging" not in have:c.execute("ALTER TABLE gateway_device ADD COLUMN charging INTEGER DEFAULT -1")
            c.execute("""CREATE TABLE IF NOT EXISTS gateway_receipt (sha TEXT PRIMARY KEY,device_id TEXT NOT NULL,received TEXT NOT NULL,bytes INTEGER NOT NULL)""")
    def start(self,host,port=PORT,test=False):
        if not private_ip(host,test):raise ValueError("Choose a private LAN IPv4 address.")
        with self.lock:
            if self.server:
                if self.host==host and self.port==port:return
                raise ValueError("Stop the gateway before changing the address.")
            key,cert,self.fingerprint=ensure_cert(self.folder)
            self._ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);self._ctx.minimum_version=ssl.TLSVersion.TLSv1_2;self._ctx.load_cert_chain(cert,key)
            server=self._listen(host,port)
            self.server=server;self.host=host;self.port=server.server_port;self.loopback=test
            self.engine.log("Connected to the home network at "+host+":"+str(self.port))
            if not test:self.announcer.start(host,self.port,self.fingerprint);self._tailscale()
    def _listen(self,host,port):
        server=Server((host,port),Handler);server.context=self._ctx;server.gateway=self
        threading.Thread(target=server.serve_forever,daemon=True,name="PhotoBridge LAN").start()
        return server
    def _tailscale(self):
        ip=tailscale_address()
        if ip==self.tail_host and bool(ip)==bool(self.tailnet):return
        old,self.tailnet,self.tail_host=self.tailnet,None,""
        if old:old.shutdown();old.server_close()
        if ip and ip!=self.host:
            try:self.tailnet=self._listen(ip,self.port);self.tail_host=ip;self.engine.log("Also reachable over Tailscale at "+ip)
            except OSError as e:self.engine.log_once("tailscale","Tailscale address is not available: "+str(e),"Warning")
    def watch(self,host):
        """Keep an enabled server alive across reboots, Wi-Fi drops and new addresses. Returns the address in use."""
        found=addresses()
        if not found:return self.host or host
        want=host if host in found else found[0]
        with self.lock:
            if self.server and self.host==want:self._tailscale();return want
            keep=(self.pair_token,self.pair_expiry,self.pair_role)
            if self.server:self.stop()
            self.start(want)
            self.pair_token,self.pair_expiry,self.pair_role=keep
        if host and want!=host:self.engine.log(f"This PC's address changed from {host} to {want}.","Warning")
        return want
    def stop(self):
        with self.lock:
            servers=[self.server,self.tailnet];self.server=self.tailnet=None;self.tail_host="";self.pair_token=None;self.pair_expiry=0
            self.announcer.stop()
        for server in servers:
            if server:server.shutdown();server.server_close()
    def pair_code(self,role="pixel"):
        if role not in ROLES:raise ValueError("Unknown device type.")
        with self.lock:
            if not self.server:raise ValueError("Start the server first.")
            self.pair_token=secrets.token_urlsafe(32);self.pair_expiry=time.time()+600;self.pair_role=role
            urls=[f"https://{h}:{self.port}" for h in (self.host,self.tail_host) if h]
            if role=="iphone":return f"PB2|{','.join(urls)}|{self.fingerprint}|{self.pair_token}"
            return f"PB1|{urls[0]}|{self.fingerprint}|{self.pair_token}"
    def revoke(self,device=None):
        """Without a device, unpairs the Pixel. iPhones are removed one at a time."""
        with self.lock:
            with self.engine.db() as c:
                if device:c.execute("DELETE FROM gateway_device WHERE id=?",(str(device),))
                else:c.execute("DELETE FROM gateway_device WHERE role='pixel'")
            self.pair_token=None;self.pair_expiry=0
        self.engine.log("Device pairing revoked.")
    def pair(self,data):
        device=str(data.get("device_id",""));name=str(data.get("name","Device"))[:80]
        token=str(data.get("code",""))
        if not re.fullmatch(r"[A-Za-z0-9-]{15,80}",device):raise ValueError("Invalid device ID")
        with self.lock:
            if not self.pair_token or time.time()>self.pair_expiry or not hmac.compare_digest(token.encode(),self.pair_token.encode()):raise PermissionError("Invalid or expired pairing code")
            role=self.pair_role;secret=secrets.token_urlsafe(32)
            with self.engine.db() as c:
                # One Pixel at a time; several iPhones may be paired. Pairing one never disconnects the other kind.
                if role=="pixel":c.execute("DELETE FROM gateway_device WHERE role='pixel'")
                c.execute("DELETE FROM gateway_device WHERE id=?",(device,))
                c.execute("INSERT INTO gateway_device(id,name,token_hash,last_seen,role) VALUES(?,?,?,?,?)",(device,name,digest(secret),time.time(),role))
            self.pair_token=None;self.pair_expiry=0
        self.engine.log(("iPhone" if role=="iphone" else "Pixel")+" paired: "+name)
        return {"token":secret,"protocol":2 if role=="iphone" else 1,"role":role,"hub":socket.gethostname()[:80]}
    def auth(self,header):
        if not header.startswith("Bearer ") or len(header)>150:raise PermissionError("Pair this device first")
        with self.engine.db() as c:
            row=c.execute("SELECT * FROM gateway_device WHERE token_hash=?",(digest(header[7:]),)).fetchone()
            if not row:raise PermissionError("Pairing is invalid or revoked")
            c.execute("UPDATE gateway_device SET last_seen=? WHERE id=?",(time.time(),row["id"]))
        return row
    def summary(self,who):
        x={"protocol":1,"pending":self.engine.stats()["pending"]}
        if who["role"]=="iphone":
            path=self.library();x.update(protocol=2,ready=bool(path and Path(path).is_dir()),hub=socket.gethostname()[:80],**self.engine.phone_stats(who["id"]),stored=self._stored(),pixel=self._pixel())
        return x
    # What the iPhone's Devices tab shows. Optional: older iPhone apps ignore both.
    def _stored(self):
        with self.engine.db() as c:return c.execute("SELECT COUNT(*) FROM media WHERE kind IN ('Photo','Video') AND origin!='live' AND integrity='verified'").fetchone()[0]
    def _pixel(self):
        with self.engine.db() as c:
            x=c.execute("SELECT name,last_seen,free_bytes,battery,charging FROM gateway_device WHERE role='pixel'").fetchone()
            n=c.execute("SELECT COUNT(*) FROM gateway_receipt").fetchone()[0]
        return dict(name=x["name"],online=time.time()-x["last_seen"]<45,last_seen=int(x["last_seen"]),free_bytes=x["free_bytes"],battery=x["battery"],charging=x["charging"],delivered=n) if x else None
    def report(self,device,data):
        free=int(data.get("free_bytes",0));battery=int(data.get("battery",-1));waiting=int(data.get("waiting",-1));charging=data.get("charging");charging=int(charging) if isinstance(charging,bool) else -1
        if not 0<=free<2**62 or not -1<=battery<=100 or not -1<=waiting<10**9:raise ValueError("Invalid device report")
        with self.engine.db() as c:c.execute("UPDATE gateway_device SET free_bytes=?,battery=?,waiting=?,charging=? WHERE id=?",(free,battery,waiting,charging,device))
    def status(self):
        with self.engine.db() as c:
            devices=[dict(x) for x in c.execute("SELECT id,name,last_seen,free_bytes,battery,waiting,charging,role FROM gateway_device ORDER BY last_seen DESC")]
            delivered=c.execute("SELECT COUNT(*),COALESCE(SUM(bytes),0) FROM gateway_receipt").fetchone()
        for d in devices:d["online"]=bool(self.server and time.time()-d["last_seen"]<45)
        phones=[d for d in devices if d["role"]=="iphone"]
        for d in phones:d.update(self.engine.phone_stats(d["id"]),sending=self._sending(d["id"]))
        device=next((d for d in devices if d["role"]=="pixel"),None)
        return dict(running=self.server is not None,addresses=addresses(),phones=phones,tailscale=self.tail_host,host=self.host,port=self.port,device=device,delivered=delivered[0],delivered_bytes=delivered[1])
    def manifest(self):
        with self.engine.db() as c:
            rows=c.execute(f"""SELECT sha,name,size,kind,media_date,
                EXISTS(SELECT 1 FROM phone_items i JOIN phone_items v ON v.device_id=i.device_id AND v.asset_id=i.asset_id AND v.resource IN ('pairedVideo','fullSizePairedVideo') WHERE i.sha=media.sha) live,
                EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=media.sha AND i.resource LIKE 'fullSize%') edited
                FROM media WHERE {READY} ORDER BY size>5000000000,added,sha LIMIT 50""").fetchall()
        result=[]
        for row in rows:
            x=dict(row);x["live"]=bool(x["live"]);x["edited"]=bool(x["edited"]);x["mime"]=MIME.get(Path(x["name"]).suffix.lower(),mimetypes.guess_type(x["name"])[0] or "application/octet-stream")
            result.append(x)
        return {"files":result}
    def entry(self,sha):
        if not SHA.fullmatch(sha):raise ValueError("Invalid identifier")
        with self.engine.db() as c:
            row=c.execute(f"SELECT * FROM media WHERE sha=? AND {READY}",(sha,)).fetchone()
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

    def _sending(self,device):
        x=self.active.get(device)
        return x if x and time.time()-x["time"]<20 else None
    # --- iPhone uploads -----------------------------------------------------------------
    def _library(self):
        path=self.library()
        if not path:raise Unavailable("Choose a master library in Sandook on the PC first.")
        if not Path(path).is_dir():raise Unavailable("The master library drive is not available on the PC.")
        return path
    @staticmethod
    def _meta(x):
        if not isinstance(x,dict):raise ValueError("Invalid item")
        sha=str(x.get("sha",""));size=x.get("size");asset=str(x.get("asset_id",""));resource=str(x.get("resource",""));raw=str(x.get("name",""))
        if not SHA.fullmatch(sha):raise ValueError("Invalid identifier")
        if type(size)!=int or not 0<size<=MAX_FILE:raise ValueError("Invalid file size")
        if not 0<len(asset)<=200 or resource not in RESOURCES or not 0<len(raw)<=255:raise ValueError("Invalid item details")
        stem,ext=safe_name(raw)
        if ext.lower() not in MEDIA|SIDECARS:raise ValueError("Unsupported file type: "+(ext or "none"))
        captured=None
        if x.get("captured_at"):
            captured=dt.datetime.fromisoformat(str(x["captured_at"]).replace("Z","+00:00"))
            if captured.tzinfo:captured=captured.astimezone().replace(tzinfo=None)
        # How the item got onto the phone, from app 0.7. A value this PC does not know must not pass as a camera photo.
        origin=x.get("origin") or ""
        if origin and origin not in ORIGINS:origin="added"
        return dict(sha=sha,size=size,asset_id=asset,resource=resource,name=stem+ext,captured=captured,origin=origin)
    def check(self,device,data):
        items=data.get("items")
        if not isinstance(items,list) or not 0<len(items)<=500:raise ValueError("Send 1 to 500 items")
        self._library();metas=[self._meta(x) for x in items];states=self.engine.lookup({m["sha"] for m in metas})
        for m in metas:
            if states[m["sha"]] not in ("missing","deleted"):self.engine.record_phone_item(device,m)
        return {"states":states}
    def begin(self,device,data):
        meta=self._meta(data);library=self._library();state=self.engine.lookup([meta["sha"]])[meta["sha"]]
        # Every iPhone app shows this sentence with the photo and goes on with the next one.
        if state=="deleted":raise ValueError("You deleted it from your PC, so it isn't sent again.")
        if state!="missing":
            self.engine.record_phone_item(device,meta);return {"state":state,"offset":meta["size"]}
        part=self.engine.part_path(library,meta["sha"]);have=part.stat().st_size if part.exists() else 0
        if have>meta["size"]:part.unlink();have=0
        if shutil.disk_usage(library).free<meta["size"]-have+1024**3:raise Unavailable("The PC's library drive is almost full.")
        with self.lock:
            if len(self.uploads)>2000:self.uploads.clear()
            self.uploads[device,meta["sha"]]=meta
        if have==meta["size"]:
            with self._exclusive(meta["sha"]):return self._finish(library,device,meta)
        return {"state":"upload","offset":have}
    def _finish(self,library,device,meta):
        result=self.engine.finish_upload(library,device,meta)
        if result=="mismatch":raise Conflict("Checksum mismatch: send this file again from the start.",code="checksum_mismatch",offset=0)
        self.uploads.pop((device,meta["sha"]),None)
        return {"state":"archived","result":result,"offset":meta["size"]}
    def receive(self,device,sha,offset,length,stream):
        meta=self.uploads.get((device,sha))
        if not meta:raise Conflict("Call begin before sending this file.",code="begin_required")
        with self._exclusive(sha):
            library=self._library();part=self.engine.part_path(library,sha);have=part.stat().st_size if part.exists() else 0
            if offset!=have:raise Conflict("Resume from the given offset.",code="offset",offset=have)
            if length<=0 or offset+length>meta["size"]:raise ValueError("Invalid upload length")
            with part.open("ab") as f:
                remaining=length
                while remaining:
                    chunk=stream.read1(min(1024*1024,remaining))
                    if not chunk:break
                    f.write(chunk);remaining-=len(chunk)
                    self.active[device]={"name":meta["name"],"progress":(offset+length-remaining)/meta["size"],"time":time.time()}
                f.flush();os.fsync(f.fileno())
            if remaining:raise ConnectionResetError()
            if offset+length<meta["size"]:return {"state":"upload","offset":offset+length}
            return self._finish(library,device,meta)
    @contextmanager
    def _exclusive(self,sha):
        with self.lock:lock=self.upload_locks.setdefault(sha,threading.Lock())
        if not lock.acquire(timeout=5):raise Conflict("This file is already being received.",code="busy")
        try:yield
        finally:lock.release()

class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*args):pass
    def send_json(self,status,data):
        raw=json.dumps(data,separators=(",",":")).encode("utf-8")
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(raw)
    def body(self,limit=8192):
        if self.headers.get("Transfer-Encoding"):raise ValueError("Unsupported transfer encoding")
        n=int(self.headers.get("Content-Length","0"))
        if not 0<n<=limit:raise ValueError("Invalid request size")
        data=json.loads(self.rfile.read(n).decode("utf-8"))
        if not isinstance(data,dict):raise ValueError("Invalid body")
        return data
    def run_request(self,method):
        g=self.server.gateway
        if not allowed(self.client_address[0],g.loopback):raise PermissionError("Private network only")
        path=urlsplit(self.path).path
        if method=="POST" and path=="/v1/pair":return self.send_json(200,g.pair(self.body()))
        who=g.auth(self.headers.get("Authorization",""));device,role=who["id"],who["role"]
        if method=="GET" and path=="/v1/status":return self.send_json(200,g.summary(who))
        if method=="POST" and path=="/v1/heartbeat":
            g.report(device,self.body());return self.send_json(200,g.summary(who))
        if role=="iphone":
            if method=="POST" and path=="/v1/check":return self.send_json(200,g.check(device,self.body(MAX_JSON)))
            if method=="POST" and path=="/v1/upload/begin":return self.send_json(200,g.begin(device,self.body()))
            if method=="PUT" and path.startswith("/v1/upload/"):
                if self.headers.get("Transfer-Encoding"):raise ValueError("Send a Content-Length")
                return self.send_json(200,g.receive(device,path.rsplit("/",1)[-1],int(self.headers.get("Upload-Offset","-1")),int(self.headers.get("Content-Length","0")),self.rfile))
            raise Forbidden("Not available to this device")
        if method=="GET" and path=="/v1/manifest":return self.send_json(200,g.manifest())
        if method=="POST" and path=="/v1/receipt":return self.send_json(200,g.receipt(device,self.body()))
        if method=="GET" and path.startswith("/v1/thumb/"):
            sha=g.entry(path.rsplit("/",1)[-1])["sha"];raw=g.thumbs.get(sha)
            if not raw:raise FileNotFoundError("No preview for this file")
            self.send_response(200);self.send_header("Content-Type","image/jpeg");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw);return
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
        except Forbidden as e:self.send_json(403,{"error":str(e)})
        except Unavailable as e:self.send_json(503,{"error":str(e)})
        except Conflict as e:self.refuse(409,{"error":str(e),**e.extra})
        except FileNotFoundError as e:self.send_json(404,{"error":str(e)})
        except (ValueError,TypeError,OverflowError) as e:self.send_json(400,{"error":str(e)})
        except (BrokenPipeError,ConnectionResetError,ssl.SSLError,TimeoutError):pass
        except Exception as e:
            self.server.gateway.engine.log_once("gateway "+type(e).__name__,"Server problem: "+str(e))
            try:self.send_json(500,{"error":"Gateway operation failed"})
            except OSError:pass
    def refuse(self,status,data):
        # Read a small unread body first, otherwise the phone sees a dropped connection instead of the reason.
        n=int(self.headers.get("Content-Length","0"))
        if data.get("code") in ("begin_required","busy","offset") and n<=32*1024*1024:
            while n>0:
                chunk=self.rfile.read(min(65536,n))
                if not chunk:break
                n-=len(chunk)
        self.send_json(status,data)
    def do_PUT(self):self.dispatch("PUT")
    def do_GET(self):self.dispatch("GET")
    def do_POST(self):self.dispatch("POST")
