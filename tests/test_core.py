import datetime, os, sqlite3, tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Engine,HEIF,file_date,hash_file,safe_name

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.src=self.root/"incoming";self.src.mkdir()
        self.master=self.root/"master";self.master.mkdir()
        self.e=Engine(self.root/"data"/"archive.sqlite3")
        patcher=patch("core.read_origin",return_value=("camera","Test Phone"));patcher.start();self.addCleanup(patcher.stop)
        with self.e.db() as c:c.execute("INSERT INTO cameras VALUES('Test Phone',1)")
    def tearDown(self):self.tmp.cleanup()
    def write(self,name,data=b"image data"):
        p=self.src/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p
    def scan(self,**kwargs):return self.e.scan(self.src,self.master,settle=0,**kwargs)
    def test_original_integrity_and_duplicate(self):
        p=self.write("IMG_1001.HEIC")
        self.write("another/IMG_1001_copy.HEIC")
        self.write("other/IMG_1001.HEIC",b"other bytes")
        r=self.scan()
        self.assertEqual(r["added"],2);self.assertEqual(r["duplicate"],1)
        self.assertEqual(self.e.stats()["duplicates"],1)
        self.assertEqual(self.e.stats()["pending"],2)
        for rec in self.e.list_media():
            self.assertEqual(hash_file(rec["path"]),rec["sha"])
        self.assertEqual(self.scan()["skipped"],3)
        p.unlink()
        self.assertEqual(self.e.stats()["count"],2)
    def test_resilio_control_and_partial_ignore(self):
        self.write(".sync/Archive/old.jpg")
        self.write("IMG_x.jpg.!sync")
        self.write(".hidden.jpg")
        self.write("note.txt")
        self.write("empty.jpg",b"")
        self.write("good.jpg")
        r=self.scan();self.assertEqual(r["added"],1);self.assertEqual(r["waiting"],1)
    def test_stability(self):
        p=self.write("video.mov",b"abc")
        self.assertEqual(self.e.scan(self.src,self.master,settle=0.03)["waiting"],1)
        p.write_bytes(b"abcd")
        self.assertEqual(self.e.scan(self.src,self.master,settle=0.03)["waiting"],1)
        time.sleep(.04)
        self.assertEqual(self.e.scan(self.src,self.master,settle=0.03)["added"],1)
    def test_import_hold_sidecar_and_cloud(self):
        self.write("old.jpg")
        self.write("old.aae",b"edit")
        self.scan(origin="Import",hold=True)
        self.assertEqual(self.e.stats()["held"],1)
        self.assertEqual(self.e.stats()["pending"],0)
        x=self.e.list_media(state="held")[0]
        self.assertEqual(x["cloud_state"],"unverified")
        self.e.set_queue([x["sha"]],"queued")
        self.assertEqual(len(self.e.queued_manifest()),1)
        self.e.set_cloud([x["sha"]],True)
        self.assertGreater(self.e.stats()["confirmed"],0)
    def test_integrity_and_persistence(self):
        self.write("photo.jpg");self.scan()
        x=self.e.list_media()[0];Path(x["path"]).write_bytes(b"changed")
        self.assertEqual(self.e.verify(),(0,1))
        self.assertEqual(self.e.stats()["errors"],1)
        self.assertEqual(len(self.e.queued_manifest()),0)
        e2=Engine(self.e.db_path)
        self.assertEqual(e2.stats()["count"],1)
    def test_overlap(self):
        with self.assertRaises(ValueError):self.e.scan(self.src,self.src/"nested")
        self.assertFalse((self.src/"nested").exists())
    def test_interrupted(self):
        p=self.write("big.mov",b"a"*9*1024*1024)
        calls=[0]
        def stop():
            calls[0]+=1
            return calls[0]>=4
        self.scan(stop=stop)
        self.assertEqual(self.e.stats()["count"],0)
        self.assertTrue(p.exists())
        self.assertFalse(any(self.master.rglob("*.part")))
        self.assertEqual(self.scan()["added"],1)
    def test_damaged_copy_is_repaired_and_kept_aside(self):
        self.write("old.jpg");self.scan()
        dest=Path(self.e.list_media()[0]["path"]);dest.write_bytes(b"corrupt")
        self.write("copy.jpg")
        self.assertEqual(self.scan()["repaired"],1)
        self.assertEqual(dest.read_bytes(),b"image data")
        self.assertEqual([p.read_bytes() for p in dest.parent.glob("*.damaged-*")],[b"corrupt"])
        self.assertEqual(self.e.stats()["errors"],0);self.assertEqual(self.e.stats()["count"],1)
    def test_original_names_and_collisions(self):
        self.write("a/IMG_1234.HEIC",b"one");self.write("b/IMG_1234.HEIC",b"two");self.write("c/renamed.HEIC",b"one")
        r=self.scan();self.assertEqual((r["added"],r["duplicate"]),(2,1))
        self.assertEqual(sorted(Path(x["path"]).name for x in self.e.list_media()),["IMG_1234 (2).HEIC","IMG_1234.HEIC"])
    def test_safe_names(self):
        self.assertEqual(safe_name("IMG_1.HEIC"),("IMG_1",".HEIC"));self.assertEqual(safe_name("../a:b.jpg"),("_a_b",".jpg"))
        self.assertEqual(safe_name("CON.jpg"),("_CON",".jpg"));self.assertEqual(safe_name("फोटो.mov"),("फोटो",".mov"))
    def test_missing_copy_recovers_by_itself(self):
        self.write("x.jpg");self.scan();p=Path(self.e.list_media()[0]["path"]);p.rename(p.with_suffix(".away"))
        self.e.verify();self.assertEqual(self.e.stats()["errors"],1);self.assertEqual(self.e.recheck_errors(),0)
        p.with_suffix(".away").rename(p);self.assertEqual(self.e.recheck_errors(),1);self.assertEqual(self.e.stats()["pending"],1)
    def test_upgrade_from_previous_schema_keeps_everything(self):
        self.write("old.jpg");self.scan();old=self.e.list_media()
        c=sqlite3.connect(self.e.db_path);c.executescript("PRAGMA user_version=0;DROP TABLE phone_items;");c.close()
        e=Engine(self.e.db_path);self.assertEqual(e.list_media(),old)
        self.assertEqual(len(list((self.e.db_path.parent/"backups").glob("library-before-schema-3.sqlite3"))),1)
    def test_backups_rotate(self):
        folder=self.e.db_path.parent/"backups";folder.mkdir()
        for d in range(1,20):(folder/f"library-2026-01-{d:02d}.sqlite3").write_bytes(b"x")
        p=self.e.backup();self.assertEqual(len(list(folder.glob("library-2*.sqlite3"))),14)
        c=sqlite3.connect(p);self.assertEqual(c.execute("SELECT COUNT(*) FROM media").fetchone()[0],0);c.close()
    def test_heic_and_video_dates(self):
        if HEIF:
            import pillow_heif;from PIL import Image
            ex=Image.Exif();ex[306]="2019:05:04 10:00:00"
            pillow_heif.from_pillow(Image.new("RGB",(300,300))).save(self.root/"a.heic",exif=ex.tobytes())
            self.assertEqual(file_date(self.root/"a.heic")[0].isoformat(),"2019-05-04T10:00:00")
        moov=b"mvhd"+bytes(100)+b"2021-06-07T08:09:10+0530"
        (self.root/"v.MOV").write_bytes((20).to_bytes(4,"big")+b"ftypqt  "+bytes(8)+(5000).to_bytes(4,"big")+b"mdat"+bytes(4992)+(8+len(moov)).to_bytes(4,"big")+b"moov"+moov)
        self.assertEqual(file_date(self.root/"v.MOV"),(datetime.datetime(2021,6,7,8,9,10),"Video metadata"))
        (self.root/"bad.mov").write_bytes(b"junk"*9);self.assertEqual(file_date(self.root/"bad.mov")[1],"File modified time")

if __name__=="__main__":unittest.main()
