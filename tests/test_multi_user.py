"""Integration tests on an isolated Firestore emulator. Never contact a platform."""
import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import httpx
from test_studio import client, state, cfg, db
from settings import unseal


def fresh():
    return secrets.token_hex(10) + "@example.org"


class MultiUser(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts",clear=True))
        self.enterContext(patch.dict(os.environ, DEMO_MODE="false"))
        self.enterContext(patch.object(cfg, "facebook_config", "1234"))
        self.enterContext(patch.object(cfg, "instagram_config", "5678"))
        self.enterContext(patch.dict(cfg.credentials, {
            "facebook": ("12", "test"), "instagram": ("34", "test"),
            "linkedin": ("li", "test"), "threads": ("56", "test"),
            "youtube": ("test.apps.googleusercontent.com", "test")
        }))
        self.enterContext(patch("identity.sign_in", side_effect=lambda email, password: email))

    def user(self, email):
        c = client()
        r = c.post("/auth/login", json={"email":email,"password":"demo-password","create_workspace":True})
        self.assertEqual(r.status_code,200,r.text)
        spaces = c.get("/workspaces").json()
        self.assertEqual(len(spaces),1)
        c.params = {"workspace": spaces[0]["id"]}
        return c

    def test_shared_network(self):
        # Same source IP, different emails, separate sessions, 8 parallel workers.
        def sign_in(email):
            c=self.user(email)
            self.assertEqual(state(c)["email"], email)
            return c.params["workspace"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            ids=list(pool.map(sign_in, [fresh() for _ in range(40)]))
        self.assertEqual(len(set(ids)),40)

    def test_abuse_limit_isolated(self):
        c=client()
        body={"email":fresh(),"password":"demo-password"}
        for _ in range(15):
            self.assertTrue(c.post("/auth/login",json=body).is_success)
        self.assertEqual(c.post("/auth/login",json=body).status_code,429)
        self.user(fresh())

    def link(self,c,platform,grant,pages=("321",)):
        def respond(req):
            path=req.url.path
            if path.endswith("/me/accounts"):
                data={"data":[{"id":x,"name":"Page "+x,"access_token":"page-"+grant,"tasks":["CREATE_CONTENT"]} for x in pages]}
            elif path.endswith("/assigned_instagram_accounts"):
                data={"data":[{"id":"555","username":"studio"}]}
            elif path.endswith("/me"):
                data={"client_business_id":"1","id":"789"}
            elif path.endswith("/userinfo"):
                data={"sub":"ab","name":"Demo"}
            elif path.endswith("/channels"):
                data={"items":[{"id":"UCdemo","snippet":{"title":"Demo"}}]}
            elif path.endswith("getMe"):
                data={"ok":True,"result":{"id":12345678,"is_bot":True}}
            elif path.endswith("getChat"):
                data={"ok":True,"result":{"type":"channel","id":-10012345,"title":"Demo"}}
            elif path.endswith("getChatMember"):
                data={"ok":True,"result":{"status":"administrator","can_post_messages":True}}
            else:
                data={"access_token":grant,"expires_in":7200}
            return httpx.Response(200,json=data)
        factory=httpx.AsyncClient
        with patch("main.httpx.AsyncClient",side_effect=lambda **kw:factory(transport=httpx.MockTransport(respond),**kw)):
            if platform=="telegram":
                r=c.post("/connect/telegram",json={"token":"12345678:"+"z"*32,"channel":"@example"})
                self.assertTrue(r.is_success,r.text)
                return
            r=c.post("/connect/"+platform,json={})
            self.assertTrue(r.is_success,r.text)
            qs=parse_qs(urlsplit(r.json()["url"]).query)
            self.assertEqual(qs["redirect_uri"],[cfg.callback(platform)])
            r=c.get("/api/social/"+platform+"/callback",params={"code":"demo","state":qs["state"][0]},follow_redirects=False)
            self.assertIn("result=connected",r.headers.get("location",""),r.text)

    @patch("main.revoke_google", return_value=True)
    def test_separate_consent_all_six(self, revoke):
        a,b=self.user(fresh()),self.user(fresh())
        for c,grant in ((a,"demo-grant-a"),(b,"demo-grant-b")):
            for p in cfg.credentials:
                self.link(c,p,grant)
            snapshot=state(c)
            self.assertEqual(len(snapshot["accounts"]),6)
            self.assertNotIn("demo-grant",str(snapshot))
            self.assertEqual({x["platform"] for x in snapshot["accounts"]},set(cfg.credentials))
            with db() as con:
                rows=con.execute("select platform,token from accounts where uid=?",(c.params["workspace"],)).fetchall()
                for p,value in rows:
                    if p!="telegram":
                        self.assertEqual(unseal(value)["access_token"],grant)
        self.link(a,"facebook","renewed")
        self.assertEqual(len(state(a)["accounts"]),6)
        for entry in state(a)["accounts"]:
            url="/disconnect/"+str(entry["id"])
            self.assertFalse(b.post(url,json={}).is_success)
            self.assertTrue(a.post(url,json={}).is_success)
        self.assertEqual(len(state(b)["accounts"]),6)
        with db() as con:
            token=con.execute("select token from accounts where uid=? and platform='facebook'",(b.params["workspace"],)).fetchone()[0]
            self.assertEqual(unseal(token)["access_token"],"demo-grant-b")

    def test_partial_page_selection(self):
        c=self.user(fresh())
        self.link(c,"facebook","one")
        w=c.post("/workspaces",json={"name":"Second"}).json()["id"]
        c.params={"workspace":w}
        self.link(c,"facebook","two",("321","654"))
        snapshot=state(c)
        self.assertEqual([a["remote"] for a in snapshot["accounts"]],["654"])
        self.assertIn("Skipped 1",snapshot["notice"])
