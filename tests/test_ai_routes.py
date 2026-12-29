"""AI route access and quota transactions against the disposable Firestore emulator."""
import os
import io
import json
from PIL import Image
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

from test_studio import client
import ai_agent as a
from storage import root


class AgentRoutes(unittest.TestCase):
    def setUp(self):
        a.jobs.clear()
        self.addCleanup(a.jobs.clear)
        self.enterContext(patch.dict(os.environ,{"ONEINFER_API_KEY":"fake-key","ONEINFER_ALLOWED_EMAILS":"",
                      "ONEINFER_DAILY_LIMIT":"100","ONEINFER_USER_DAILY_LIMIT":"1","ONEINFER_VIDEO_DAILY_LIMIT":"5"}))

    def login(self):
        c=client()
        self.assertEqual(c.sign_in(secrets.token_hex(10)+"@example.org").status_code,200)
        return c

    def test_route_ownership(self):
        one,two=self.login(),self.login()
        settings=one.get("/ai/jobs").json()
        self.assertTrue(settings["enabled"])
        self.assertEqual(settings["models"]["video"],"Veo 3.1 Lite")
        self.assertEqual(settings["video_options"]["durations"],[4,6,8])
        space=int(one.params["workspace"])
        from settings import db
        with db() as con:
            owner=con.execute("select owner from workspaces where id=?",(space,)).fetchone()[0]
        id="a"*32
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path=Path(directory.name)/"out.jpg"
        path.write_bytes(b"test")
        a.jobs[id]={"id":id,"owner":owner,"space":space,"nonce":"b"*32,"kind":"image",
                    "status":"ready","stage":"Ready","expires":time.monotonic()+60,"copy":{"title":"Test"},
                    "media":path,"error":"","dir":directory}
        self.assertEqual(len(one.get("/ai/jobs").json()["jobs"]),1)
        self.assertEqual(two.get("/ai/jobs").json()["jobs"],[])
        self.assertEqual(two.get("/ai/media/"+id).status_code,404)
        self.assertEqual(two.post("/ai/discard/"+id,json={}).status_code,404)
        self.assertEqual(one.get("/ai/media/"+id).content,b"test")
        self.assertEqual(one.post("/ai/discard/"+id,json={}).status_code,200)
        self.assertEqual(one.get("/ai/media/"+id).status_code,404)

    def test_auth_and_feature_gate(self):
        self.assertEqual(client().get("/ai/jobs",params={"workspace":1}).status_code,401)
        c=self.login()
        with patch.dict(os.environ,{"ONEINFER_API_KEY":""}):
            self.assertFalse(c.get("/ai/jobs").json()["enabled"])
            self.assertEqual(c.post("/ai/generate",json={}).status_code,403)
        self.assertEqual(c.post("/ai/generate",json={"prompt":"not confirmed"}).status_code,400)
        with patch.object(a,"start",new=AsyncMock(return_value={"id":"a"*32,"kind":"text","status":"running","stage":"Working","error":"","copy":None,"media":None})) as start:
            request={"prompt":"Launch campaign","kind":"text","ratio":"1:1","tone":"Professional","duration":5,"audio":False,"nonce":"a"*32,"confirmed":True}
            invalid_video=request|{"kind":"video","ratio":"1:1","duration":10}
            self.assertEqual(c.post("/ai/generate",json=invalid_video).status_code,400)
            start.assert_not_awaited()
            self.assertEqual(c.post("/ai/generate",json=request).status_code,200)
            start.assert_awaited_once()

    def test_workflow_url_only_route_and_no_secret_exposure(self):
        c=self.login()
        url="https://api.oneinfer.ai/workflow/webhook/private-test-token"
        with patch.dict(os.environ,{"ONEINFER_WORKFLOW_URL":url,"ONEINFER_API_KEY":""}):
            response=c.get("/ai/jobs")
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()["enabled"])
            self.assertEqual(response.json()["mode"],"workflow")
            self.assertFalse(response.json()["video_enabled"])
            self.assertNotIn(url,response.text)
            opts={"prompt":"Write a social post","kind":"auto","ratio":"1:1","tone":"Professional","duration":4,"audio":False,"nonce":"d"*32,"confirmed":True}
            with patch.object(a,"reserve"),patch.object(a,"execute",new=AsyncMock()):
                response=c.post("/ai/generate",json=opts)
                self.assertEqual(response.status_code,200,response.text)
                self.assertNotIn(url,response.text)
                job=a.jobs[response.json()["id"]]
                job["variants"]={"facebook":{"caption":"Test final draft"}}
                job["status"]="ready"
                job["expires"]=time.monotonic()+60
                state=c.get("/ai/jobs").json()
                self.assertEqual(state["jobs"][0]["variants"]["facebook"]["caption"],"Test final draft")
                job["dir"].cleanup()
            self.assertEqual(c.post("/ai/generate",json=opts|{"kind":"image","nonce":"e"*32}).status_code,400)

    def test_multipart_attachment_ownership_and_invalid_files(self):
        owner,other=self.login(),self.login()
        opts={"prompt":"Write a caption","kind":"auto","ratio":"1:1","tone":"Professional","duration":4,"audio":False,"nonce":"a"*32,"confirmed":True}
        image=io.BytesIO()
        Image.new("RGB",(50,50),"red").save(image,format="PNG")
        data={"options":json.dumps(opts)}
        with patch.object(a,"reserve") as reserve,patch.object(a,"execute",new=AsyncMock()):
            invalid=owner.post("/ai/generate",data=data,files={"attachment":("fake.jpg",b"broken","image/jpeg")})
            self.assertEqual(invalid.status_code,400)
            reserve.assert_not_called()
            response=owner.post("/ai/generate",data=data,files={"attachment":("photo.png",image.getvalue(),"image/png")})
            self.assertEqual(response.status_code,200,response.text)
            job=response.json()
            self.assertEqual(job["attachment_kind"],"image")
            self.assertEqual(owner.get("/ai/attachment/"+job["id"]).status_code,200)
            self.assertEqual(other.get("/ai/attachment/"+job["id"]).status_code,404)
            self.assertEqual(client().get("/ai/attachment/"+job["id"]).status_code,401)
            self.assertEqual(reserve.call_count,1)
            a.jobs[job["id"]]["dir"].cleanup()

    def test_workflow_callback_needs_the_secret(self):
        c=client()
        with patch.dict(os.environ,{"ONEINFER_CALLBACK_SECRET":"s"*32}),patch.object(a.workflow_agent,"deliver",return_value=True) as deliver:
            body={"request_id":"a"*32,"result":{"status":"success","note":"x"*20000}}
            self.assertEqual(c.post("/ai/workflow-callback",json=body).status_code,403)
            deliver.assert_not_called()
            headers={"X-Crux-Callback":"s"*32,"Origin":"https://elsewhere.example"}
            self.assertEqual(c.post("/ai/workflow-callback",json=body,headers=headers).status_code,200)
            deliver.assert_called_once_with("a"*32,body["result"])
            deliver.return_value=False
            self.assertEqual(c.post("/ai/workflow-callback",json=body,headers=headers).status_code,404)

    def test_history_is_saved_private_and_deletable(self):
        import asyncio
        import chat_store
        one,two=self.login(),self.login()
        space=int(one.params["workspace"])
        from settings import db
        with db() as con:
            owner=con.execute("select owner from workspaces where id=?",(space,)).fetchone()[0]
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path=Path(directory.name)/"out.jpg"
        content=secrets.token_bytes(chat_store.PART+10)
        path.write_bytes(content)
        chat,id="c"*32,secrets.token_hex(16)
        job={"id":id,"owner":owner,"space":space,"conversation_id":chat,"nonce":"b"*32,"kind":"image",
             "prompt":"Make a post","reply":"Done","status":"running","stage":"Working","expires":float("inf"),
             "created":time.time(),"copy":None,"media":path,"error":"","dir":directory}
        async def fake(job,options):pass
        with patch.object(a,"generate",new=fake):
            asyncio.run(a.execute(job,{}))
        # A restart: nothing left in memory, on disk or in the cache.
        a.jobs.clear()
        chat_store._cache.clear()
        saved=one.get("/ai/jobs").json()["jobs"]
        self.assertEqual([(t["id"],t["reply"],t["has_media"]) for t in saved],[(id,"Done",True)])
        self.assertEqual(one.get("/ai/media/"+id).content,content)
        self.assertEqual(two.get("/ai/jobs").json()["jobs"],[])
        self.assertEqual(two.get("/ai/media/"+id).status_code,404)
        self.assertEqual(two.post("/ai/chats/"+chat+"/delete",json={}).status_code,200)
        self.assertEqual(len(one.get("/ai/jobs").json()["jobs"]),1)
        self.assertEqual(one.post("/ai/chats/"+chat+"/delete",json={}).status_code,200)
        chat_store._cache.clear()
        self.assertEqual(one.get("/ai/jobs").json()["jobs"],[])
        self.assertEqual(one.get("/ai/media/"+id).status_code,404)
        self.assertEqual(list(chat_store._space(owner,space).collection("chunks").stream()),[])

    def test_quota_persists(self):
        owner=secrets.randbelow(10**9)+10000000
        a.reserve(owner,"text")
        with self.assertRaisesRegex(a.AgentError,"limit"):
            a.reserve(owner,"image")
        a.reserve(owner+1,"video")
        # Global count is shared even across separate users.
        with patch.dict(os.environ,{"ONEINFER_DAILY_LIMIT":"1"}):
            with self.assertRaisesRegex(a.AgentError,"limit"):
                a.reserve(owner+2,"text")
        self.assertTrue(any(doc.to_dict().get("count",0)>=2 for doc in root.collection("ai_usage").stream()))
