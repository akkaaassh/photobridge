import os,shutil,time,unittest
from pathlib import Path
from unittest.mock import patch
import core
from test_iphone import IPhoneTests as Base
class DeleteTests(Base):
    """Deleting in the app and in the library folder, over the same real server the iPhone uses."""
    def bin(self,files):
        self.binned=getattr(self,"binned",[]);d=self.root/"bin";d.mkdir(exist_ok=True)
        for p in files:q=d/f"{len(self.binned)}-{p.name}";shutil.move(p,q);self.binned.append((p,q))
    def delete(self,*data):return self.e.delete([self.item(x)["sha"] for x in data],self.lib,self.bin)
    def look(self):self.e.notice_removed(self.lib);return self.e.notice_removed(self.lib)
    def names(self):return sorted(x["name"] for x in self.e.photos()["files"])
    def state(self,data):x=self.item(data);return self.call("POST","/v1/check",{"items":[x]})[1]["states"][x["sha"]]
    def file_of(self,data):
        with self.e.db() as c:return Path(c.execute("SELECT path FROM media WHERE sha=?",(self.item(data)["sha"],)).fetchone()[0])
    def test_delete_leaves_library_app_and_queue_and_is_not_sent_again(self):
        self.send(b"one",asset="1",name="A.HEIC");self.send(b"two",asset="2",name="B.HEIC");p=self.file_of(b"one")
        self.assertEqual(self.delete(b"one"),{"deleted":[self.item(b"one")["sha"]],"kept":[]})
        self.assertFalse(p.exists());self.assertEqual(self.binned[0][1].read_bytes(),b"one");self.assertEqual(self.names(),["B.HEIC"]);self.assertEqual(len(self.e.queued_manifest()),1)
        self.assertEqual(self.state(b"one"),"deleted");status,answer=self.begin(self.item(b"one"));self.assertEqual(status,400);self.assertIn("deleted it from your PC",answer["error"])
        self.assertEqual(self.state(b"two"),"archived");self.assertEqual(self.e.deleted_count(),1)
        self.e.allow_again();self.assertEqual(self.state(b"one"),"missing");self.assertEqual(self.send(b"one",asset="1",name="A.HEIC")["result"],"added");self.assertEqual(self.names(),["A.HEIC","B.HEIC"])
    def test_live_photo_and_edit_parts_go_together(self):
        self.send(b"still",asset="L",name="L.HEIC");self.send(b"motion",asset="L",resource="pairedVideo",name="L.MOV")
        self.send(b"edited",asset="L",resource="fullSizePhoto",name="E.JPG");self.send(b"steps",asset="L",resource="adjustmentData",name="E.AAE")
        self.send(b"other",asset="M",name="L.HEIC");self.send(b"othermotion",asset="M",resource="pairedVideo",name="L.MOV")
        self.delete(b"still");self.assertEqual({q.read_bytes() for _,q in self.binned},{b"still",b"motion"})
        self.delete(b"edited");self.assertEqual({q.read_bytes() for _,q in self.binned},{b"still",b"motion",b"edited",b"steps"})
        self.assertTrue(self.file_of(b"other").exists() and self.file_of(b"othermotion").exists());self.assertEqual(self.e.deleted_count(),2)
    def test_shared_motion_stays_while_another_photo_uses_it(self):
        self.send(b"s1",asset="1",name="A.HEIC");self.send(b"mm",asset="1",resource="pairedVideo",name="A.MOV")
        self.send(b"s2",asset="2",name="B.HEIC");self.send(b"mm",asset="2",resource="pairedVideo",name="B.MOV")
        self.delete(b"s1");self.assertTrue(self.file_of(b"mm").exists());self.delete(b"s2");self.assertEqual(self.e.stats()["count"],0)
    def test_refused_changed_or_open_file_stays(self):
        self.send(b"one",asset="1");p=self.file_of(b"one")
        self.assertEqual(self.e.delete([self.item(b"one")["sha"]],self.lib,lambda _:None)["kept"],["IMG_1.HEIC"]);self.assertEqual(self.state(b"one"),"archived")
        p.write_bytes(b"edited elsewhere");self.assertEqual(self.delete(b"one")["deleted"],[]);self.assertEqual(p.read_bytes(),b"edited elsewhere")
    def test_deleted_by_hand_leaves_the_app(self):
        for i in range(3):self.send(b"p%d"%i,asset=str(i),name=f"P{i}.HEIC")
        self.file_of(b"p1").unlink();self.assertEqual(self.e.notice_removed(self.lib),[]);self.assertEqual(len(self.names()),3)
        self.assertEqual(self.e.notice_removed(self.lib),[self.item(b"p1")["sha"]]);self.assertEqual(self.names(),["P0.HEIC","P2.HEIC"]);self.assertEqual(self.state(b"p1"),"deleted")
    def test_also_after_a_full_check_marked_it(self):
        self.send(b"a",asset="1",name="A.HEIC");self.send(b"b",asset="2",name="B.HEIC");self.file_of(b"a").unlink();self.e.verify();self.look();self.assertEqual(self.names(),["B.HEIC"]);self.assertEqual(self.e.stats()["errors"],0)
    def test_moved_or_renamed_is_not_deleted(self):
        self.send(b"one",asset="1",name="A.HEIC");self.send(b"two",asset="2",name="B.HEIC");d=self.lib/"Goa trip";d.mkdir();self.file_of(b"one").rename(d/"Beach.HEIC")
        self.assertEqual(self.look(),[]);self.assertEqual(self.file_of(b"one").resolve(),(d/"Beach.HEIC").resolve());self.assertEqual(self.state(b"one"),"archived");self.assertEqual(self.e.deleted_count(),0)
    def test_disconnected_drive_deletes_nothing(self):
        self.send(b"one",asset="1");away=self.root/"away";self.lib.rename(away);self.assertEqual(self.look(),[]);self.assertRaises(ValueError,self.delete,b"one");self.assertEqual(self.names(),["IMG_1.HEIC"])
        away.rename(self.lib);self.look();self.assertEqual(self.state(b"one"),"archived")
        # The library was moved elsewhere in Settings, and the old drive is not there.
        new=self.root/"new";new.mkdir();self.lib.rename(away);self.e.notice_removed(new);self.assertEqual(self.e.notice_removed(new),[]);self.assertEqual(self.e.gone,[]);self.assertEqual(self.names(),["IMG_1.HEIC"])
    def test_many_at_once_asks_first(self):
        with patch.object(core,"ASK_ABOVE",2):
            for i in range(5):self.send(b"p%d"%i,asset=str(i),name=f"P{i}.HEIC")
            for i in range(3):self.file_of(b"p%d"%i).unlink()
            self.assertEqual(self.look(),[]);self.assertEqual((len(self.e.gone),len(self.names())),(3,5));self.assertEqual(self.state(b"p0"),"missing")
            self.e.answer_gone(self.lib,False);self.look();self.assertEqual((self.e.gone,len(self.names()),self.state(b"p0")),([],5,"missing"));self.assertEqual(self.send(b"p0",asset="0",name="P0.HEIC")["result"],"repaired")
            for i in (0,3,4):self.file_of(b"p%d"%i).unlink()
            self.look();self.assertEqual(len(self.e.gone),3);self.e.answer_gone(self.lib,True);self.assertEqual(self.names(),["P1.HEIC","P2.HEIC"]);self.assertEqual(self.state(b"p3"),"deleted")
    def test_whole_small_library_asks_first(self):
        self.send(b"a",asset="1",name="A.HEIC");self.send(b"b",asset="2",name="B.HEIC");shutil.rmtree(self.lib);self.lib.mkdir();self.look();self.assertEqual((len(self.e.gone),len(self.names())),(2,2))
    def test_restored_from_the_bin_returns_as_it_was(self):
        self.send(b"one",asset="1");sha=self.item(b"one")["sha"];self.e.set_queue([sha],"held");self.delete(b"one");old,new=self.binned[0];old.write_bytes(b"xyz");self.look();self.assertEqual(self.names(),[])
        os.replace(new,old);os.utime(old,(time.time(),time.time()+5));self.look();self.assertEqual(self.names(),["IMG_1.HEIC"]);self.assertEqual(self.state(b"one"),"archived");self.assertEqual(self.e.queued_manifest(),[]);self.assertEqual(self.e.deleted_count(),0)
    def test_incoming_folder_does_not_bring_it_back_but_import_does(self):
        inn=self.root/"in";inn.mkdir();(inn/"A.HEIC").write_bytes(b"one");self.e.scan(inn,self.lib,settle=0);self.delete(b"one")
        for _ in range(2):self.assertEqual(self.e.scan(inn,self.lib,settle=0)["skipped"],1)
        self.assertEqual(self.names(),[]);self.assertTrue((inn/"A.HEIC").exists());self.assertEqual(self.e.scan(inn,self.lib,"Import",settle=0)["added"],1);self.assertEqual((self.names(),self.e.deleted_count()),(["A.HEIC"],0))
    @unittest.skipUnless(os.name=="nt","Windows only")
    def test_real_recycle_bin(self):
        import ctypes
        from recycle import to_bin
        class Info(ctypes.Structure):_fields_=[("size",ctypes.c_uint32),("bytes",ctypes.c_int64),("items",ctypes.c_int64)]
        def items():x=Info(ctypes.sizeof(Info));ctypes.windll.shell32.SHQueryRecycleBinW(None,ctypes.byref(x));return x.items
        self.send(b"one",asset="1",name="Café 100% (é).HEIC");self.send(b"two",asset="2",name="B.HEIC");before=items()
        self.assertEqual(len(self.e.delete([self.item(b"one")["sha"],self.item(b"two")["sha"]],self.lib,to_bin)["deleted"]),2);self.assertEqual(items()-before,2)
        self.send(b"open",asset="3",name="C.HEIC")
        with self.file_of(b"open").open("rb"):self.assertEqual(self.e.delete([self.item(b"open")["sha"]],self.lib,to_bin)["kept"],["C.HEIC"])
# The shared server set-up comes from the iPhone tests; their own tests already run there.
for name in dir(Base):
    if name.startswith("test_"):setattr(DeleteTests,name,None)
del Base
if __name__=="__main__":unittest.main()
