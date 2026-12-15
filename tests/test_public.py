import os, secrets, unittest
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
from test_studio import account, client, cfg

class Public(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts",clear=True))
        self.enterContext(patch.object(cfg,"ready",return_value=True))
        self.enterContext(patch.dict(os.environ, DEMO_MODE="false"))

    def login(self, email, user):
        with patch("identity.sign_in",return_value=user):
            c=client()
            r=c.post("/auth/login",json={"email":email,"password":"temporary-test","create_workspace":True})
            self.assertEqual(r.status_code,200,r.text)
            spaces=c.get("/workspaces").json()
            self.assertEqual(len(spaces),1)
            c.params={"workspace":spaces[0]["id"]}
            return c

    def test_entries(self):
        c=client()
        with patch("main.db",side_effect=AssertionError):
            for url in ("/","/login","/signup","/healthz"):
                self.assertEqual(c.get(url).status_code,200)
            self.assertEqual(c.get("/workspaces").status_code,401)
        r=c.get("/signup",headers={"host":"other.example.org"},follow_redirects=False)
        self.assertEqual(r.headers["location"],"https://smdashboard-1vhv.onrender.com/signup")

    def test_two_people_and_two_devices(self):
        uid=secrets.token_hex(10)
        email=uid+"+test@example.org"
        a=self.login(email,uid)
        other=secrets.token_hex(10)
        b=self.login(other+"@example.net",other)
        aid=account(a,"facebook")
        r=a.post("/posts",data={"account":aid,"action":"draft","caption":"A only"})
        self.assertTrue(r.is_success,r.text)
        self.assertNotEqual(a.params["workspace"],b.params["workspace"])
        for path in ("/state","/preview/"+str(r.json()["id"])):
            self.assertEqual(b.get(path,params=a.params).status_code,403)
        self.assertEqual(b.get("/state").json()["accounts"],[])
        self.assertEqual(b.get("/state").json()["posts"],[])
        self.assertEqual(b.get("/state").json()["setup"],{})
        self.assertFalse(b.post("/posts",data={"account":aid,"caption":"not mine"}).is_success)
        self.assertFalse(b.post("/disconnect/"+str(aid),json={}).is_success)
        a2=self.login(email,uid)
        self.assertEqual(a2.get("/state").json()["posts"][0]["caption"],"A only")
        self.assertTrue(a.post("/auth/logout",json={}).is_success)
        self.assertEqual(a.get("/state").status_code,401)
        self.assertEqual(a2.get("/state").status_code,200)

    def test_oauth_state_bound_to_session(self):
        id1,id2=secrets.token_hex(8),secrets.token_hex(8)
        a=self.login(id1+"@example.com",id1)
        b=self.login(id2+"@example.com",id2)
        url=a.post("/connect/youtube",json={}).json()["url"]
        state=parse_qs(urlparse(url).query)["state"][0]
        callback="/api/social/youtube/callback?error=access_denied&state="+state
        for browser,status in ((b,400),(a,307),(a,400)):
            r=browser.get(callback,params={"error":"access_denied","state":state},follow_redirects=False)
            self.assertEqual(r.status_code,status,r.text)
        self.assertIn("OAuth",a.get("/state").json()["notice"])
        self.assertFalse(b.get("/state").json()["notice"])
