"""AI route access and quota transactions against the disposable Firestore emulator."""
import os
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
            request={"prompt":"Launch campaign","kind":"text","ratio":"1:1","tone":"Professional","language":"English","duration":5,"audio":False,"nonce":"a"*32,"confirmed":True}
            invalid_video=request|{"kind":"video","ratio":"1:1","duration":10}
            self.assertEqual(c.post("/ai/generate",json=invalid_video).status_code,400)
            start.assert_not_awaited()
            self.assertEqual(c.post("/ai/generate",json=request).status_code,200)
            start.assert_awaited_once()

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
