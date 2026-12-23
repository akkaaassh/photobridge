import hashlib,json,tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
from core import Engine,UPLOADS,CONTROL
class ShortcutsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.src=self.root/"incoming";self.src.mkdir();self.master=self.root/"archive"
        self.e=Engine(self.root/"database.sqlite");self.uploads,self.control=self.e.shortcut_dirs(self.src)
        patcher=patch("core.read_origin",return_value=("camera","Test Phone"));patcher.start();self.addCleanup(patcher.stop)
        with self.e.db() as c:c.execute("INSERT INTO cameras VALUES('Test Phone',1)")
    def tearDown(self):self.tmp.cleanup()
    def index(self):
        self.e.export_index(self.src)
        return json.loads((self.control/"backup-index.json").read_text())
    def put(self,data,actual=None,tag="",name="IMG_0001.HEIC"):
        sha=hashlib.sha256(data).hexdigest();d=self.uploads/(sha+tag);d.mkdir(exist_ok=True);p=d/name;p.write_bytes(data if actual is None else actual)
        return sha,p
    def test_partial_never_queued_and_recovers(self):
        data=b"original media"*100;sha,p=self.put(data,data[:100])
        self.assertEqual(self.e.scan(self.src,self.master,settle=0)["added"],0)
        self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["waiting"],1)
        self.assertNotIn(sha,self.index()["hashes"]);self.assertEqual(self.e.stats()["pending"],0)
        p.write_bytes(data);self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["added"],1)
        ix=self.index();self.assertIn(sha,ix["hashes"]);self.assertEqual(ix["files"][sha]["name"],p.name)
        self.assertNotIn(str(self.master),json.dumps(ix));self.assertEqual(self.e.stats()["pending"],1)
    def test_exact_duplicates_and_same_name_different_content(self):
        sha,p=self.put(b"one");self.e.scan_shortcuts(self.src,self.master)
        self.put(b"one",tag="-retry");self.put(b"two")
        r=self.e.scan_shortcuts(self.src,self.master);self.assertEqual(r["duplicate"],1);self.assertEqual(r["added"],1)
        self.assertEqual(len(self.index()["hashes"]),2)
        self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["skipped"],3)
    def test_index_excludes_changed_master(self):
        sha,_=self.put(b"abc");self.e.scan_shortcuts(self.src,self.master);self.assertIn(sha,self.index()["hashes"])
        row=self.e.list_media()[0];p=Path(row["path"]);p.write_bytes(b"xyz")
        self.assertNotIn(sha,self.index()["hashes"]);self.assertEqual(self.e.stats()["errors"],1)
    def test_legacy_archive_and_invalid_directory(self):
        (self.src/"existing.jpg").write_bytes(b"prior media")
        bad=self.uploads/"not-a-hash";bad.mkdir();(bad/"file.jpg").write_bytes(b"bad")
        self.assertEqual(self.e.scan(self.src,self.master,settle=0)["added"],1)
        self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["added"],0)
        self.assertEqual(len(self.index()["hashes"]),1)
    def test_cancel_does_not_replace_index(self):
        self.index();p=self.control/"backup-index.json";prior=p.read_bytes()
        sha,_=self.put(b"a");self.e.scan_shortcuts(self.src,self.master)
        with self.assertRaises(InterruptedError):self.e.export_index(self.src,stop=lambda:True)
        self.assertEqual(p.read_bytes(),prior)
    def test_wrong_hash_is_reported_once(self):
        self.put(b"expected",b"other bytes")
        self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["waiting"],1)
        with patch("core.MISMATCH_AFTER",0):
            for _ in range(3):self.assertEqual(self.e.scan_shortcuts(self.src,self.master)["mismatch"],1)
        self.assertEqual(len([x for x in self.e.events() if "does not match" in x["message"]]),1)
    def test_index_not_rewritten_without_changes(self):
        self.put(b"a");self.e.scan_shortcuts(self.src,self.master);p=self.control/"backup-index.json"
        self.e.export_index(self.src);p.write_text("marker");self.e.export_index(self.src);self.assertEqual(p.read_text(),"marker")
        self.put(b"b");self.e.scan_shortcuts(self.src,self.master);self.assertEqual(len(self.index()["hashes"]),2)
