import unittest,secrets,asyncio,time,httpx,tempfile,json
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
from unittest.mock import patch,AsyncMock
from test_studio import client,state,account
from settings import cfg,seal
from providers import SocialProviders,ProviderError
import publish,channels
key="12345678:"+"a"*35
def answer(**data):
    return httpx.Response(200,json=data)
def telegram(r):
    method=r.url.path.split("/")[-1]
    return answer(ok=True,result={"getMe":{"id":12345678,"is_bot":True},"getChat":{"id":-10098765432,"type":"channel","title":"Studio Channel"},"getChatMember":{"status":"administrator","can_post_messages":True}}.get(method,{"message_id":432}))
class Integrations(unittest.TestCase):
 def setUp(self):
    self.c=client()
    assert self.c.sign_in(secrets.token_hex(7)+"@example.com").is_success
    self.enterContext(patch.dict("os.environ",DEMO_MODE="false"))
    self.enterContext(patch.dict(cfg.credentials,{"linkedin":("abc","test"),"threads":("123","test")}))
    self.payload={"token":key,"channel":"@mychannel"}
 def use(self,handler):
    factory=httpx.AsyncClient
    self.enterContext(patch("main.httpx.AsyncClient",side_effect=lambda **kwargs:factory(transport=httpx.MockTransport(handler),**kwargs)))
 def connect(self,p):
    r=self.c.post("/connect/"+p,json={})
    q=parse_qs(urlsplit(r.json()["url"]).query)
    assert q["redirect_uri"]==[cfg.callback(p)]
    assert ("w_member_social" if p=="linkedin" else "threads_content_publish") in q["scope"][0]
    resp=self.c.get("/api/social/"+p+"/callback",params={"state":q["state"][0],"code":"dummy"},follow_redirects=False)
    self.assertIn("result=connected",resp.headers["location"])
    self.assertEqual(self.c.get("/api/social/"+p+"/callback",params={"state":q["state"][0],"code":"dummy"}).status_code,400)
    self.assertEqual(state(self.c)["accounts"][0]["platform"],p)
 def test_linkedin_connect(self):
    self.use(lambda r:answer(access_token="mock",expires_in=9999) if r.method=="POST" else answer(sub="abcd",name="Demo"))
    self.connect("linkedin")
 def test_threads_connect(self):
    self.use(lambda r:answer(id="789",username="demo") if r.url.path.endswith("/me") else answer(access_token="mock",expires_in=50000))
    self.connect("threads")
 def test_bot(self):
    self.use(telegram)
    r=self.c.post("/connect/telegram",json=self.payload)
    self.assertTrue(r.is_success,r.text)
    result=state(self.c)
    self.assertNotIn(key,str(result))
    a=result["accounts"][0]
    assert a["name"]=="Studio Channel"
    assert self.c.post("/check/"+str(a["id"]),json={}).is_success
    other=self.c.post("/workspaces",json={"name":"Second"}).json()
    self.c.params={"workspace":other["id"]}
    self.assertEqual(self.c.post("/connect/telegram",json=self.payload).status_code,400)
    self.assertEqual(state(self.c)["accounts"],[])
 def test_reject_bot(self):
    self.use(lambda r:answer(ok=True,result={"status":"member"}) if r.url.path.endswith("getChatMember") else telegram(r))
    self.assertEqual(self.c.post("/connect/telegram",json=self.payload).status_code,400)
    assert not state(self.c)["accounts"]
 def test_limits(self):
    for p,n in [("linkedin",3000),("threads",500),("telegram",4096)]:
        aid=account(self.c,p)
        self.assertEqual(self.c.post('/posts',data={"caption":"x"*(n+1),"account":aid}).status_code,400)
 def test_delivery(self):
    def handler(r):
        if r.url.host=="api.telegram.org":return answer(ok=True,result={"id":-10098764432,"type":"channel","title":"Another channel"}) if r.url.path.endswith("getChat") else telegram(r)
        if r.url.path.endswith("/userinfo"):return answer(sub="member9",name="Tester")
        if r.url.path.endswith("/posts"):return httpx.Response(201,headers={"x-restli-id":"urn:li:share:909"})
        if r.url.path.endswith("/me"):return answer(id="989",username="studio")
        if r.url.path.endswith("/989/threads"):return answer(id="88")
        if r.url.path.endswith("/88"):return answer(status="FINISHED")
        if r.url.path.endswith("/threads_publish"):return answer(id="900")
        return answer(access_token="mock",expires_in=999999)
    self.use(handler)
    for p in ("linkedin","threads"):
        u=self.c.post("/connect/"+p,json={}).json()["url"]
        stateval=parse_qs(urlsplit(u).query)["state"][0]
        self.c.get("/api/social/"+p+"/callback",params={"state":stateval,"code":"mock"},follow_redirects=False)
    assert self.c.post("/connect/telegram",json=self.payload).is_success
    a=state(self.c)["accounts"]
    assert len(a)==3
    assert self.c.post("/posts",data={"caption":"Test","account":[x["id"] for x in a]}).is_success
    for x in a:assert asyncio.run(publish.work(x["platform"]))
    jobs=state(self.c)["posts"][0]["jobs"]
    assert all(x["status"]=="submitted" for x in jobs),jobs
    assert {x["remote"] for x in jobs}=={"900","urn:li:share:909","432"}
 def test_six_queue(self):
    ids=[account(self.c,p) for p in cfg.credentials]
    def box(s):return (8+len(s)-4).to_bytes(4,'big')+s
    movie=box(b'ftypisom')+box(b'moov')+box(b'mdat')
    with patch.object(cfg,"ready",return_value=True):
        r=self.c.post("/posts",data={"account":ids,"caption":"Hi","title":"Video","kids":"no","due":time.time()+200},files={"file":("clip.mp4",movie,"video/mp4")})
        assert r.is_success,r.text
        jobs=state(self.c)["posts"][0]["jobs"]
        assert len(jobs)==6 and all(j["status"]=="queued" for j in jobs)
        for j in jobs:assert self.c.post("/job/%s/cancel"%j["id"],json={}).is_success
class Send(unittest.IsolatedAsyncioTestCase):
 async def test_threads_refresh(self):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:answer(access_token="new",expires_in=90000))) as c:
        result=await SocialProviders(cfg,c).refresh_if_needed("threads",{"access_token":"old","expires_at":time.time()+400})
        assert result["access_token"]=="new"
 async def test_telegram_formats(self):
    methods=[]
    def handler(r):
        methods.append(r.url.path.split('/')[-1])
        return telegram(r)
    with tempfile.TemporaryDirectory() as d:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            for ext in ("",".jpg",".mp4"):
                path=Path(d)/("post"+ext) if ext else None
                if path:path.write_bytes(b'file')
                assert await channels.send_channel(c,key,"-10022",path,"Hi")==432
    assert methods==["sendMessage","sendPhoto","sendVideo"]
 async def test_threads_formats(self):
    for path,kind in [(None,'TEXT'),(Path("p.jpg"),'IMAGE'),(Path("p.mp4"),'VIDEO')]:
        def handler(r):
            if r.url.path.endswith('/threads'):
                assert parse_qs(r.content.decode())["media_type"]==[kind]
                return answer(id="345")
            if r.method=="GET":return answer(status="FINISHED")
            return answer(id="432")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            assert await channels.send_threads(SocialProviders(cfg,c),{},"123",path,"Hi")=="432"
 async def test_threads_error(self):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:answer(id="555") if r.method=="POST" else answer(status="ERROR"))) as c:
        with self.assertRaises(ProviderError):await channels.send_threads(SocialProviders(cfg,c),{},"123",None,"Hi")
 async def test_linkedin_formats(self):
    def handler(r):
        if r.url.path.endswith("/posts"):
            obj=json.loads(r.content)
            assert obj["author"]=="urn:li:person:abc"
            return httpx.Response(201,headers={"x-restli-id":"urn:li:share:91"})
        if r.method=="PUT":return httpx.Response(201,headers={'ETag':'"tag"'})
        if r.method=="GET":return answer(status="AVAILABLE")
        if "finalizeUpload" in str(r.url):
            assert json.loads(r.content)["finalizeUploadRequest"]["uploadedPartIds"]==["tag","tag"]
            return httpx.Response(200)
        url='https://www.linkedin.com/dms-uploads/test'
        return answer(value=dict(uploadUrl=url,image="urn:li:image:1",video="urn:li:video:2",uploadInstructions=[dict(uploadUrl=url,firstByte=i,lastByte=i+1) for i in (0,2)]))
    with tempfile.TemporaryDirectory() as d:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            for ext in ("",".jpg",".mp4"):
                path=Path(d)/("post"+ext) if ext else None
                if path:path.write_bytes(b'file')
                assert await channels.send_linkedin(SocialProviders(cfg,c),{"Authorization":"Bearer mock"},"abc",path,"Hi")=="urn:li:share:91"
 async def test_unknown(self):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(502))) as c:
        with self.assertRaises(ProviderError) as err:await channels.send_channel(c,key,"-10022",None,"Hi")
        assert err.exception.uncertain and key not in str(err.exception)
