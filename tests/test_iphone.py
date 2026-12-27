import hashlib,http.client,json,socket,ssl,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from core import Engine,PARTS
import gateway
from gateway import Gateway
class IPhoneTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.root=Path(self.tmp.name);self.lib=self.root/"library";self.lib.mkdir()
        self.e=Engine(self.root/"db.sqlite3")
        patcher=patch("core.read_origin",return_value=("camera","Test Phone"));patcher.start();self.addCleanup(patcher.stop)
        with self.e.db() as c:c.execute("INSERT INTO cameras VALUES('Test Phone',1)")
        self.path=str(self.lib);self.g=Gateway(self.e,self.root/"id",lambda:self.path);self.g.start("127.0.0.1",0,test=True)
        self.ctx=ssl.create_default_context(cafile=str(self.root/"id"/"gateway-cert.pem"));self.ctx.check_hostname=False
        self.token=self.pair("iphone","iphone-se-device-0001")
    def tearDown(self):self.g.stop();self.tmp.cleanup()
    def call(self,method,path,body=None,token=None,headers=None):
        c=http.client.HTTPSConnection("127.0.0.1",self.g.port,context=self.ctx,timeout=15);h=dict(headers or {})
        if token is not False:h["Authorization"]="Bearer "+(token or self.token)
        if isinstance(body,dict):body=json.dumps(body)
        c.request(method,path,body,h);r=c.getresponse();out=(r.status,json.loads(r.read()));c.close();return out
    def pair(self,role,device):
        code=self.g.pair_code(role).split("|")
        status,data=self.call("POST","/v1/pair",{"device_id":device,"name":role,"code":code[3]},False);self.assertEqual((status,data["role"]),(200,role));return data["token"]
    def item(self,data,name="IMG_1.HEIC",asset="asset-1",resource="photo",**kw):
        return dict(sha=hashlib.sha256(data).hexdigest(),size=len(data),name=name,asset_id=asset,resource=resource,captured_at="2024-03-02T10:00:00+05:30",**kw)
    def begin(self,item):return self.call("POST","/v1/upload/begin",item)
    def put(self,item,data,offset=0):return self.call("PUT","/v1/upload/"+item["sha"],data,headers={"Upload-Offset":str(offset)})
    def send(self,data,**kw):
        x=self.item(data,**kw);s,r=self.begin(x);self.assertEqual(s,200)
        return r if r["state"]!="upload" else self.put(x,data[r["offset"]:],r["offset"])[1]
    def test_upload_keeps_name_bytes_and_skips_duplicates(self):
        data=b"original heic"*5000;r=self.send(data);self.assertEqual(r["result"],"added")
        row=self.e.list_media()[0];p=Path(row["path"]);self.assertEqual((p.name,p.read_bytes(),row["name"]),("IMG_1.HEIC",data,"IMG_1.HEIC"));self.assertEqual(p.parent.name,"03")
        self.assertEqual(self.send(data)["state"],"archived");self.assertEqual(self.send(data,asset="copy",name="Other.HEIC")["state"],"archived")
        self.assertEqual(self.e.stats()["count"],1);self.assertEqual(self.e.phone_stats("iphone-se-device-0001")["duplicates"],1)
        self.assertEqual(list((self.lib/PARTS).iterdir()),[])
        self.send(b"different photo",asset="b");self.assertEqual({Path(x["path"]).name for x in self.e.list_media()},{"IMG_1.HEIC","IMG_1 (2).HEIC"})
    def test_chunks_resume_and_wrong_offset(self):
        data=bytes(range(256))*9000;x=self.item(data);self.begin(x)
        self.assertEqual(self.put(x,data[:1000000])[1],{"state":"upload","offset":1000000})
        self.assertEqual(self.put(x,data[:10])[0],409)
        self.g.uploads.clear();self.assertEqual(self.put(x,data[1000000:],1000000)[1]["code"],"begin_required")
        self.assertEqual(self.begin(x)[1]["offset"],1000000)
        self.assertEqual(self.put(x,data[1000000:],1000000)[1]["state"],"archived");self.assertEqual(Path(self.e.list_media()[0]["path"]).read_bytes(),data)
    def test_dropped_connection_resumes(self):
        data=b"z"*3000000;x=self.item(data);self.begin(x)
        c=http.client.HTTPSConnection("127.0.0.1",self.g.port,context=self.ctx,timeout=5);c.putrequest("PUT","/v1/upload/"+x["sha"])
        for k,v in {"Authorization":"Bearer "+self.token,"Upload-Offset":"0","Content-Length":str(len(data))}.items():c.putheader(k,v)
        c.endheaders();c.send(data[:1500000]);c.sock.shutdown(socket.SHUT_RDWR);c.close()
        import time;time.sleep(.5);off=self.begin(x)[1]["offset"];self.assertTrue(0<off<=1500000)
        self.assertEqual(self.put(x,data[off:],off)[1]["result"],"added")
    def test_mismatch_rejected_and_logged(self):
        x=self.item(b"right bytes");self.begin(x);s,r=self.put(x,b"wrong bytes");self.assertEqual((s,r["code"]),(409,"checksum_mismatch"))
        self.assertEqual(self.e.stats()["count"],0);self.assertTrue(any("Rejected" in e["message"] for e in self.e.events()))
        self.assertEqual(self.begin(x)[1]["offset"],0);self.assertEqual(self.put(x,b"right bytes")[1]["result"],"added")
    def test_live_photo_pair(self):
        self.send(b"someone else",asset="0");self.send(b"still",asset="L");self.send(b"motion",asset="L",resource="pairedVideo",name="IMG_1.MOV")
        rows={Path(x["path"]).name:x["queue_state"] for x in self.e.list_media()};self.assertEqual(rows,{"IMG_1.HEIC":"queued","IMG_1 (2).HEIC":"queued","IMG_1 (2).MOV":"held"})
    def test_check_and_lost_archive(self):
        self.send(b"aaa");a=self.item(b"aaa");b=self.item(b"bbb");self.assertEqual(self.call("POST","/v1/check",{"items":[a,b]})[1]["states"],{a["sha"]:"archived",b["sha"]:"missing"})
        p=Path(self.e.list_media()[0]["path"]);p.unlink();self.assertEqual(self.call("POST","/v1/check",{"items":[a]})[1]["states"][a["sha"]],"missing")
        self.assertEqual(self.send(b"aaa")["result"],"repaired");self.assertEqual(p.read_bytes(),b"aaa")
    def test_devices_coexist_and_roles(self):
        pixel=self.pair("pixel","pixel-device-000001");second=self.pair("iphone","iphone-17-device-0002");self.send(b"photo")
        for t in (self.token,second,pixel):self.assertEqual(self.call("GET","/v1/status",token=t)[0],200)
        self.assertEqual(len(self.call("GET","/v1/manifest",token=pixel)[1]["files"]),1)
        self.assertEqual(self.call("GET","/v1/manifest")[0],403);self.assertEqual(self.call("POST","/v1/upload/begin",self.item(b"x"),pixel)[0],404)
        self.g.revoke("iphone-17-device-0002");self.assertEqual(self.call("GET","/v1/status",token=second)[0],401);self.assertEqual(self.call("GET","/v1/status",token=pixel)[0],200)
        s=self.g.status();self.assertEqual((s["device"]["id"],len(s["phones"])),("pixel-device-000001",1))
    def test_bad_input_and_missing_library(self):
        for bad in ({"name":"run.exe"},{"sha":"../x"},{"size":0},{"size":True},{"resource":"x"},{"captured_at":"soon"}):self.assertEqual(self.begin({**self.item(b"q"),**bad})[0],400,bad)
        self.path="";self.assertEqual(self.begin(self.item(b"q"))[0],503);self.assertFalse(self.call("GET","/v1/status")[1]["ready"])
    def test_parallel_uploads(self):
        out=[];ts=[threading.Thread(target=lambda i=i:out.append(self.send(b"%d"%i*50000,asset=str(i))["result"])) for i in range(8)]
        [t.start() for t in ts];[t.join() for t in ts];self.assertEqual(out,["added"]*8);self.assertEqual(len({x["path"] for x in self.e.list_media()}),8)
    def test_oversize_for_google_is_held(self):
        with patch("core.GOOGLE_PHOTO_LIMIT",5):self.send(b"large photo")
        self.assertEqual(self.e.list_media()[0]["queue_state"],"held")
    def test_networks(self):
        for ip,ok in {"192.168.1.5":True,"100.101.1.2":True,"8.8.8.8":False,"100.1.1.1":False,"127.0.0.1":False}.items():self.assertEqual(gateway.allowed(ip),ok)
    def test_address_change(self):
        self.g.stop();g=self.g
        with patch("gateway.addresses",return_value=["127.0.0.1"]),patch("gateway.private_ip",return_value=True),patch.object(g.announcer,"start"),patch("gateway.tailscale_address",return_value=None):
            self.assertEqual(g.watch("192.168.1.9"),"127.0.0.1");self.assertTrue(g.server);self.assertEqual(g.watch("192.168.1.9"),"127.0.0.1")
    def old(self,**files):
        d=self.root/"August";d.mkdir(exist_ok=True)
        for n,b in files.items():(d/(n+".HEIC")).write_bytes(b)
        return d
    def test_old_backup_is_recognised_and_never_copied(self):
        d=self.old(a=b"august one",b=b"august two");before={p:(p.read_bytes(),p.stat().st_mtime_ns) for p in d.iterdir()}
        self.assertEqual(self.e.add_old_backup(d,self.lib),(2,0))
        x=self.item(b"august one",name="Renamed.HEIC")
        self.assertEqual(self.call("POST","/v1/check",{"items":[x]})[1]["states"],{x["sha"]:"archived"})
        self.assertEqual(self.begin(x)[1]["state"],"archived")
        self.assertEqual(self.e.stats()["count"],0);self.assertEqual(self.e.queued_manifest(),[]);self.assertEqual([p for p in self.lib.rglob("*") if p.is_file()],[])
        self.assertEqual({p:(p.read_bytes(),p.stat().st_mtime_ns) for p in d.iterdir()},before)
        self.assertEqual((self.e.old_backups()[0]["files"],self.e.old_backups()[0]["matched"]),(2,1))
        self.assertEqual(self.send(b"september")["result"],"added");self.assertEqual(len(self.e.queued_manifest()),1)
    def test_old_backup_counts_only_while_the_same_file_is_there(self):
        d=self.old(a=b"one",b=b"two",c=b"three");self.e.add_old_backup(d,self.lib);sha=lambda b:hashlib.sha256(b).hexdigest()
        (d/"a.HEIC").unlink();(d/"b.HEIC").write_bytes(b"other")
        self.assertEqual(self.e.lookup([sha(b"one"),sha(b"two"),sha(b"three")]),{sha(b"one"):"missing",sha(b"two"):"missing",sha(b"three"):"archived"})
        self.assertEqual(self.e.add_old_backup(d,self.lib),(2,0));self.assertEqual(self.e.lookup([sha(b"other")])[sha(b"other")],"archived")
        self.assertEqual(self.send(b"one",asset="again")["result"],"added")
        self.e.forget_old_backup(self.e.old_backups()[0]["folder"]);self.assertEqual(self.e.lookup([sha(b"three")])[sha(b"three")],"missing");self.assertTrue((d/"c.HEIC").exists());self.assertEqual(self.e.old_backups(),[])
    def test_old_backup_stops_continues_and_refuses_the_library(self):
        d=self.old(a=b"one",b=b"two",c=b"three");n=iter([False,True])
        self.assertEqual(self.e.add_old_backup(d,self.lib,stop=lambda:next(n)),(1,0));self.assertFalse(self.e.old_backups()[0]["complete"])
        self.assertEqual(self.e.add_old_backup(d,self.lib),(3,0));self.assertTrue(self.e.old_backups()[0]["complete"])
        for bad in (self.lib,self.root,self.root/"nothing"):self.assertRaises(ValueError,self.e.add_old_backup,bad,self.lib)
if __name__=="__main__":unittest.main()
