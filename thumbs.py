"""Small previews, made once and cached in the app's data folder. Never writes to the library."""
from __future__ import annotations
import os, threading
from pathlib import Path
from origin import HEIF  # registers the HEIC reader

SIDE=480
class Thumbs:
    def __init__(self,engine,folder):
        self.engine=engine;self.folder=Path(folder);self.failed=set();self._busy=threading.Semaphore(2)
    def cached(self,sha):return self.folder/(sha+".jpg")
    def get(self,sha):
        """JPEG bytes, or None when no picture can be made (videos and some RAW files)."""
        p=self.cached(sha)
        try:return p.read_bytes()
        except OSError:pass
        with self.engine.db() as c:x=c.execute("SELECT path,size,kind FROM media WHERE sha=?",(sha,)).fetchone()
        if not x or x["kind"]!="Photo":return None
        try:key=(sha,Path(x["path"]).stat().st_mtime_ns)
        except OSError:return None
        if key in self.failed:return None
        with self._busy:
            if p.is_file():return p.read_bytes()
            temp=self.folder/f"{sha}.{threading.get_ident()}.part"
            try:
                from PIL import Image,ImageOps
                self.folder.mkdir(parents=True,exist_ok=True)
                with Image.open(x["path"]) as im:
                    im.draft("RGB",(SIDE*2,SIDE*2));im=ImageOps.exif_transpose(im);im.thumbnail((SIDE,SIDE))
                    im.convert("RGB").save(temp,format="JPEG",quality=76)
                os.replace(temp,p);return p.read_bytes()
            except Exception:
                self.failed.add(key);temp.unlink(missing_ok=True);return None
    def missing(self,limit=2000):
        """Newest photos without a preview, so the first screens open quickly. Older ones are made when shown."""
        with self.engine.db() as c:rows=[x[0] for x in c.execute("SELECT sha FROM media WHERE kind='Photo' AND integrity='verified' ORDER BY media_date DESC LIMIT ?",(limit,))]
        return [x for x in rows if not self.cached(x).is_file()]
