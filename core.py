"""PhotoBridge local archive engine. No network listeners or destructive actions."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager

MEDIA = {".jpg",".jpeg",".heic",".heif",".png",".gif",".webp",".tif",".tiff",".bmp",
         ".dng",".raw",".cr2",".cr3",".arw",".nef",".raf",".rw2",".avif",
         ".mov",".mp4",".m4v",".avi",".mkv",".3gp",".mts",".m2ts",".mpeg",".mpg"}
SIDECARS = {".aae",".xmp"}
VIDEO = {".mov",".mp4",".m4v",".avi",".mkv",".3gp",".mts",".m2ts",".mpeg",".mpg"}
CHUNK = 4 * 1024 * 1024
UPLOADS = "PhotoBridge-Uploads"
CONTROL = "PhotoBridge-Control"
UPLOAD_ID = re.compile(r"^([a-f0-9]{64})(?:-[a-zA-Z0-9-]{1,64})?$")

def stamp():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")

def canonical(p):
    return Path(p).expanduser().resolve()

def overlap(a,b):
    a,b=canonical(a),canonical(b)
    return a == b or a in b.parents or b in a.parents

def hash_file(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for chunk in iter(lambda:f.read(CHUNK),b""): h.update(chunk)
    return h.hexdigest()

def signature(p):
    s=p.stat()
    return s.st_size,s.st_mtime_ns

def media_type(p):
    ext=p.suffix.lower()
    return "Sidecar" if ext in SIDECARS else "Video" if ext in VIDEO else "Photo"

def file_date(p):
    # Original embedded date when Pillow can read it; otherwise use filesystem mtime.
    if media_type(p)=="Photo":
        try:
            from PIL import Image
            with Image.open(p) as im:
                ex=im.getexif()
                sub=ex.get_ifd(34665) if hasattr(ex,"get_ifd") else {}
                val=sub.get(36867) or ex.get(36867) or ex.get(306)
                if val:
                    return dt.datetime.strptime(str(val)[:19],"%Y:%m:%d %H:%M:%S"),"EXIF"
        except Exception: pass
    return dt.datetime.fromtimestamp(p.stat().st_mtime),"File modified time"

def candidate_files(root):
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:]=sorted(d for d in dirs if not (Path(base)==root and d.casefold() in {UPLOADS.casefold(),CONTROL.casefold()}) and not d.startswith(".") and not (Path(base)/d).is_symlink() and not is_reparse(Path(base)/d))
        for name in sorted(files):
            p=Path(base)/name
            if name.startswith(".") or p.suffix.lower() not in MEDIA|SIDECARS or p.is_symlink() or is_reparse(p):
                continue
            yield p

def is_reparse(p):
    try: return bool(getattr(p.lstat(),"st_file_attributes",0)&0x400)
    except OSError: return True

class Engine:
    def __init__(self,db_path):
        self.db_path=Path(db_path)
        self.db_path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS media(
              sha TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
              size INTEGER NOT NULL, kind TEXT NOT NULL, media_date TEXT NOT NULL,
              date_source TEXT NOT NULL, added TEXT NOT NULL, source TEXT NOT NULL,
              integrity TEXT NOT NULL DEFAULT 'verified', checked TEXT NOT NULL,
              queue_state TEXT NOT NULL, cloud_state TEXT NOT NULL DEFAULT 'unverified');
            CREATE TABLE IF NOT EXISTS sources(
              path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
              sha TEXT NOT NULL REFERENCES media(sha), duplicate INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY, time TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS index_checks(sha TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL, ctime INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS media_queue ON media(queue_state);
            CREATE INDEX IF NOT EXISTS media_date_idx ON media(media_date);
            """)
        self.observed={}
        self._pending_uploads={}
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.db_path,timeout=20)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            with c: yield c
        finally: c.close()
    def log(self,msg,level="Info",c=None):
        if c is not None:
            c.execute("INSERT INTO events(time,level,message) VALUES(?,?,?)",(stamp(),level,msg))
        else:
            with self.db() as connection: self.log(msg,level,connection)
    def scan(self,source,library,origin="Resilio",hold=False,settle=30,progress=lambda *_:None,stop=lambda:False):
        root,master=canonical(source),canonical(library)
        if not root.is_dir(): raise ValueError("Source folder is not available.")
        if overlap(root,master): raise ValueError("Source and master library must be separate (not nested).")
        master.mkdir(parents=True,exist_ok=True)
        count={"added":0,"duplicate":0,"waiting":0,"skipped":0,"errors":0}
        seen=set()
        for p in candidate_files(root):
            if stop(): break
            key=str(p)
            seen.add(key)
            try:
                sig=signature(p)
                if sig[0]==0:
                    count["waiting"]+=1; continue
                with self.db() as c:
                    prior=c.execute("SELECT s.*,m.integrity FROM sources s JOIN media m ON s.sha=m.sha WHERE s.path=?",(key,)).fetchone()
                if prior and (prior["size"],prior["mtime"])==sig:
                    count["skipped"]+=1; continue
                t=time.monotonic()
                old=self.observed.get(key)
                if not old or old[0]!=sig: self.observed[key]=(sig,t)
                if settle and (not old or old[0]!=sig or t-old[1]<settle):
                    count["waiting"]+=1; continue
                progress("Archiving "+p.name)
                result=self.ingest(p,master,origin,hold,sig,stop)
                count[result]+=1
                self.observed.pop(key,None)
            except InterruptedError: break
            except Exception as e:
                count["errors"]+=1
                self.log(f"{p.name}: {e}","Error")
        for key in list(self.observed):
            if key not in seen and self._beneath(key,root): self.observed.pop(key,None)
        if count["added"] or count["duplicate"] or count["errors"]:
            self.log(f"{origin} scan: {count['added']} archived, {count['duplicate']} duplicates, {count['errors']} errors.")
        return count
    @staticmethod
    def _beneath(p,root):
        try: Path(p).relative_to(root); return True
        except ValueError: return False
    def ingest(self,p,master,origin,hold,sig,stop,expected=None):
        digest=hash_file(p)
        if stop(): raise InterruptedError()
        if signature(p)!=sig or expected is not None and digest!=expected: return "waiting"
        with self.db() as c:
            existing=c.execute("SELECT * FROM media WHERE sha=?",(digest,)).fetchone()
            if existing:
                # A missing or modified master is never silently treated as healthy.
                old=Path(existing["path"])
                valid=old.is_file() and old.stat().st_size==sig[0] and hash_file(old)==digest
                if not valid:
                    c.execute("UPDATE media SET integrity='error',checked=? WHERE sha=?",(stamp(),digest))
                    self.log(f"Master copy needs attention: {existing['name']}","Error",c)
                    return "errors"
                if signature(p)!=sig: return "waiting"
                c.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,1)",(str(p),*sig,digest))
                return "duplicate"
        date,date_source=file_date(p)
        folder=master/str(date.year)/f"{date.month:02d}"
        folder.mkdir(parents=True,exist_ok=True)
        if not canonical(folder).is_relative_to(master):
            raise ValueError("Destination resolves outside master library.")
        stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",p.stem).rstrip(" .")[:80] or "media"
        dest=folder/f"{stem}__{digest}{p.suffix.lower()}"
        stage=folder/f".photobridge-{uuid.uuid4().hex}.part"
        try:
            h=hashlib.sha256()
            with p.open("rb") as src,stage.open("xb") as dst:
                while True:
                    if stop(): raise InterruptedError()
                    data=src.read(CHUNK)
                    if not data: break
                    dst.write(data); h.update(data)
                dst.flush(); os.fsync(dst.fileno())
            if signature(p)!=sig or h.hexdigest()!=digest: return "waiting"
            if stage.stat().st_size!=sig[0] or hash_file(stage)!=digest:
                raise IOError("Staged copy failed verification.")
            shutil.copystat(p,stage)
            if dest.exists():
                if not dest.is_file() or hash_file(dest)!=digest: raise IOError("Destination collision; nothing overwritten.")
            else:
                # Link atomically without ever overwriting an existing original.
                # FAT/exFAT do not support hard links; exclusive-create fallback.
                try: os.link(stage,dest)
                except FileExistsError: raise IOError("Destination collision; nothing overwritten.")
                except OSError:
                    # On Windows rename is atomic and refuses existing paths.
                    if os.name=="nt": os.rename(stage,dest)
                    else: raise
            if hash_file(dest)!=digest: raise IOError("Published copy failed verification.")
            kind=media_type(p)
            state="local_only" if kind=="Sidecar" else "held" if hold else "queued"
            with self.db() as c:
                c.execute("INSERT INTO media VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (digest,p.name,str(dest),sig[0],kind,date.isoformat(),date_source,stamp(),origin,"verified",stamp(),state,"unverified"))
                c.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,0)",(str(p),*sig,digest))
                st=dest.stat()
                c.execute("INSERT OR REPLACE INTO index_checks VALUES(?,?,?,?,?)",(digest,str(dest),st.st_size,st.st_mtime_ns,st.st_ctime_ns))
            return "added"
        finally:
            # Only remove our own temporary file; never touch Resilio or archived files.
            try: stage.unlink(missing_ok=True)
            except OSError: pass
    def shortcut_dirs(self, source):
        root=canonical(source)
        if not root.is_dir(): raise ValueError("Incoming folder unavailable.")
        result=[]
        for name in (UPLOADS,CONTROL):
            p=root/name
            if p.is_symlink() or p.exists() and (is_reparse(p) or not p.is_dir()): raise ValueError("Unsafe Shortcuts folder: "+name)
            p.mkdir(exist_ok=True)
            if canonical(p).parent!=root: raise ValueError("Shortcuts folder resolves outside incoming folder.")
            result.append(p)
        return result
    def scan_shortcuts(self,source,library,progress=lambda *_:None,stop=lambda:False):
        uploads,_=self.shortcut_dirs(source)
        master=canonical(library)
        if overlap(uploads,master):raise ValueError("Master and incoming folders must be separate.")
        master.mkdir(parents=True,exist_ok=True)
        count={k:0 for k in ("added","duplicate","waiting","skipped","errors")}
        seen=set()
        for folder in sorted(uploads.iterdir()):
            if stop():break
            m=UPLOAD_ID.fullmatch(folder.name)
            if not m or not folder.is_dir() or folder.is_symlink() or is_reparse(folder):continue
            expected=m.group(1)
            for p in sorted(folder.iterdir()):
                if stop():break
                if not p.is_file() or p.is_symlink() or is_reparse(p) or p.suffix.lower() not in MEDIA|SIDECARS or p.name.startswith("."):continue
                try:
                    sig=signature(p)
                    key=str(p);seen.add(key)
                    if self._pending_uploads.get(key)==sig:count["waiting"]+=1;continue
                    if not sig[0]:count["waiting"]+=1;continue
                    with self.db() as c:
                        prior=c.execute("SELECT s.sha,s.size,s.mtime,m.integrity FROM sources s JOIN media m ON s.sha=m.sha WHERE s.path=?",(str(p),)).fetchone()
                    if prior and prior["sha"]==expected and prior["integrity"]=="verified" and (prior["size"],prior["mtime"])==sig:
                        count["skipped"]+=1;continue
                    progress("Checking iPhone upload: "+p.name)
                    result=self.ingest(p,master,"Shortcuts",False,sig,stop,expected)
                    count[result]+=1
                    if result=="waiting":self._pending_uploads[key]=sig
                    else:self._pending_uploads.pop(key,None)
                except InterruptedError:return count
                except Exception as e:
                    count["errors"]+=1;self.log(f"Shortcuts {p.name}: {e}","Error")
        for key in list(self._pending_uploads):
            if key not in seen:self._pending_uploads.pop(key,None)
        if count["added"] or count["duplicate"] or count["errors"]:self.log(f"Shortcuts: {count['added']} archived, {count['duplicate']} duplicates, {count['errors']} errors.")
        return count
    def export_index(self,source,progress=lambda *_:None,stop=lambda:False):
        _,control=self.shortcut_dirs(source)
        with self.db() as c:
            rows=[dict(x) for x in c.execute("""SELECT m.sha,m.name,m.path,m.size,m.kind,m.integrity,
              v.path AS vpath,v.size AS vsize,v.mtime AS vmtime,v.ctime AS vctime
              FROM media m LEFT JOIN index_checks v ON m.sha=v.sha ORDER BY m.sha""")]
        files={}
        for i,x in enumerate(rows):
            if stop():raise InterruptedError()
            if x["integrity"]!="verified":continue
            try:
                p=Path(x["path"])
                if not p.is_file() or p.is_symlink() or is_reparse(p):raise OSError("Archive missing")
                st=p.stat();sig=(str(p),st.st_size,st.st_mtime_ns,st.st_ctime_ns)
                if st.st_size!=x["size"]:raise OSError("Archive size changed")
                if sig!=(x["vpath"],x["vsize"],x["vmtime"],x["vctime"]):
                    progress(f"Verifying archive for iPhone index: {i+1}/{len(rows)}")
                    if hash_file(p)!=x["sha"]:raise OSError("Archive checksum changed")
                    st2=p.stat()
                    if (str(p),st2.st_size,st2.st_mtime_ns,st2.st_ctime_ns)!=sig:raise OSError("Archive changed during verification")
                    with self.db() as c:c.execute("INSERT OR REPLACE INTO index_checks VALUES(?,?,?,?,?)",(x["sha"],*sig))
                files[x["sha"]]={"name":x["name"],"size":x["size"],"kind":x["kind"]}
            except OSError as e:
                with self.db() as c:
                    c.execute("UPDATE media SET integrity='error',checked=? WHERE sha=?",(stamp(),x["sha"]))
                    c.execute("DELETE FROM index_checks WHERE sha=?",(x["sha"],))
                    self.log("Index excluded "+x["name"]+": "+str(e),"Error",c)
        # No private paths, credentials, or capture/location metadata are exported.
        data={"schema":1,"hashes":list(files),"files":files}
        dst=control/"backup-index.json"
        if dst.is_symlink() or (dst.exists() and is_reparse(dst)):raise ValueError("Unsafe backup-index file.")
        # Always republish on a scheduled scan, keeping the heartbeat current.
        data["generated_at"]=stamp()
        temp=control/(".index-"+uuid.uuid4().hex+".part")
        try:
            with temp.open("x",encoding="utf-8") as f:
                json.dump(data,f,ensure_ascii=False,separators=(",",":"));f.flush();os.fsync(f.fileno())
            os.replace(temp,dst)
        finally:temp.unlink(missing_ok=True)
        return len(files)
    def stats(self):
        with self.db() as c:
            a=dict(c.execute("""SELECT count(*) count,coalesce(sum(size),0) bytes,
                coalesce(sum(CASE WHEN kind='Photo' THEN 1 ELSE 0 END),0) photos,
                coalesce(sum(CASE WHEN kind='Video' THEN 1 ELSE 0 END),0) videos,
                coalesce(sum(CASE WHEN integrity='verified' THEN size ELSE 0 END),0) verified_bytes,
                coalesce(sum(CASE WHEN queue_state='queued' AND integrity='verified' THEN size ELSE 0 END),0) pending_bytes,
                coalesce(sum(CASE WHEN queue_state='queued' AND integrity='verified' THEN 1 ELSE 0 END),0) pending,
                coalesce(sum(CASE WHEN queue_state='held' THEN 1 ELSE 0 END),0) held,
                coalesce(sum(CASE WHEN integrity!='verified' THEN 1 ELSE 0 END),0) errors,
                coalesce(sum(CASE WHEN cloud_state='user_confirmed' THEN size ELSE 0 END),0) confirmed
                FROM media""").fetchone())
            a["duplicates"]=c.execute("SELECT count(*) FROM sources WHERE duplicate=1").fetchone()[0]
            a["last_received"]=c.execute("SELECT max(added) FROM media WHERE source IN ('Resilio','Shortcuts')").fetchone()[0]
            return a
    def list_media(self,query="",state=None,limit=500,offset=0):
        sql="SELECT * FROM media WHERE name LIKE ?"
        args=["%"+query+"%"]
        if state:
            sql+=" AND queue_state=?"; args.append(state)
        sql+=" ORDER BY media_date DESC,sha LIMIT ? OFFSET ?"; args.extend([limit,offset])
        with self.db() as c: return [dict(x) for x in c.execute(sql,args)]
    def set_queue(self,hashes,state):
        if state not in ("queued","held"): raise ValueError("Bad queue state")
        with self.db() as c:
            c.executemany("UPDATE media SET queue_state=? WHERE sha=? AND integrity='verified' AND queue_state IN ('queued','held','delivered')",[(state,x) for x in hashes])
            self.log(f"Queue set to {state} for {len(hashes)} selected items.",c=c)
    def set_cloud(self,hashes,confirmed):
        with self.db() as c:
            c.executemany("UPDATE media SET cloud_state=? WHERE sha=?",[
                ("user_confirmed" if confirmed else "unverified",x) for x in hashes])
            self.log(f"Cloud status changed manually for {len(hashes)} items.",c=c)
    def verify(self,progress=lambda *_:None,stop=lambda:False):
        with self.db() as c: rows=[dict(x) for x in c.execute("SELECT * FROM media")]
        ok=bad=0
        for i,x in enumerate(rows):
            if stop(): break
            progress(f"Verifying {i+1}/{len(rows)}: {x['name']}")
            try: valid=Path(x["path"]).is_file() and hash_file(x["path"])==x["sha"]
            except OSError: valid=False
            with self.db() as c:
                c.execute("UPDATE media SET integrity=?,checked=? WHERE sha=?",("verified" if valid else "error",stamp(),x["sha"]))
                if not valid:
                    c.execute("DELETE FROM index_checks WHERE sha=?",(x["sha"],))
                    self.log("Missing or changed master: "+x["name"],"Error",c)
            if valid: ok+=1
            else: bad+=1
        self.log(f"Verification: {ok} passed, {bad} failed.")
        return ok,bad
    def events(self,limit=300):
        with self.db() as c: return [dict(x) for x in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?",(limit,))]
    def queued_manifest(self):
        with self.db() as c:
            return [dict(x) for x in c.execute("SELECT sha,name,size,kind,media_date FROM media WHERE queue_state='queued' AND integrity='verified' ORDER BY added,sha")]
