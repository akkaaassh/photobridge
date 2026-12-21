import os, tempfile, unittest, time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Engine,hash_file

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.src=self.root/"incoming";self.src.mkdir()
        self.master=self.root/"master";self.master.mkdir()
        self.e=Engine(self.root/"data"/"archive.sqlite3")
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
    def test_collision_no_overwrite(self):
        p=self.write("old.jpg")
        self.scan()
        dest=Path(self.e.list_media()[0]["path"])
        dest.write_bytes(b"corrupt")
        self.write("copy.jpg")
        self.assertEqual(self.scan()["errors"],1)
        self.assertEqual(dest.read_bytes(),b"corrupt")

if __name__=="__main__":unittest.main()
