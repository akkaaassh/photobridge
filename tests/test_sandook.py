"""The photo grid, previews and phone status added with the Sandook design."""
import hashlib,io,os,sqlite3,time,unittest,unittest.mock
from pathlib import Path
from PIL import Image
import test_camera
from test_camera import photo,movie,MINE,FRIEND
from thumbs import Thumbs
from core import SCHEMA,Engine

class SandookTests(unittest.TestCase):
    _b=test_camera.CameraTests;setUp=_b.setUp;tearDown=_b.tearDown;scan=_b.scan;sha=_b.sha;upload=_b.upload
    def names(self,*a,**k):return [x["name"] for x in self.e.photos(*a,**k)["files"]]
    def fill(self):
        photo(self.src/"mine.jpg",MINE);photo(self.src/"friend.jpg",FRIEND,color="red");photo(self.src/"shot.png",comment="Screenshot",color="blue")
        movie(self.src/"clip.mov",MINE);(self.src/"mine.aae").write_text("<edit/>");self.scan();self.e.set_camera(MINE,True)
    def test_grid_filters(self):
        self.fill();e=self.e
        self.assertEqual(set(self.names()),{"mine.jpg","friend.jpg","shot.png","clip.mov"})
        self.assertEqual(self.names("video"),["clip.mov"]);self.assertEqual(set(self.names("pixel")),{"mine.jpg","clip.mov"})
        self.assertEqual(set(self.names("held")),{"friend.jpg","shot.png"});self.assertEqual(self.names("held","screenshot"),["shot.png"])
        self.assertEqual(sum(e.photos("held")["counts"].values()),2);self.assertEqual(self.names("delivered"),[])
        self.assertEqual(self.names(query="aae"),["mine.aae"])
        with self.assertRaises(ValueError):e.photos("nonsense")
        with self.assertRaises(ValueError):e.photos("held","x' OR 1")
        Path(next(x["path"] for x in e.list_media() if x["name"]=="mine.jpg")).unlink();e.verify()
        self.assertEqual(self.names("problem"),["mine.jpg"])
    def test_live_photo_shows_once(self):
        self.upload(photo(self.root/"IMG_1.HEIC",MINE),asset="L",origin="camera");self.upload(movie(self.root/"IMG_1.MOV",MINE),"pairedVideo","L","camera")
        self.e.set_camera(MINE,True);self.assertEqual(self.names(),["IMG_1.HEIC"]);self.assertEqual(self.names("video"),[]);self.assertEqual(len(self.names(query="IMG_1")),2)
        x=self.g.manifest()["files"];self.assertEqual([(f["name"],f["live"],f["edited"]) for f in x],[("IMG_1.HEIC",True,False)])
    def test_new_today_comes_first_and_pages_do_not_overlap(self):
        for i in range(5):photo(self.src/f"{i}.jpg",MINE,color=(i*50,0,0))
        self.scan()
        with self.e.db() as c:c.execute("UPDATE media SET added='2020-01-01T10:00:00+05:30',media_date='2030-01-01T00:00:00' WHERE name!='3.jpg'")
        rows=self.e.photos()["files"];self.assertEqual((rows[0]["name"],rows[0]["fresh"],rows[1]["fresh"]),("3.jpg",1,0))
        pages=self.names(limit=2)+self.names(limit=2,offset=2)+self.names(limit=2,offset=4);self.assertEqual(sorted(pages),[f"{i}.jpg" for i in range(5)])
    def test_previews_never_touch_the_library(self):
        self.fill();photo(self.src/"a.heic",MINE,color="pink");self.scan();t=self.g.thumbs
        before={p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.lib.rglob("*") if p.is_file()}
        for name in ("mine.jpg","a.heic","shot.png"):
            im=Image.open(io.BytesIO(t.get(self.sha(name))));self.assertEqual(im.format,"JPEG");self.assertTrue(t.cached(self.sha(name)).is_file())
        self.assertIsNone(t.get(self.sha("clip.mov")));self.assertIsNone(t.get("0"*64))
        self.assertEqual(before,{p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.lib.rglob("*") if p.is_file()})
        self.assertEqual(t.missing(),[self.sha("friend.jpg")]);self.assertFalse(list(t.folder.glob("*.part")))
    def test_broken_photo_has_no_preview(self):
        (self.src/"bad.jpg").write_bytes(b"not a picture"*50);self.scan();sha=self.sha("bad.jpg")
        self.assertIsNone(self.g.thumbs.get(sha));self.assertIsNone(self.g.thumbs.get(sha));self.assertFalse(self.g.thumbs.cached(sha).exists())
    def test_iphone_sees_the_pixel(self):
        with self.e.db() as c:
            c.execute("INSERT INTO gateway_device(id,name,token_hash,last_seen,role) VALUES('phone','iPhone','x',?,'iphone')",(time.time(),))
            who=c.execute("SELECT * FROM gateway_device").fetchone()
        self.assertIsNone(self.g.summary(who)["pixel"])
        with self.e.db() as c:c.execute("INSERT INTO gateway_device(id,name,token_hash,last_seen) VALUES('px','Pixel','y',?)",(time.time(),))
        self.g.report("px",{"free_bytes":21*10**9,"battery":81,"charging":True});x=self.g.summary(who)
        self.assertEqual((x["pixel"]["battery"],x["pixel"]["charging"],x["pixel"]["online"],x["stored"]),(81,1,True,0))
        self.g.report("px",{"free_bytes":5,"battery":80});self.assertEqual(self.g.summary(who)["pixel"]["charging"],-1)
        with self.e.db() as c:self.assertNotIn("pixel",self.g.summary(c.execute("SELECT * FROM gateway_device WHERE id='px'").fetchone()))
    def test_last_check(self):
        self.assertIsNone(self.e.last_check());self.fill();self.e.verify();self.assertEqual({k:self.e.last_check()[k] for k in ("ok","bad","complete")},{"ok":5,"bad":0,"complete":True})
        self.e.verify(stop=lambda:True);self.assertFalse(self.e.last_check()["complete"])
    def test_database_from_0_6_keeps_everything(self):
        """The exact 0.6 tables, with files, a duplicate and pairings already in them."""
        p=self.root/"old.sqlite3";c=sqlite3.connect(p)
        c.executescript("""CREATE TABLE media(sha TEXT PRIMARY KEY,name TEXT NOT NULL,path TEXT NOT NULL UNIQUE,size INTEGER NOT NULL,kind TEXT NOT NULL,media_date TEXT NOT NULL,date_source TEXT NOT NULL,added TEXT NOT NULL,source TEXT NOT NULL,integrity TEXT NOT NULL DEFAULT 'verified',checked TEXT NOT NULL,queue_state TEXT NOT NULL,cloud_state TEXT NOT NULL DEFAULT 'unverified');
          CREATE TABLE sources(path TEXT PRIMARY KEY,size INTEGER NOT NULL,mtime INTEGER NOT NULL,sha TEXT NOT NULL REFERENCES media(sha),duplicate INTEGER NOT NULL);
          CREATE TABLE events(id INTEGER PRIMARY KEY,time TEXT NOT NULL,level TEXT NOT NULL,message TEXT NOT NULL);
          CREATE TABLE phone_items(device_id TEXT NOT NULL,asset_id TEXT NOT NULL,resource TEXT NOT NULL,sha TEXT NOT NULL,name TEXT NOT NULL,received TEXT NOT NULL,PRIMARY KEY(device_id,asset_id,resource,sha));
          CREATE TABLE gateway_device(id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT NOT NULL,last_seen REAL NOT NULL,free_bytes INTEGER DEFAULT 0,battery INTEGER DEFAULT -1,role TEXT NOT NULL DEFAULT 'pixel',waiting INTEGER DEFAULT -1);
          CREATE TABLE gateway_receipt(sha TEXT PRIMARY KEY,device_id TEXT NOT NULL,received TEXT NOT NULL,bytes INTEGER NOT NULL);
          PRAGMA user_version=2;""")
        f=photo(self.lib/"old.jpg",MINE);sha=hashlib.sha256(f.read_bytes()).hexdigest()
        for s,n,q,cloud in ((sha,"old.jpg","queued","unverified"),("b"*64,"sent.jpg","delivered","user_confirmed"),("c"*64,"kept.jpg","held","unverified")):
            c.execute("INSERT INTO media VALUES(?,?,?,?,'Photo','2024-01-01T10:00:00','EXIF','2024-01-02T10:00:00+05:30','iPhone','verified','x',?,?)",(s,n,str(self.lib/n),f.stat().st_size,q,cloud))
        c.execute("INSERT INTO sources VALUES('D:/in/old.jpg',1,1,?,1)",(sha,));c.execute("INSERT INTO gateway_receipt VALUES(?,'px','x',5)",("b"*64,))
        c.executemany("INSERT INTO gateway_device(id,name,token_hash,last_seen,role) VALUES(?,?,?,1,?)",[("px","Pixel","hash-1","pixel"),("ip","iPhone","hash-2","iphone")])
        old={t:c.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("media","sources","gateway_device","gateway_receipt")};c.commit();c.close()
        from gateway import Gateway
        e=Engine(p);g=Gateway(e,self.root/"id2",lambda:str(self.lib))
        with e.db() as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],SCHEMA)
            for t,rows in old.items():self.assertEqual([tuple(x)[:len(rows[0])] for x in c.execute(f"SELECT * FROM {t} ORDER BY 1")],rows,t)
        self.assertTrue(list((self.root/"backups").glob("*before-schema*")));self.assertEqual((g.status()["device"]["name"],len(g.status()["phones"]),g.status()["delivered"]),("Pixel",1,1))
        self.assertEqual(g.manifest()["files"],[]);e.check_origins();e.set_camera(MINE,True);self.assertEqual([x["name"] for x in g.manifest()["files"]],["old.jpg"])
class OneCopyTests(unittest.TestCase):
    def test_window_is_shown(self):
        import single
        shown=[]
        class Window:
            def show(self):shown.append(1)
        with unittest.mock.patch("single.os.name","posix"):single.to_front(Window())
        self.assertEqual(shown,[1])
    @unittest.skipUnless(os.name=="nt","Windows only")
    def test_second_start_wakes_the_first(self):
        from single import Single
        name="SandookTest"+str(os.getpid());a=Single(name=name);self.addCleanup(a.close);self.assertTrue(a.first);self.assertFalse(a.wait(0))
        b=Single(name=name);self.assertEqual((b.first,b.answered),(False,True));self.assertTrue(a.wait(2));self.assertFalse(a.wait(0))
        # Started with Windows a second time: nothing should pop up.
        c=Single(show=False,name=name);self.assertEqual((c.first,c.answered),(False,True));self.assertFalse(a.wait(0))
if __name__=="__main__":unittest.main()
