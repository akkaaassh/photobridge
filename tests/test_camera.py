"""Only the owner's own camera captures may reach the Pixel. Uses real file formats."""
import hashlib,sqlite3,tempfile,unittest
from pathlib import Path
from PIL import Image,TiffImagePlugin
from core import Engine
from gateway import Gateway
from origin import read_origin
MINE,FRIEND="iPhone SE (2nd generation)","iPhone 17 Pro"
def photo(p,model=None,make="Apple",comment=None,color="green"):
    ex=Image.Exif()
    if model:ex[271]=make;ex[272]=model
    if comment:ex[34665]={37510:comment}
    im=Image.new("RGB",(320,240),color)
    if p.suffix.lower()==".heic":
        import pillow_heif;pillow_heif.from_pillow(im).save(p,exif=ex.tobytes())
    else:im.save(p,exif=ex)
    return p
def box(kind,data):return (len(data)+8).to_bytes(4,"big")+kind+data
def movie(p,model=None,make="Apple",mp4=False,extra=b"",old=False):
    pairs=[(b"com.apple.quicktime.software",b"27.4")]+([(b"com.apple.quicktime.make",make.encode()),(b"com.apple.quicktime.model",model.encode())] if model else [])
    keys=box(b"keys",bytes(4)+len(pairs).to_bytes(4,"big")+b"".join(box(b"mdta",k) for k,_ in pairs))
    ilst=box(b"ilst",b"".join(box(n.to_bytes(4,"big"),box(b"data",(1).to_bytes(4,"big")+bytes(4)+v)) for n,(_,v) in enumerate(pairs,1)))
    meta=box(b"meta",(bytes(4) if mp4 else b"")+box(b"hdlr",bytes(24))+keys+ilst)
    if old:meta=box(b"udta",b"".join(box(k,len(v).to_bytes(2,"big")+bytes(2)+v) for k,v in ((b"\xa9mak",b"Apple"),(b"\xa9mod",model.encode()))))
    p.write_bytes(box(b"ftyp",b"qt  "+bytes(8))+box(b"mdat",bytes(500)+extra)+box(b"moov",box(b"mvhd",bytes(100))+meta));return p
class CameraTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.root=Path(self.tmp.name)
        self.src=self.root/"in";self.src.mkdir();self.lib=self.root/"lib";self.lib.mkdir()
        self.e=Engine(self.root/"db.sqlite3");self.g=Gateway(self.e,self.root/"id",lambda:str(self.lib))
    def tearDown(self):self.tmp.cleanup()
    def scan(self,**kw):return self.e.scan(self.src,self.lib,settle=0,**kw)
    def offered(self):return sorted(x["name"] for x in self.g.manifest()["files"])
    def sha(self,name):return next(x["sha"] for x in self.e.list_media() if x["name"]==name)
    def upload(self,p,resource="photo",asset="a",origin=None,device="phone-1"):
        data=p.read_bytes();sha=hashlib.sha256(data).hexdigest()
        item=dict(sha=sha,size=len(data),name=p.name,asset_id=asset,resource=resource,captured_at="2026-12-20T10:00:00+05:30")
        if origin:item["origin"]=origin
        if self.g.begin(device,item)["state"]=="upload":
            import io;self.g.receive(device,sha,0,len(data),io.BytesIO(data))
        return sha
    def test_reads_real_formats(self):
        for name in ("a.heic","a.jpg"):self.assertEqual(read_origin(photo(self.root/name,MINE),"Photo"),("camera",MINE))
        self.assertEqual(read_origin(photo(self.root/"s.png",comment=b"ASCII\0\0\0Screenshot"),"Photo"),("screenshot",""))
        self.assertEqual(read_origin(photo(self.root/"w.jpg"),"Photo"),("other",""))
        for kw in ({},{"mp4":True},{"old":True}):self.assertEqual(read_origin(movie(self.root/"v.mov",MINE,**kw),"Video"),("camera",MINE),kw)
        self.assertEqual(read_origin(movie(self.root/"n.mov"),"Video"),("other",""))
        # The words alone, somewhere in the video data, prove nothing.
        self.assertEqual(read_origin(movie(self.root/"x.mov",extra=b"com.apple.quicktime.model Apple "+MINE.encode()),"Video"),("other",""))
        ifd=TiffImagePlugin.ImageFileDirectory_v2();ifd[271]="Apple";ifd[272]=FRIEND;ifd[259]=52546
        with (self.root/"r.dng").open("wb") as f:f.write(b"II*\0\x08\0\0\0");ifd.save(f)
        self.assertEqual(read_origin(self.root/"r.dng","Photo"),("camera",FRIEND))
        for junk in (b"",b"junk"*50,b"\0\0\0\x01moov"):
            (self.root/"j.mov").write_bytes(junk);self.assertEqual(read_origin(self.root/"j.mov","Video"),("other",""))
            (self.root/"j.heic").write_bytes(junk);self.assertEqual(read_origin(self.root/"j.heic","Photo"),("other",""))
    def test_only_my_cameras_are_offered(self):
        photo(self.src/"mine.heic",MINE);movie(self.src/"slowmo.mov",MINE);photo(self.src/"friend.heic",FRIEND)
        photo(self.src/"shot.png",comment=b"ASCII\0\0\0Screenshot");photo(self.src/"whatsapp.jpg");movie(self.src/"reel.mp4")
        self.scan();self.assertEqual(self.e.stats()["count"],6)
        self.assertEqual(self.offered(),[],"nothing goes before the owner has said which camera is theirs")
        self.assertEqual({(c["model"],c["mine"]) for c in self.e.cameras()},{(MINE,None),(FRIEND,None)})
        self.e.set_camera(MINE,True);self.assertEqual(self.offered(),["mine.heic","slowmo.mov"]);self.assertEqual(self.e.stats()["pending"],2)
        for name in ("friend.heic","shot.png","whatsapp.jpg","reel.mp4"):
            with self.assertRaises(FileNotFoundError):self.g.entry(self.sha(name))
        photo(self.src/"later.heic",MINE,color="red");photo(self.src/"later.png",color="red");self.scan()
        self.assertEqual(self.offered(),["later.heic","mine.heic","slowmo.mov"])
        self.e.set_camera(MINE,False);self.assertEqual(self.offered(),[])
        with self.assertRaises(ValueError):self.e.set_camera("Never seen",True)
    def test_choose_by_hand(self):
        photo(self.src/"mine.heic",MINE);photo(self.src/"party.heic",FRIEND);photo(self.src/"meme.jpg");self.scan();self.e.set_camera(MINE,True)
        x=self.e.choices();self.assertEqual(x["counts"],{"camera":1,"other":1});self.assertEqual({f["name"] for f in x["files"]},{"party.heic","meme.jpg"})
        self.assertEqual([f["name"] for f in self.e.choices("camera")["files"]],["party.heic"])
        self.e.set_queue([self.sha("party.heic")],"queued");self.assertEqual(self.offered(),["mine.heic","party.heic"])
        # Later automatic decisions leave manual ones alone, in both directions.
        self.e.set_queue([self.sha("mine.heic")],"held");self.e.set_camera(FRIEND,False);self.e.set_camera(MINE,True);self.scan()
        self.assertEqual(self.offered(),["party.heic"])
    def test_airdrop_from_the_same_model(self):
        photo(self.root/"first.heic",MINE);self.upload(self.root/"first.heic",origin="camera");self.e.set_camera(MINE,True)
        self.upload(photo(self.root/"drop.heic",MINE,color="blue"),asset="b",origin="added")
        self.upload(photo(self.root/"future.heic",MINE,color="pink"),asset="c",origin="something-new")
        self.assertEqual(self.offered(),["first.heic"])
        # An older app sends no origin; after its update the next check corrects the photo.
        p=photo(self.root/"old.heic",MINE,color="red");self.upload(p,asset="d");self.assertEqual(self.offered(),["first.heic","old.heic"])
        self.upload(p,asset="d",origin="added");self.assertEqual(self.offered(),["first.heic"])
        # Taken on one of my phones and AirDropped to my other one: still mine.
        self.upload(p,asset="z",origin="camera",device="phone-2");self.assertEqual(self.offered(),["first.heic","old.heic"])
    def test_an_airdrop_is_never_offered_even_briefly(self):
        photo(self.root/"first.heic",MINE);self.upload(self.root/"first.heic",origin="camera");self.e.set_camera(MINE,True)
        record=self.e.record_phone_item;during=[]
        self.e.record_phone_item=lambda *a:(during.append(self.offered()),record(*a))
        self.upload(photo(self.root/"drop.heic",MINE,color="blue"),asset="b",origin="added")
        self.assertEqual(during,[["first.heic"]])
    def test_live_and_edited(self):
        self.upload(photo(self.root/"IMG_1.heic",MINE),asset="L",origin="camera");self.upload(movie(self.root/"IMG_1.mov",MINE),"pairedVideo","L","camera")
        self.upload(photo(self.root/"IMG_E1.jpg"),"fullSizePhoto","L","camera")
        self.upload(photo(self.root/"IMG_E2.jpg",color="red"),"fullSizePhoto","M","added");self.e.set_camera(MINE,True)
        self.assertEqual(self.offered(),["IMG_1.heic","IMG_E1.jpg"])
        self.assertEqual([f["name"] for f in self.e.choices()["files"]],["IMG_E2.jpg"],"the motion half is never offered as a separate clip")
    def test_import_hold_is_respected(self):
        photo(self.src/"old.heic",MINE);self.scan(origin="Import",hold=True);self.e.set_camera(MINE,True);self.assertEqual(self.offered(),[])
    def test_upgrade_checks_the_waiting_queue(self):
        for n,m in (("mine.heic",MINE),("friend.heic",FRIEND),("meme.jpg",None),("kept.heic",MINE)):photo(self.src/n,m,color={"kept.heic":"red"}.get(n,"green"))
        self.scan();path=self.e.db_path
        c=sqlite3.connect(path);c.execute("UPDATE media SET queue_state=CASE name WHEN 'kept.heic' THEN 'held' ELSE 'queued' END")
        for col in ("origin","camera","choice"):c.execute(f"ALTER TABLE media DROP COLUMN {col}")
        c.execute("ALTER TABLE phone_items DROP COLUMN origin");c.execute("DROP TABLE cameras");c.execute("PRAGMA user_version=2");c.commit();c.close()
        self.e=Engine(path);self.g=Gateway(self.e,self.root/"id",lambda:str(self.lib))
        self.assertEqual(self.offered(),[],"old queue entries wait until they are checked")
        p=Path(next(x["path"] for x in self.e.list_media() if x["name"]=="mine.heic"));p.rename(p.with_suffix(".away"))
        self.assertEqual(self.e.check_origins(),3);self.e.set_camera(MINE,True);self.assertEqual(self.offered(),[])
        p.with_suffix(".away").rename(p);self.assertEqual(self.e.check_origins(),1);self.assertEqual(self.offered(),["mine.heic"])
        self.assertEqual(self.e.check_origins(),0);self.assertEqual(self.e.list_media(state="held").__len__(),3)
        self.assertEqual(len(list((path.parent/"backups").glob("library-before-schema-3.sqlite3"))),1)
if __name__=="__main__":unittest.main()
