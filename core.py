"""PhotoBridge local archive engine. No network listeners. Library files leave only through delete(), on the owner's request."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from origin import HEIF,CAMERA,SCREENSHOT,OTHER,LIVE,moov,read_origin

MEDIA = {".jpg",".jpeg",".heic",".heif",".png",".gif",".webp",".tif",".tiff",".bmp",
         ".dng",".raw",".cr2",".cr3",".arw",".nef",".raf",".rw2",".avif",
         ".mov",".mp4",".m4v",".avi",".mkv",".3gp",".mts",".m2ts",".mpeg",".mpg"}
SIDECARS = {".aae",".xmp"}
VIDEO = {".mov",".mp4",".m4v",".avi",".mkv",".3gp",".mts",".m2ts",".mpeg",".mpg"}
CHUNK = 4 * 1024 * 1024
UPLOADS = "PhotoBridge-Uploads"
CONTROL = "PhotoBridge-Control"
PARTS = ".photobridge-incoming"
SCHEMA = 3
GOOGLE_PHOTO_LIMIT = 200 * 1024 * 1024
GOOGLE_VIDEO_LIMIT = 10 * 1024 ** 3
SHA_RE = re.compile(r"^[a-f0-9]{64}$")
RESERVED = {"con","prn","aux","nul",*(f"com{i}" for i in range(1,10)),*(f"lpt{i}" for i in range(1,10))}
MISMATCH_AFTER = 60
# More files than this vanishing at once may be a mistake or a drive problem, so the owner is asked.
ASK_ABOVE = 50
COUNTS = ("added","duplicate","repaired","waiting","mismatch","skipped","errors")
# What the Pixel may see. A file whose origin was never checked is not offered, unless the owner chose it.
READY="queue_state='queued' AND integrity='verified' AND kind IN ('Photo','Video') AND (origin!='' OR choice='user')"
# Taken with one of the owner's cameras, and not contradicted by the iPhone app (AirDrop, downloads, screenshots).
MINE=f"""origin='{CAMERA}' AND camera IN (SELECT model FROM cameras WHERE mine=1)
  AND (NOT EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=media.sha AND i.origin!='')
       OR EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=media.sha AND i.origin='{CAMERA}'))"""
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

def safe_name(name):
    """Original filename, changed only where Windows cannot store it."""
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",str(name)).strip()
    p=Path(name);ext=p.suffix[:16].rstrip(" .");stem=(name[:-len(p.suffix)] if p.suffix else name).rstrip(" .").lstrip(".")[:120].rstrip(" .") or "media"
    if stem.split(".")[0].casefold() in RESERVED:stem="_"+stem
    return stem,ext

def video_date(p):
    """Capture date from QuickTime/MP4 metadata, without reading the video itself."""
    data=moov(p)
    if not data:return None
    # Apple writes the local capture time with its UTC offset.
    m=re.search(rb"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[+-]\d\d:?\d\d",data)
    if m:return dt.datetime.strptime(m[1].decode(),"%Y-%m-%dT%H:%M:%S")
    i=data.find(b"mvhd")
    if i<0:return None
    wide=data[i+4:i+5]==b"\x01";raw=data[i+8:i+(16 if wide else 12)]
    seconds=int.from_bytes(raw,"big")-2082844800
    if not 0<seconds<4102444800:return None
    return dt.datetime.fromtimestamp(seconds)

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
    elif media_type(p)=="Video":
        try:
            found=video_date(p)
            if found:return found,"Video metadata"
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
        self.write_lock=threading.RLock()
        self._errors={};self._bad={};self._index_last=None
        if self.db_path.exists() and self.db_path.stat().st_size:
            with self.db() as c:old=c.execute("PRAGMA user_version").fetchone()[0]
            if old<SCHEMA:self.backup(f"before-schema-{SCHEMA}")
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
            CREATE TABLE IF NOT EXISTS phone_items(
              device_id TEXT NOT NULL, asset_id TEXT NOT NULL, resource TEXT NOT NULL, sha TEXT NOT NULL,
              name TEXT NOT NULL, received TEXT NOT NULL, PRIMARY KEY(device_id,asset_id,resource,sha));
            CREATE INDEX IF NOT EXISTS phone_items_sha ON phone_items(sha);
            CREATE INDEX IF NOT EXISTS media_queue ON media(queue_state);
            CREATE INDEX IF NOT EXISTS media_date_idx ON media(media_date);
            CREATE TABLE IF NOT EXISTS cameras(model TEXT PRIMARY KEY, mine INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS old_backups(folder TEXT PRIMARY KEY, checked TEXT NOT NULL, complete INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS old_files(path TEXT PRIMARY KEY, folder TEXT NOT NULL, sha TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS old_files_sha ON old_files(sha);
            CREATE TABLE IF NOT EXISTS deleted(sha TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL, row TEXT NOT NULL, time TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS still_wanted(sha TEXT PRIMARY KEY);
            """)
            have={x["name"] for x in c.execute("PRAGMA table_info(media)")}
            for column in ("origin","camera","choice"):
                if column not in have:c.execute(f"ALTER TABLE media ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            # Files already held were held on purpose, so the camera rule never releases them.
            if "choice" not in have:c.execute("UPDATE media SET choice='user' WHERE queue_state='held'")
            if "origin" not in {x["name"] for x in c.execute("PRAGMA table_info(phone_items)")}:c.execute("ALTER TABLE phone_items ADD COLUMN origin TEXT NOT NULL DEFAULT ''")
            if c.execute("PRAGMA user_version").fetchone()[0]<SCHEMA:c.execute(f"PRAGMA user_version={SCHEMA}")
        self.observed={}
        self._pending_uploads={}
        self._ignored={};self._gone=set();self._not_back={};self.gone=[]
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
    def log_once(self,key,msg,level="Error"):
        """Log a repeating problem when it first appears or changes, not on every scan."""
        if self._errors.get(key)!=msg:
            self._errors[key]=msg;self.log(msg,level)
    def backup(self,label=None,keep=14):
        """Consistent copy of the tracking database. Dated copies rotate; labelled ones are kept."""
        folder=self.db_path.parent/"backups";folder.mkdir(exist_ok=True)
        dest=folder/f"library-{label or dt.date.today().isoformat()}.sqlite3"
        if dest.exists() and label is None:return dest
        temp=dest.with_suffix(".part");temp.unlink(missing_ok=True)
        src=sqlite3.connect(self.db_path,timeout=20);dst=sqlite3.connect(temp)
        try:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise IOError("Database backup failed its check.")
        finally:dst.close();src.close()
        os.replace(temp,dest)
        dated=sorted(p for p in folder.glob("library-*.sqlite3") if re.fullmatch(r"library-\d{4}-\d\d-\d\d\.sqlite3",p.name))
        for old in dated[:-keep]:old.unlink(missing_ok=True)
        return dest
    def scan(self,source,library,origin="Resilio",hold=False,settle=30,progress=lambda *_:None,stop=lambda:False):
        root,master=canonical(source),canonical(library)
        if not root.is_dir(): raise ValueError("Source folder is not available.")
        if overlap(root,master): raise ValueError("Source and master library must be separate (not nested).")
        master.mkdir(parents=True,exist_ok=True)
        count=dict.fromkeys(COUNTS,0)
        seen=set()
        for p in candidate_files(root):
            if stop(): break
            key=str(p)
            seen.add(key)
            try:
                sig=signature(p)
                if sig[0]==0:
                    count["waiting"]+=1; continue
                if origin!="Import" and self._ignored.get(key)==sig:
                    count["skipped"]+=1; continue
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
                self.log_once(key,f"{p.name}: {e}")
        for key in list(self.observed):
            if key not in seen and self._beneath(key,root): self.observed.pop(key,None)
        if count["added"] or count["duplicate"] or count["repaired"]:
            self.log(f"{origin} scan: {count['added']} archived, {count['duplicate']} duplicates, {count['repaired']} repaired, {count['errors']} errors.")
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
            # A deleted photo still in the incoming folder must not come back. Importing it by hand brings it back.
            if not existing and origin!="Import" and c.execute("SELECT 1 FROM deleted WHERE sha=?",(digest,)).fetchone():
                self._ignored[str(p)]=sig;return "skipped"
        if existing and self._healthy(existing,digest):
            if signature(p)!=sig: return "waiting"
            self._record_source(p,sig,digest,1)
            return "duplicate"
        date,date_source=file_date(p)
        folder=self._folder(master,date)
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
            result=self._commit(stage,folder,p.name,digest,sig[0],date,date_source,origin,hold)
            self._record_source(p,sig,digest,0)
            return result
        finally:
            # Only remove our own temporary file; never touch incoming or archived files.
            try: stage.unlink(missing_ok=True)
            except OSError: pass
    def _record_source(self,p,sig,digest,duplicate):
        with self.db() as c:c.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,?)",(str(p),*sig,digest,duplicate))
    @staticmethod
    def _healthy(row,digest):
        old=Path(row["path"])
        try:return row["integrity"]=="verified" and old.is_file() and old.stat().st_size==row["size"] and hash_file(old)==digest
        except OSError:return False
    @staticmethod
    def _folder(master,date):
        folder=master/str(date.year)/f"{date.month:02d}"
        folder.mkdir(parents=True,exist_ok=True)
        if not canonical(folder).is_relative_to(canonical(master)):raise ValueError("Destination resolves outside master library.")
        return folder
    @staticmethod
    def _place(stage,folder,stem,ext,digest,size):
        """Publish under the original name; add (2), (3)... only when a different file has it."""
        for n in range(1,100000):
            dest=folder/(f"{stem}{ext}" if n==1 else f"{stem} ({n}){ext}")
            if dest.exists():
                if dest.is_file() and dest.stat().st_size==size and hash_file(dest)==digest:return dest
                continue
            # Link atomically without ever overwriting an existing original.
            try: os.link(stage,dest)
            except FileExistsError: continue
            except OSError:
                # FAT/exFAT have no hard links. On Windows rename is atomic and refuses existing paths.
                if os.name!="nt": raise
                try: os.rename(stage,dest)
                except FileExistsError: continue
            return dest
        raise IOError("Too many files share this name.")
    def _commit(self,stage,folder,name,digest,size,date,date_source,source,hold,partner=None,live=False):
        """Move a verified staged file into the library and record it. Also repairs a damaged copy."""
        with self.write_lock:
            with self.db() as c:row=c.execute("SELECT * FROM media WHERE sha=?",(digest,)).fetchone()
            if row and self._healthy(row,digest):return "duplicate"
            stem,ext=safe_name(name)
            if partner and Path(partner).parent.is_dir():folder,stem=Path(partner).parent,Path(partner).stem
            if row:
                old=Path(row["path"])
                if old.is_file():
                    if old.stat().st_size==size and hash_file(old)==digest:
                        self._mark(digest,old,"verified");return "repaired"
                    aside=old.with_name(f"{old.name}.damaged-{int(time.time())}");os.rename(old,aside)
                    self.log(f"Damaged copy kept as {aside.name}","Warning")
                if old.parent.is_dir():folder,stem,ext=old.parent,old.stem,old.suffix
            dest=self._place(stage,folder,stem,ext,digest,size)
            if hash_file(dest)!=digest: raise IOError("Published copy failed verification.")
            if row:
                self._mark(digest,dest,"verified");self.log(f"Archive copy repaired: {row['name']}")
                return "repaired"
            kind=media_type(dest)
            came,camera=(LIVE,"") if live else read_origin(dest,kind)
            if kind!="Sidecar" and not hold and size>(GOOGLE_VIDEO_LIMIT if kind=="Video" else GOOGLE_PHOTO_LIMIT):
                self.log(f"Kept on this PC only: {name} is larger than Google Photos accepts.","Warning")
            with self.db() as c:
                c.execute("""INSERT INTO media(sha,name,path,size,kind,media_date,date_source,added,source,integrity,checked,queue_state,cloud_state,origin,camera,choice)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (digest,name,str(dest),size,kind,date.isoformat(),date_source,stamp(),source,"verified",stamp(),"local_only" if kind=="Sidecar" else "held","unverified",came,camera,"user" if hold else ""))
                # An iPhone upload is decided in record_phone_item, once what the phone knows about it is stored.
                if source!="iPhone":self._decide(c,digest)
                c.execute("DELETE FROM deleted WHERE sha=?",(digest,))
                st=dest.stat()
                c.execute("INSERT OR REPLACE INTO index_checks VALUES(?,?,?,?,?)",(digest,str(dest),st.st_size,st.st_mtime_ns,st.st_ctime_ns))
            return "added"
    # --- What may go to the Pixel, and so to Google Photos ----------------------------------
    @staticmethod
    def _decide(c,sha=None):
        """Queue the owner's own camera captures and hold everything else. Never overrides a manual choice or a finished delivery."""
        state=f"CASE WHEN {MINE} AND size<=CASE kind WHEN 'Video' THEN {GOOGLE_VIDEO_LIMIT} ELSE {GOOGLE_PHOTO_LIMIT} END THEN 'queued' ELSE 'held' END"
        c.execute(f"""UPDATE media SET queue_state={state} WHERE choice='' AND origin!='' AND kind!='Sidecar'
            AND queue_state IN ('queued','held') AND queue_state!={state}"""+(" AND sha=?" if sha else ""),(sha,) if sha else ())
    def check_origins(self,progress=lambda *_:None,stop=lambda:False):
        """Check files that were archived before the camera rule existed. Files on a missing drive are left for later."""
        with self.db() as c:rows=[dict(x) for x in c.execute("""SELECT sha,path,kind,name,
            EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=media.sha) AND NOT EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=media.sha AND i.resource NOT IN ('pairedVideo','fullSizePairedVideo')) live
            FROM media WHERE origin='' AND kind!='Sidecar'""")]
        done=0
        for i in range(0,len(rows),100):
            found=[]
            for n,x in enumerate(rows[i:i+100],i+1):
                if stop():break
                progress(f"Checking which photos are yours: {n}/{len(rows)}")
                try:came,camera=(LIVE,"") if x["live"] else read_origin(x["path"],x["kind"])
                except OSError:continue
                found.append((came,camera,x["sha"]))
            with self.write_lock,self.db() as c:
                c.executemany("UPDATE media SET origin=?,camera=? WHERE sha=? AND origin=''",found)
                for x in found:self._decide(c,x[2])
            done+=len(found)
            if stop():break
        if done:self.log(f"Checked where {done} existing files came from. Only your own camera photos and videos go to the Pixel.")
        return done
    def cameras(self):
        """Every camera seen in the library. mine: 1 yes, 0 no, None not answered. on_phone: the iPhone app saw it being used."""
        with self.db() as c:
            return [dict(x) for x in c.execute(f"""SELECT m.camera model,COUNT(*) files,c.mine,
              MAX(EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=m.sha AND i.origin='{CAMERA}')) on_phone
              FROM media m LEFT JOIN cameras c ON c.model=m.camera WHERE m.origin='{CAMERA}' GROUP BY m.camera ORDER BY files DESC,m.camera""")]
    def set_camera(self,model,mine):
        with self.write_lock,self.db() as c:
            if not c.execute("SELECT 1 FROM media WHERE camera=? AND camera!='' LIMIT 1",(model,)).fetchone():raise ValueError("Unknown camera.")
            c.execute("INSERT OR REPLACE INTO cameras VALUES(?,?)",(model,int(mine)));self._decide(c)
            self.log(f"{model} is {'one of your cameras: its photos and videos go' if mine else 'not your camera: its photos and videos do not go'} to the Pixel.",c=c)
    def choices(self,group=None,limit=61,offset=0):
        """Files kept off the Pixel that the owner may send by hand, newest arrival first."""
        where=f"queue_state='held' AND integrity='verified' AND kind IN ('Photo','Video') AND origin NOT IN ('','{LIVE}')"
        groups={"camera":f"origin='{CAMERA}'","screenshot":f"origin='{SCREENSHOT}'","other":f"origin='{OTHER}'"}
        if group is not None and group not in groups:raise ValueError("Invalid filter.")
        with self.db() as c:
            counts=dict(c.execute(f"SELECT origin,COUNT(*) FROM media WHERE {where} GROUP BY origin").fetchall())
            rows=[dict(x) for x in c.execute(f"SELECT sha,name,size,kind,origin,camera,choice,queue_state,media_date FROM media WHERE {where}"+(f" AND {groups[group]}" if group else "")+" ORDER BY added DESC,media_date DESC,sha LIMIT ? OFFSET ?",(limit,offset))]
        return {"counts":counts,"files":rows}
    def _mark(self,digest,path,state):
        with self.db() as c:
            c.execute("UPDATE media SET integrity=?,path=?,checked=? WHERE sha=?",(state,str(path),stamp(),digest))
            c.execute("DELETE FROM index_checks WHERE sha=?",(digest,))
            if state=="verified":c.execute("DELETE FROM still_wanted WHERE sha=?",(digest,))
        self._bad.pop(digest,None)
    def recheck_errors(self,stop=lambda:False):
        """A drive hiccup must not leave a healthy file marked as broken."""
        with self.db() as c:rows=[dict(x) for x in c.execute("SELECT * FROM media WHERE integrity!='verified'")]
        fixed=0
        for x in rows:
            if stop():break
            p=Path(x["path"])
            try:
                sig=signature(p)
                if sig[0]!=x["size"] or self._bad.get(x["sha"])==sig:continue
                if hash_file(p)==x["sha"]:
                    self._mark(x["sha"],p,"verified");fixed+=1;self.log("Archive copy is healthy again: "+x["name"])
                else:self._bad[x["sha"]]=sig
            except OSError:continue
        return fixed
    # --- Uploads from the PhotoBridge iPhone app -------------------------------------------
    def part_path(self,library,sha):
        master=canonical(library)
        if not SHA_RE.fullmatch(sha):raise ValueError("Invalid identifier")
        if not master.is_dir():raise FileNotFoundError("Master library is not available on the PC.")
        folder=master/PARTS
        if folder.is_symlink() or folder.exists() and is_reparse(folder):raise ValueError("Unsafe upload folder.")
        folder.mkdir(exist_ok=True)
        return folder/(sha+".part")
    def clean_parts(self,library,days=14):
        folder=canonical(library)/PARTS
        if not folder.is_dir() or is_reparse(folder):return
        for p in folder.iterdir():
            if SHA_RE.fullmatch(p.stem) and p.is_file() and time.time()-p.stat().st_mtime>days*86400:p.unlink(missing_ok=True)
    def lookup(self,shas):
        """State the phone may rely on: only a present, verified copy counts as stored, in the library or in an old backup the owner pointed to.
        'deleted': the owner removed it here, so it is neither stored nor wanted again."""
        result={}
        with self.db() as c:
            for sha in shas:
                x=c.execute("SELECT path,size,integrity,queue_state,cloud_state FROM media WHERE sha=?",(sha,)).fetchone()
                try:present=bool(x) and x["integrity"]=="verified" and Path(x["path"]).stat().st_size==x["size"]
                except OSError:present=False
                result[sha]=("archived" if self._in_old_backup(c,sha) else "deleted" if not x and c.execute("SELECT 1 FROM deleted WHERE sha=?",(sha,)).fetchone() else "missing") if not present else "confirmed" if x["cloud_state"]=="user_confirmed" else "on_pixel" if x["queue_state"]=="delivered" else "archived"
        return result
    # --- Deleting, in the app or in the library folder ----------------------------------------
    @staticmethod
    def _parts(c,rows):
        """Hidden files that belong only to these photos: Live Photo motion and edit details."""
        found={x["sha"]:x for x in rows};taken=set(found);edits="('fullSizePhoto','fullSizeVideo','fullSizePairedVideo','adjustmentData','adjustmentBasePhoto','adjustmentBaseVideo','adjustmentBasePairedVideo')"
        hidden=f"(kind='Sidecar' OR origin='{LIVE}')"
        for x in rows:
            near=c.execute(f"""SELECT * FROM media WHERE {hidden} AND sha IN (SELECT b.sha FROM phone_items a JOIN phone_items b
                ON b.device_id=a.device_id AND b.asset_id=a.asset_id AND (a.resource IN {edits})=(b.resource IN {edits}) WHERE a.sha=?)""",(x["sha"],)).fetchall()
            stem=str(Path(x["path"]).with_suffix(""))
            # substr, not LIKE: file names may hold % and _.
            near+=[y for y in c.execute(f"SELECT * FROM media WHERE {hidden} AND substr(path,1,?)=? AND sha NOT IN (SELECT sha FROM phone_items)",(len(stem),stem)) if str(Path(y["path"]).with_suffix(""))==stem]
            for y in near:
                if y["sha"] in found:continue
                # Another photo that stays may use the same file.
                users={z[0] for z in c.execute(f"""SELECT m.sha FROM phone_items a JOIN phone_items b ON b.device_id=a.device_id AND b.asset_id=a.asset_id AND (a.resource IN {edits})=(b.resource IN {edits})
                    JOIN media m ON m.sha=b.sha WHERE a.sha=? AND NOT (m.kind='Sidecar' OR m.origin='{LIVE}')""",(y["sha"],))}
                base=str(Path(y["path"]).with_suffix(""))
                if not users:users={z["sha"] for z in c.execute(f"SELECT sha,path FROM media WHERE NOT {hidden} AND substr(path,1,?)=?",(len(base),base)) if str(Path(z["path"]).with_suffix(""))==base}
                if users<=taken:found[y["sha"]]=y
        return list(found.values())
    def _forget(self,c,rows):
        """Takes files that are gone out of the app, but remembers them so no phone sends them again."""
        for x in rows:
            c.execute("INSERT OR REPLACE INTO deleted VALUES(?,?,?,?,?)",(x["sha"],x["path"],x["size"],json.dumps(dict(x),ensure_ascii=False),stamp()))
            for table in ("sources","index_checks","still_wanted","media"):c.execute(f"DELETE FROM {table} WHERE sha=?",(x["sha"],))
    def delete(self,hashes,library,recycle):
        """Moves these photos from the library to the Recycle Bin. Returns the ones gone and the names of any that stayed."""
        master=canonical(library)
        if not master.is_dir():raise ValueError("The library drive isn't connected.")
        with self.write_lock:
            with self.db() as c:
                asked=[x for x in (c.execute("SELECT * FROM media WHERE sha=?",(s,)).fetchone() for s in dict.fromkeys(hashes)) if x]
                rows=self._parts(c,asked)
            files=[]
            for x in rows:
                p=Path(x["path"])
                try:
                    # A file changed by another program is not the photo shown here, so it is left alone.
                    if p.is_file() and not p.is_symlink() and not is_reparse(p) and p.stat().st_size==x["size"]:files.append(p)
                except OSError:pass
            if files:recycle(files)
            if not master.is_dir():raise ValueError("The library drive was disconnected.")
            gone=[x for x in rows if not os.path.lexists(x["path"]) and (self._beneath(x["path"],master) or Path(x["path"]).parent.is_dir())]
            shas={x["sha"] for x in gone};done=[x["sha"] for x in asked if x["sha"] in shas]
            with self.db() as c:
                self._forget(c,gone)
                if done:self.log(f"Deleted from this PC: {len(done)} items.",c=c)
        return {"deleted":done,"kept":[x["name"] for x in asked if x["sha"] not in shas]}
    def notice_removed(self,library):
        """Follows what the owner does in the library folder itself: deleted files leave the app, moved ones are found, restored ones return."""
        master=canonical(library)
        if not master.is_dir():return []
        self._bring_back()
        with self.db() as c:rows=c.execute("SELECT sha,path,size FROM media WHERE sha NOT IN (SELECT sha FROM still_wanted)").fetchall()
        folders={};gone=[]
        for x in rows:folders.setdefault(os.path.dirname(x["path"]),[]).append(x)
        for folder,held in folders.items():
            try:
                with os.scandir(folder) as d:names={os.path.normcase(e.name) for e in d}
            except (FileNotFoundError,NotADirectoryError):
                # An older library on a drive that is not connected says nothing about its files.
                if not self._beneath(folder,master):continue
                names=set()
            except OSError:continue
            gone+=[x for x in held if os.path.normcase(os.path.basename(x["path"])) not in names and not os.path.lexists(x["path"])]
        # Seen twice in a row: some programs save by replacing the file.
        before,self._gone=self._gone,{x["sha"] for x in gone}
        gone=[x for x in gone if x["sha"] in before]
        if gone and {x["sha"] for x in gone}!=set(self.gone):gone=self._find_moved(master,gone,{os.path.normcase(x["path"]) for x in rows})
        if not master.is_dir():return []
        if len(gone)>ASK_ABOVE or len(gone)>1 and len(gone)==len(rows):
            self.gone=[x["sha"] for x in gone];return []
        self.gone=[]
        return self._removed([x["sha"] for x in gone])
    def _removed(self,shas):
        with self.write_lock,self.db() as c:
            rows=[x for x in (c.execute("SELECT * FROM media WHERE sha=?",(s,)).fetchone() for s in shas) if x and not os.path.lexists(x["path"])]
            self._forget(c,rows)
            if rows:self.log(f"Removed from the library folder: {len(rows)} files.",c=c)
        return [x["sha"] for x in rows]
    def answer_gone(self,library,deleted):
        """The owner's answer when many files vanished at once. Not deleted: they stay listed, and the iPhone sends them again."""
        shas,self.gone=self.gone,[]
        if not canonical(library).is_dir():raise ValueError("The library drive isn't connected.")
        if deleted:return self._removed(shas)
        with self.write_lock,self.db() as c:
            for s in shas:
                c.execute("INSERT OR IGNORE INTO still_wanted VALUES(?)",(s,));c.execute("UPDATE media SET integrity='error',checked=? WHERE sha=?",(stamp(),s))
        return []
    def _find_moved(self,master,gone,known):
        """Files the owner moved or renamed inside the library keep their place in the app."""
        sizes={};left={x["sha"]:x for x in gone}
        for x in gone:sizes.setdefault(x["size"],set()).add(x["sha"])
        for p in candidate_files(master):
            if not left:break
            try:
                if os.path.normcase(str(p)) in known or p.stat().st_size not in sizes:continue
                digest=hash_file(p)
            except OSError:continue
            if digest in left:
                with self.write_lock:self._mark(digest,p,"verified")
                del left[digest]
        return list(left.values())
    def _bring_back(self):
        """A photo restored from the Recycle Bin shows up again as it was."""
        with self.db() as c:rows=c.execute("SELECT * FROM deleted").fetchall()
        for x in rows:
            p=Path(x["path"])
            try:
                sig=signature(p)
                if sig[0]!=x["size"] or self._not_back.get(x["sha"])==sig:continue
                if hash_file(p)!=x["sha"]:self._not_back[x["sha"]]=sig;continue
            except OSError:continue
            row=json.loads(x["row"]);row.update(integrity="verified",checked=stamp())
            with self.write_lock,self.db() as c:
                have=[y["name"] for y in c.execute("PRAGMA table_info(media)")];row={k:v for k,v in row.items() if k in have}
                if c.execute(f"INSERT OR IGNORE INTO media({','.join(row)}) VALUES({','.join('?'*len(row))})",tuple(row.values())).rowcount:
                    c.execute("DELETE FROM deleted WHERE sha=?",(x["sha"],));self._decide(c,x["sha"]);self.log("Back in your library: "+row["name"],c=c)
    def deleted_count(self):
        with self.db() as c:return c.execute("SELECT COUNT(*) FROM deleted WHERE json_extract(row,'$.kind')!='Sidecar' AND json_extract(row,'$.origin')!=?",(LIVE,)).fetchone()[0]
    def allow_again(self):
        """Forgets what was deleted, so phones may send those photos again. Restores nothing by itself."""
        with self.write_lock,self.db() as c:
            c.execute("DELETE FROM deleted");self.log("Deleted photos may be sent again.",c=c)
        self._ignored.clear()
    # --- Old backups: recognised where they are, never copied ---------------------------------
    @staticmethod
    def _in_old_backup(c,sha):
        """The exact file is still where it was read, and has not changed since."""
        for x in c.execute("SELECT path,size,mtime FROM old_files WHERE sha=?",(sha,)):
            try:
                if signature(Path(x["path"]))==(x["size"],x["mtime"]):return True
            except OSError:pass
        return False
    def add_old_backup(self,folder,library,progress=lambda *_:None,stop=lambda:False):
        """Remember the fingerprint of every photo in an old backup, so an iPhone never sends the same file again. Only reads."""
        root=canonical(folder)
        if not root.is_dir():raise ValueError("That folder is not available.")
        if overlap(root,canonical(library)):raise ValueError("Choose a folder outside your library.")
        key=str(root);files=list(candidate_files(root));errors=0;stopped=False
        with self.db() as c:
            c.execute("INSERT OR REPLACE INTO old_backups VALUES(?,?,0)",(key,stamp()))
            known={x["path"]:(x["size"],x["mtime"]) for x in c.execute("SELECT path,size,mtime FROM old_files WHERE folder=?",(key,))}
        for n,p in enumerate(files,1):
            if stop():stopped=True;break
            progress(f"Reading your old backup: {n}/{len(files)}")
            try:
                sig=signature(p)
                if not sig[0] or known.get(str(p))==sig:continue
                digest=hash_file(p)
                if signature(p)!=sig:errors+=1;continue
                with self.db() as c:c.execute("INSERT OR REPLACE INTO old_files VALUES(?,?,?,?,?)",(str(p),key,digest,*sig))
            except OSError as e:
                errors+=1;self.log_once("old:"+str(p),f"{p.name}: {e}")
        if not stopped:
            here={str(p) for p in files}
            with self.db() as c:
                c.executemany("DELETE FROM old_files WHERE path=? AND folder=?",[(x,key) for x in known if x not in here])
                c.execute("UPDATE old_backups SET checked=?,complete=1 WHERE folder=?",(stamp(),key))
        with self.db() as c:total=c.execute("SELECT COUNT(*) FROM old_files WHERE folder=?",(key,)).fetchone()[0]
        self.log(f"Old backup read: {total} files recognised, {errors} could not be read."+(" It was stopped early." if stopped else ""),"Warning" if errors else "Info")
        return total,errors
    def old_backups(self):
        """matched: files an iPhone has, that were recognised here and so are not in the library."""
        with self.db() as c:
            return [dict(x,available=Path(x["folder"]).is_dir()) for x in c.execute("""SELECT b.folder,b.checked,b.complete,COUNT(f.path) files,COALESCE(SUM(f.size),0) bytes,
                COUNT(DISTINCT CASE WHEN EXISTS(SELECT 1 FROM phone_items i WHERE i.sha=f.sha) AND NOT EXISTS(SELECT 1 FROM media m WHERE m.sha=f.sha) THEN f.sha END) matched
                FROM old_backups b LEFT JOIN old_files f ON f.folder=b.folder GROUP BY b.folder ORDER BY b.folder""").fetchall()]
    def forget_old_backup(self,folder):
        """Forgets the list only. The files in the folder are not touched."""
        with self.db() as c:
            c.execute("DELETE FROM old_files WHERE folder=?",(folder,));c.execute("DELETE FROM old_backups WHERE folder=?",(folder,))
            self.log("Old backup no longer used for matching. Its files were not touched.",c=c)
    def record_phone_item(self,device,meta):
        with self.db() as c:
            c.execute("""INSERT INTO phone_items(device_id,asset_id,resource,sha,name,received,origin) VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(device_id,asset_id,resource,sha) DO UPDATE SET origin=excluded.origin WHERE excluded.origin NOT IN ('',phone_items.origin)""",
                (device,meta["asset_id"],meta["resource"],meta["sha"],meta["name"],stamp(),meta.get("origin","")))
            # An edited copy can lose its camera details; it comes from the same camera as its original.
            c.execute(f"""UPDATE media SET origin='{CAMERA}',camera=(SELECT m.camera FROM phone_items i JOIN media m ON m.sha=i.sha WHERE i.device_id=? AND i.asset_id=? AND i.resource IN ('photo','video') AND m.origin='{CAMERA}' LIMIT 1)
                WHERE sha=? AND origin='{OTHER}' AND EXISTS(SELECT 1 FROM phone_items i JOIN media m ON m.sha=i.sha WHERE i.device_id=? AND i.asset_id=? AND i.resource IN ('photo','video') AND m.origin='{CAMERA}')""",
                (device,meta["asset_id"],meta["sha"],device,meta["asset_id"]))
            self._decide(c,meta["sha"])
    def finish_upload(self,library,device,meta):
        part=self.part_path(library,meta["sha"]);sha=meta["sha"]
        if part.stat().st_size!=meta["size"]:raise ValueError("Upload is incomplete")
        if hash_file(part)!=sha:
            part.unlink(missing_ok=True)
            self.log(f"Rejected {meta['name']} from the iPhone: received data does not match its hash. It will be sent again.","Error")
            return "mismatch"
        # The date readers go by extension, so read through a correctly named link.
        probe=part.with_name(sha+safe_name(meta["name"])[1].lower())
        try:
            os.rename(part,probe)
            date,source=file_date(probe)
            if source=="File modified time" and meta.get("captured"):date,source=meta["captured"],"iPhone"
            try:t=(meta.get("captured") or date).timestamp();os.utime(probe,(t,t))
            except (OSError,OverflowError,ValueError):pass
            partner=None
            if meta["resource"] in ("photo","pairedVideo"):
                other="pairedVideo" if meta["resource"]=="photo" else "photo"
                with self.db() as c:
                    row=c.execute("SELECT m.path FROM phone_items i JOIN media m ON m.sha=i.sha WHERE i.device_id=? AND i.asset_id=? AND i.resource=? ORDER BY i.received DESC",(device,meta["asset_id"],other)).fetchone()
                partner=row["path"] if row else None
            # The video half of a Live Photo stays on the PC: alone, Google Photos would show it as a stray clip.
            result=self._commit(probe,self._folder(canonical(library),date),meta["name"],sha,meta["size"],date,source,"iPhone",False,partner,meta["resource"] in ("pairedVideo","fullSizePairedVideo"))
        except BaseException:
            if probe.exists() and not part.exists():os.rename(probe,part)
            raise
        probe.unlink(missing_ok=True)
        self.record_phone_item(device,meta)
        if result=="added":self.log(f"Received from iPhone: {meta['name']}")
        return result
    def phone_stats(self,device):
        with self.db() as c:
            r=c.execute("SELECT COUNT(*) n,COUNT(DISTINCT sha) files,COUNT(DISTINCT asset_id) assets,MAX(received) last FROM phone_items WHERE device_id=?",(device,)).fetchone()
        return {"files":r["files"],"assets":r["assets"],"duplicates":r["n"]-r["files"],"last":r["last"]}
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
        count=dict.fromkeys(COUNTS,0)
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
                    held=self._pending_uploads.get(key)
                    if held and held[0]==sig:
                        # Unchanged for a minute: not a transfer in progress, the hash really is wrong.
                        if time.monotonic()-held[1]<MISMATCH_AFTER:count["waiting"]+=1
                        else:
                            count["mismatch"]+=1
                            if key not in self._errors:self.log_once(key,f"Not archived: {p.name} does not match the hash its sender gave (expected {expected[:12]}, received {hash_file(p)[:12]}). The file is still in {folder}.")
                        continue
                    if not sig[0]:count["waiting"]+=1;continue
                    if self._ignored.get(key)==sig:count["skipped"]+=1;continue
                    with self.db() as c:
                        prior=c.execute("SELECT s.sha,s.size,s.mtime,m.integrity FROM sources s JOIN media m ON s.sha=m.sha WHERE s.path=?",(str(p),)).fetchone()
                    if prior and prior["sha"]==expected and prior["integrity"]=="verified" and (prior["size"],prior["mtime"])==sig:
                        count["skipped"]+=1;continue
                    progress("Checking iPhone upload: "+p.name)
                    result=self.ingest(p,master,"Shortcuts",False,sig,stop,expected)
                    count[result]+=1
                    if result=="waiting":self._pending_uploads[key]=(sig,time.monotonic())
                    else:self._pending_uploads.pop(key,None)
                except InterruptedError:return count
                except Exception as e:
                    count["errors"]+=1;self.log_once(str(p),f"Shortcuts {p.name}: {e}")
        for key in list(self._pending_uploads):
            if key not in seen:self._pending_uploads.pop(key,None)
        if count["added"] or count["duplicate"] or count["repaired"]:self.log(f"Shortcuts: {count['added']} archived, {count['duplicate']} duplicates, {count['repaired']} repaired, {count['errors']} errors.")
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
        # Replacing the file every scan can break a phone that is reading it: publish changes, plus a heartbeat.
        last=(str(dst),hash(tuple(files)))
        if dst.exists() and self._index_last and self._index_last[0]==last and time.monotonic()-self._index_last[1]<600:return len(files)
        data["generated_at"]=stamp()
        temp=control/(".index-"+uuid.uuid4().hex+".part")
        try:
            with temp.open("x",encoding="utf-8") as f:
                json.dump(data,f,ensure_ascii=False,separators=(",",":"));f.flush();os.fsync(f.fileno())
            os.replace(temp,dst);self._index_last=(last,time.monotonic())
        finally:temp.unlink(missing_ok=True)
        return len(files)
    def stats(self):
        with self.db() as c:
            a=dict(c.execute(f"""SELECT count(*) count,coalesce(sum(size),0) bytes,
                coalesce(sum(CASE WHEN kind='Photo' THEN 1 ELSE 0 END),0) photos,
                coalesce(sum(CASE WHEN kind='Video' THEN 1 ELSE 0 END),0) videos,
                coalesce(sum(CASE WHEN integrity='verified' THEN size ELSE 0 END),0) verified_bytes,
                coalesce(sum(CASE WHEN {READY} THEN size ELSE 0 END),0) pending_bytes,
                coalesce(sum(CASE WHEN {READY} THEN 1 ELSE 0 END),0) pending,
                coalesce(sum(CASE WHEN queue_state='held' THEN 1 ELSE 0 END),0) held,
                coalesce(sum(CASE WHEN integrity!='verified' THEN 1 ELSE 0 END),0) errors,
                coalesce(sum(CASE WHEN cloud_state='user_confirmed' THEN size ELSE 0 END),0) confirmed
                FROM media""").fetchone())
            a["duplicates"]=c.execute("SELECT count(*) FROM sources WHERE duplicate=1").fetchone()[0]
            a["last_received"]=c.execute("SELECT max(added) FROM media WHERE source IN ('Resilio','Shortcuts','iPhone')").fetchone()[0]
            return a
    def list_media(self,query="",state=None,limit=500,offset=0):
        sql="SELECT * FROM media WHERE name LIKE ?"
        args=["%"+query+"%"]
        if state:
            sql+=" AND queue_state=?"; args.append(state)
        sql+=" ORDER BY media_date DESC,sha LIMIT ? OFFSET ?"; args.extend([limit,offset])
        with self.db() as c: return [dict(x) for x in c.execute(sql,args)]
    def photos(self,show="all",group=None,query="",limit=121,offset=0):
        """One page of the photo grid: today's arrivals first, then by capture date.
        Sidecars and the motion half of Live Photos belong to another file, so they appear only in a search."""
        views={"all":"1","video":"kind='Video'","pixel":READY,"held":"queue_state='held'","delivered":"queue_state='delivered'","problem":"integrity!='verified'"}
        groups={"camera":f"origin='{CAMERA}'","screenshot":f"origin='{SCREENSHOT}'","other":f"origin='{OTHER}'"}
        if show not in views or group is not None and group not in groups:raise ValueError("Invalid filter.")
        base="1" if query or show=="problem" else f"kind!='Sidecar' AND origin!='{LIVE}'"
        where=f"({views[show]}) AND {base} AND name LIKE ?";like="%"+query+"%"
        with self.db() as c:
            counts=dict(c.execute(f"SELECT origin,COUNT(*) FROM media WHERE {where} GROUP BY origin",(like,)).fetchall()) if show=="held" else {}
            rows=[dict(x) for x in c.execute(f"""SELECT sha,name,size,kind,media_date,added,source,integrity,queue_state,cloud_state,origin,camera,choice,
                ({READY}) ready, substr(added,1,10)=? fresh FROM media WHERE {where}"""+(f" AND {groups[group]}" if group else "")+" ORDER BY fresh DESC,media_date DESC,sha LIMIT ? OFFSET ?",(dt.date.today().isoformat(),like,limit,offset))]
        return {"counts":counts,"files":rows}
    def last_check(self):
        """Result of the last full verification, read from the event log."""
        with self.db() as c:x=c.execute("SELECT time,message FROM events WHERE message LIKE 'Verification: %' ORDER BY id DESC LIMIT 1").fetchone()
        m=re.match(r"Verification: (\d+) passed, (\d+) failed",x["message"]) if x else None
        return {"time":x["time"],"ok":int(m[1]),"bad":int(m[2]),"complete":"stopped" not in x["message"]} if m else None
    def backups(self):
        return sum(1 for _ in (self.db_path.parent/"backups").glob("library-*.sqlite3"))
    def set_queue(self,hashes,state):
        if state not in ("queued","held"): raise ValueError("Bad queue state")
        with self.db() as c:
            c.executemany("UPDATE media SET queue_state=?,choice='user' WHERE sha=? AND integrity='verified' AND queue_state IN ('queued','held','delivered')",[(state,x) for x in hashes])
            self.log(f"Queue set to {state} for {len(hashes)} selected items.",c=c)
    def set_cloud(self,hashes,confirmed):
        with self.db() as c:
            c.executemany("UPDATE media SET cloud_state=? WHERE sha=?",[
                ("user_confirmed" if confirmed else "unverified",x) for x in hashes])
            self.log(f"Cloud status changed manually for {len(hashes)} items.",c=c)
    def verify(self,progress=lambda *_:None,stop=lambda:False):
        with self.db() as c: rows=[dict(x) for x in c.execute("SELECT * FROM media")]
        ok=bad=0;stopped=False
        for i,x in enumerate(rows):
            if stop(): stopped=True;break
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
        self.log(f"Verification: {ok} passed, {bad} failed."+(" It was stopped early." if stopped else ""))
        return ok,bad
    def events(self,limit=300):
        with self.db() as c: return [dict(x) for x in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?",(limit,))]
    def queued_manifest(self):
        with self.db() as c:
            return [dict(x) for x in c.execute(f"SELECT sha,name,size,kind,media_date FROM media WHERE {READY} ORDER BY added,sha")]
