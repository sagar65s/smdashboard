"""Offline checks for the public policy and Google consent withdrawal."""
import secrets
import unittest
from unittest.mock import patch
import httpx
from test_studio import client, db, account, seal
from google_access import REVOKE_URL, revoke_google


class GoogleAccess(unittest.IsolatedAsyncioTestCase):
    async def test_post_refresh_token_in_body(self):
        with patch("httpx.AsyncClient.post", return_value=httpx.Response(200)) as post:
            self.assertTrue(await revoke_google(seal({"access_token":"a","refresh_token":"r"})))
            post.assert_awaited_once_with(REVOKE_URL, data={"token":"r"})

    async def test_access_token_and_non_success(self):
        with patch("httpx.AsyncClient.post", return_value=httpx.Response(400)) as post:
            self.assertFalse(await revoke_google(seal({"access_token":"a"})))
            post.assert_awaited_once_with(REVOKE_URL, data={"token":"a"})

    async def test_missing_token(self):
        with patch("httpx.AsyncClient.post") as post:
            self.assertFalse(await revoke_google(seal({})))
            self.assertFalse(await revoke_google(b"broken"))
            post.assert_not_called()


class Withdrawal(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts", clear=True))
        self.email = secrets.token_hex(10) + "@example.org"
        self.c = client()
        self.c.sign_in(self.email)
        self.wid = self.c.params["workspace"]
        self.aid = account(self.c, "youtube")
        self.url = f"/disconnect/{self.aid}"
        self.blob = seal({"refresh_token":"private-grant"})
        with db() as c:
            c.execute("update accounts set token=? where id=?", (self.blob,self.aid))
            pid = c.execute("insert into posts(uid) values(?) returning id", (self.wid,)).fetchone()[0]
            c.execute("""insert into jobs(post,account,platform,status,name,remote,metrics)
                         values(?,?,'youtube','queued','original','video-id','stats')""", (pid,self.aid))

    def test_cross_user_blocked(self):
        other = client()
        other.sign_in("other"+self.email)
        with patch("main.revoke_google") as revoke:
            self.assertFalse(other.post(self.url,json={}).is_success)
            revoke.assert_not_awaited()

    def test_timeout_local_cleanup_and_manual_fallback(self):
        with patch("httpx.AsyncClient.post", side_effect=httpx.ReadTimeout("network")):
            response = self.c.post(self.url,json={})
        self.assertIn("myaccount.google.com", response.json()["warning"])
        self.assertNotIn("private-grant", response.text)
        with db() as c:
            self.assertIsNone(c.execute("select 1 from accounts where id=?", (self.aid,)).fetchone())
            job = c.execute("select status,remote,metrics,name from jobs where account=?", (self.aid,)).fetchone()
            self.assertEqual(tuple(job), ("cancelled",None,"{}","Disconnected YouTube channel"))

    def test_active_upload_preserved(self):
        with db() as c:
            c.execute("update jobs set status='sending' where account=?", (self.aid,))
        with patch("main.revoke_google") as revoke:
            self.assertEqual(self.c.post(self.url,json={}).status_code,400)
            revoke.assert_not_awaited()
        with db() as c:
            c.execute("update jobs set status='cancelled' where account=?", (self.aid,))

    def test_workspace_removal(self):
        with patch("main.sign_in",return_value=self.email), patch("main.revoke_google",return_value=True) as revoke:
            r = self.c.post(f"/workspaces/{self.wid}/delete", json={"name":"Test","password":"demo-password"})
            self.assertEqual(r.json(),{"deleted":True})
            revoke.assert_awaited_once_with(self.blob)


class Privacy(unittest.TestCase):
    def test_public_policy_and_navigation(self):
        c = client()
        with patch("main.db",side_effect=AssertionError), patch.dict("os.environ",SUPPORT_EMAIL="support@example.org"):
            self.assertIn('href="/privacy"',c.get("/").text)
            response = c.get("/privacy")
            self.assertEqual(response.status_code,200)
            for s in ("sharing and disclosure","Firestore","Fernet","HTTPS","myaccount.google.com/permissions","support@example.org","/delete-data"):
                self.assertIn(s,response.text)
            self.assertEqual(c.get("/delete-data").status_code,200)
