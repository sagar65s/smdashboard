import os,io,secrets,unittest
from unittest.mock import patch
from fastapi import HTTPException
from PIL import Image
from test_studio import client,db,account
from settings import folder
from publish import next_delay

class Security(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts",clear=True))
        self.u=secrets.token_hex(10)+"@example.org"
        self.c=client()
        self.c.sign_in(self.u)
        self.w=self.c.params['workspace']
        self.p=self.enterContext(patch("main.sign_in",return_value=self.u))
        self.url=f"/workspaces/{self.w}/delete"
        self.body=dict(name="Test",password="password-new")
    def remove(self):
        return self.c.post(self.url,json=self.body)
    def post(self):
        a=account(self.c,"facebook")
        buf=io.BytesIO()
        Image.new("RGB",(120,150)).save(buf,"PNG")
        r=self.c.post('/posts',data={"account":a,"action":"draft","caption":"A"},files={'file':('a.png',buf.getvalue(),'image/png')})
        self.assertEqual(r.status_code,200,r.text)
        self.pid=r.json()['id']
        self.name=self.c.get("/state").json()['posts'][0]['media']
    def test_owner(self):
        other=client()
        other.sign_in("x"+self.u)
        self.assertEqual(other.post(self.url,json=self.body).status_code,403)
        self.p.assert_not_called()
    def test_password(self):
        self.p.side_effect=HTTPException(403,"wrong")
        for _ in range(5):self.assertEqual(self.remove().status_code,403)
        self.assertEqual(self.remove().status_code,429)
        self.assertTrue(self.c.get("/workspaces").json())
    def test_confirm(self):
        self.body["name"]="wrong"
        self.assertEqual(self.remove().status_code,400)
        self.p.assert_not_called()
    def test_identity(self):
        self.p.return_value='other'
        self.assertEqual(self.remove().status_code,403)
    def test_active_post(self):
        self.post()
        with db() as con:con.execute("update jobs set status='sending' where post=?",(self.pid,))
        self.assertEqual(self.remove().status_code,409)
    def test_cache_lost(self):
        self.post()
        b=(folder/self.name).read_bytes()
        (folder/self.name).unlink()
        self.assertEqual(self.c.get('/preview/'+str(self.pid)).content,b)
    def test_cascade(self):
        self.post()
        other=self.c.post("/workspaces",json={"name":"safe"}).json()["id"]
        with db() as con:con.execute("update jobs set status='queued' where post=?",(self.pid,))
        self.assertLessEqual(next_delay(["facebook"]),1)
        self.assertEqual(self.remove().status_code,200)
        self.assertFalse((folder/self.name).exists())
        self.assertEqual(self.c.get("/workspaces").json(),[{"id":other,"name":"safe"}])
        with db() as con:
            for t in ("posts","accounts","requests"):
                self.assertIsNone(con.execute(f"select 1 from {t} where uid=?",(self.w,)).fetchone())
            self.assertIsNone(con.execute("select 1 from jobs where post=?",(self.pid,)).fetchone())
            self.assertIsNone(con.execute("select 1 from studio_media where name=?",(self.name,)).fetchone())
        self.assertEqual(self.remove().status_code,403)
