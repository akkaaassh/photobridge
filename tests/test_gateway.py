import hashlib, http.client, json, ssl, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from core import Engine
from gateway import Gateway
class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.engine=Engine(self.root/'db.sqlite');self.g=Gateway(self.engine,self.root/'identity')
        patcher=patch("core.read_origin",return_value=("camera","Test Phone"));patcher.start();self.addCleanup(patcher.stop)
        with self.engine.db() as c:c.execute("INSERT INTO cameras VALUES('Test Phone',1)")
        src=self.root/'incoming';src.mkdir();self.data=b'photo-transfer-test'*2000
        (src/'IMG_1234.jpg').write_bytes(self.data);self.engine.scan(src,self.root/'master',settle=0)
        self.sha=hashlib.sha256(self.data).hexdigest()
        self.g.start('127.0.0.1',0,test=True)
        self.ctx=ssl.create_default_context(cafile=str(self.root/'identity'/'gateway-cert.pem'));self.ctx.check_hostname=False
    def tearDown(self):self.g.stop();self.tmp.cleanup()
    def request(self,path,body=None,token=None,headers=None):
        c=http.client.HTTPSConnection('127.0.0.1',self.g.port,context=self.ctx,timeout=5)
        h=dict(headers or {})
        if token:h['Authorization']='Bearer '+token
        if body is not None:h['Content-Type']='application/json'
        c.request('POST' if body is not None else 'GET',path,json.dumps(body) if body is not None else None,h)
        r=c.getresponse();data=r.read();status=r.status;rh=dict(r.getheaders());c.close()
        return status,data,rh
    def pair(self):
        code=self.g.pair_code().split('|')[3];body={'device_id':'a-valid-test-device-1234','name':'Pixel','code':code}
        status,data,_=self.request('/v1/pair',body);self.assertEqual(status,200)
        self.assertEqual(self.request('/v1/pair',body)[0],401)
        return json.loads(data)['token']
    def test_end_to_end(self):
        self.assertEqual(self.request('/v1/manifest')[0],401)
        token=self.pair()
        self.assertEqual(self.request('/v1/heartbeat',{'free_bytes':100000,'battery':50},token)[0],200)
        files=json.loads(self.request('/v1/manifest',token=token)[1])['files'];self.assertEqual(files[0]['sha'],self.sha);self.assertTrue(self.g.status()['device']['online'])
        self.assertEqual(self.request('/v1/file/'+self.sha,token=token)[1],self.data)
        status,data,headers=self.request('/v1/file/'+self.sha,token=token,headers={'Range':'bytes=100-'})
        self.assertEqual((status,data),(206,self.data[100:]));self.assertEqual(headers['Content-Range'],f'bytes 100-{len(self.data)-1}/{len(self.data)}')
        self.assertEqual(self.request('/v1/receipt',{'sha':self.sha,'size':0},token)[0],400)
        self.assertEqual(self.request('/v1/receipt',{'sha':self.sha,'size':len(self.data)},token)[0],200)
        self.assertEqual(self.request('/v1/receipt',{'sha':self.sha,'size':len(self.data)},token)[0],200)
        row=self.engine.list_media()[0];self.assertEqual(row['queue_state'],'delivered');self.assertEqual(row['cloud_state'],'unverified')
        self.assertEqual(Path(row['path']).read_bytes(),self.data)
        self.assertEqual(json.loads(self.request('/v1/manifest',token=token)[1])['files'],[])
        self.g.revoke();self.assertEqual(self.request('/v1/manifest',token=token)[0],401)
    def test_expired_code(self):
        code=self.g.pair_code().split('|')[3];self.g.pair_expiry=time.time()-1
        self.assertEqual(self.request('/v1/pair',{'device_id':'a-valid-test-device-1234','code':code})[0],401)
    def test_pixel_gets_previews_of_offered_photos_only(self):
        import io
        from PIL import Image
        b=io.BytesIO();Image.new("RGB",(900,600),"teal").save(b,"JPEG");(self.root/'incoming'/'real.jpg').write_bytes(b.getvalue())
        self.engine.scan(self.root/'incoming',self.root/'master',settle=0);sha=hashlib.sha256(b.getvalue()).hexdigest();token=self.pair()
        self.assertEqual(self.request('/v1/thumb/'+sha)[0],401)
        status,raw,h=self.request('/v1/thumb/'+sha,token=token);self.assertEqual((status,h['Content-Type'],raw[:2]),(200,'image/jpeg',b'\xff\xd8'))
        self.assertEqual(self.request('/v1/thumb/'+self.sha,token=token)[0],404)
        self.engine.set_queue([sha],'held');self.assertEqual(self.request('/v1/thumb/'+sha,token=token)[0],404)
        self.assertEqual(self.request('/v1/thumb/../x',token=token)[0],400)
