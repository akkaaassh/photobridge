import sys,tempfile,unittest,io,hashlib,json,urllib.error,urllib.request
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from updater import repository,release_candidate,check,download,validate_url,ASSET_HOSTS,RedirectGuard,MIN_SIZE
class UpdateTests(unittest.TestCase):
    def asset(self,build,digest=True,size=MIN_SIZE+5):
        tag=f"build-{build}";name=f"PhotoBridge-Windows-Setup-{tag}.exe"
        return {"tag_name":tag,"body":"new features","assets":[{"name":name,"browser_download_url":f"https://github.com/owner/photobridge/releases/download/{tag}/{name}","size":size,"digest":"sha256:"+"a"*64 if digest else None}]}
    def test_repository(self):
        self.assertEqual(repository("https://github.com/Owner/PhotoBridge.git"),"owner/photobridge")
        for bad in ["https://evil.test/owner/repo","owner/..","owner/repo/extra","owner/repo?token=bad"]:
            with self.assertRaises(ValueError):repository(bad)
    def test_candidate(self):
        self.assertEqual(release_candidate(self.asset(10),"owner/photobridge",9)["build"],10)
        self.assertIsNone(release_candidate(self.asset(9),"owner/photobridge",9))
        self.assertIsNone(release_candidate(self.asset(8),"owner/photobridge",9))
        for tag in ("android-v3.0.0","windows-v9.0.0","build-x","build-0"):
            x=self.asset(10);x["tag_name"]=tag;self.assertIsNone(release_candidate(x,"owner/photobridge",0))
    def test_missing_digest_tiny_duplicate_and_bad_url(self):
        for x in (self.asset(3,False),self.asset(3,size=1)):
            with self.assertRaises(ValueError):release_candidate(x,"owner/photobridge",0)
        x=self.asset(3);x["assets"].append(x["assets"][0])
        with self.assertRaises(ValueError):release_candidate(x,"owner/photobridge",0)
        x=self.asset(3);x["assets"][0]["browser_download_url"]="https://evil.test/installer.exe"
        with self.assertRaises(ValueError):release_candidate(x,"owner/photobridge",0)
    def test_host_guard(self):
        for host in ASSET_HOSTS:validate_url("https://"+host+"/file",ASSET_HOSTS)
        for url in ["https://github.com.evil.test/file","http://github.com/file","https://user@github.com/file","https://github.com:8443/file","https://evil.test/","file:///tmp/file"]:
            with self.assertRaises(ValueError):validate_url(url,ASSET_HOSTS)
        with self.assertRaises(ValueError):RedirectGuard(ASSET_HOSTS).redirect_request(urllib.request.Request("https://github.com/file"),None,302,"",{},"https://evil.test/file")
    class Response(io.BytesIO):
        def __init__(self,data,url):super().__init__(data);self.url=url
        def geturl(self):return self.url
    def test_latest_and_android_fallback(self):
        api="https://api.github.com/repos/owner/photobridge/releases/latest"
        with patch("updater.request",return_value=self.Response(json.dumps(self.asset(8)).encode(),api)) as r:
            self.assertEqual(check("owner/photobridge",7)["build"],8);r.assert_called_once_with(api)
        fallback="https://api.github.com/repos/owner/photobridge/releases?per_page=100"
        with patch("updater.request",side_effect=[self.Response(b'{"tag_name":"android-v1.0.0"}',api),self.Response(json.dumps([self.asset(8),self.asset(12)]).encode(),fallback)]):
            self.assertEqual(check("owner/photobridge",7)["build"],12)
    def test_download_verified_and_tampered(self):
        payload=b"MZ"+b"a"*MIN_SIZE
        x=self.asset(10,size=len(payload));x["assets"][0]["digest"]="sha256:"+hashlib.sha256(payload).hexdigest()
        expected=release_candidate(x,"owner/photobridge",0)
        with tempfile.TemporaryDirectory() as d:
            seen=[]
            with patch("updater.request",return_value=self.Response(payload,"https://release-assets.githubusercontent.com/file")):
                stage,exe=download(expected,"owner/photobridge",lambda n,t:seen.append((n,t)),d)
                self.assertEqual(exe.read_bytes(),payload);self.assertEqual(seen[-1],(len(payload),len(payload)))
            for bad in (b"bad",b"MZ"+b"b"*MIN_SIZE,payload+b"x"):
                with patch("updater.request",return_value=self.Response(bad,"https://objects.githubusercontent.com/file")):
                    with self.assertRaises(ValueError):download(expected,"owner/photobridge",lambda *_:None,d)
            with patch("updater.request",return_value=self.Response(payload,"https://evil.test/file")):
                with self.assertRaises(ValueError):download(expected,"owner/photobridge",lambda *_:None,d)
            self.assertEqual(len(list(Path(d).iterdir())),1)
if __name__=="__main__":unittest.main()
