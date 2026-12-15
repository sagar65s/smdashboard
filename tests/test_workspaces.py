import hashlib
import secrets
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
from test_studio import client, account, state, cfg, db
from main import add
from fastapi import HTTPException
from identity import sign_in


class Workspaces(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts", clear=True))
        self.c = client()
        self.email = secrets.token_hex(10) + "@example.org"
        self.body = {
            "email": self.email,
            "password": "secure sample password",
            "accepted": True,
        }
        self.mock_uid=secrets.token_hex(12)
    def request_link(self):
        with patch("identity.credentials",return_value=("dummy",{"email_verified":False})),patch("identity.request",return_value={}):
            response = self.c.post("/auth/register",json=self.body)
            self.assertTrue(response.is_success,response.text)
    def verified_login(self):
        with patch("identity.sign_in",return_value=self.mock_uid):
            return self.c.post("/auth/login", json=self.body)
    def test_gate_and_replay(self):
        self.request_link()
        self.assertEqual(self.c.get("/workspaces").status_code,401)
        self.assertEqual(self.c.post("/auth/verify",json=self.body).status_code,403)
        self.assertEqual(self.verified_login().status_code,200)
        self.assertEqual(self.c.get("/workspaces").json(), [])
        self.assertEqual(self.c.post("/connect/facebook", json={}).status_code, 403)
        self.assertEqual(self.c.get("/state").status_code, 403)
        self.assertEqual(
            self.c.post("/workspaces", json={"name": " "}).status_code, 400
        )

    def test_cross_workspace(self):
        self.c.sign_in(self.email)
        first = int(self.c.params["workspace"])
        aid = account(self.c, "facebook")
        post = self.c.post(
            "/posts", data={"account": aid, "caption": "private", "action": "draft"}
        ).json()["id"]
        second = self.c.post("/workspaces", json={"name": "Brand B"}).json()["id"]
        self.c.params = {"workspace": second}
        self.assertFalse(state(self.c)["accounts"] or state(self.c)["posts"])
        for url in [f"/disconnect/{aid}", f"/delete/{post}", f"/check/{aid}"]:
            self.assertFalse(self.c.post(url, json={}).is_success)
        with patch.object(cfg, "ready", return_value=True):
            self.assertFalse(
                self.c.post(
                    "/posts", data={"account": aid, "caption": "bad"}
                ).is_success
            )
        with db() as c:
            remote = c.execute(
                "select remote from accounts where id=?", (aid,)
            ).fetchone()[0]
            with self.assertRaises(HTTPException):
                add(c, second, "facebook", remote, "duplicate", {})
        other = client()
        other.sign_in(self.email + "1")
        other.params = {"workspace": first}
        self.assertEqual(other.get("/state").status_code, 403)
        self.c.params = {"workspace": first}
        self.assertEqual(state(self.c)["posts"][0]["caption"], "private")

    def test_previous_login(self):
        salt = secrets.token_hex(16)
        password = "previous password"
        hashed = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=32768,
            r=8,
            p=1,
            maxmem=67108864,
        )
        with db() as c:
            uid = c.execute(
                "insert into users(email,password) values(?,?) returning id",
                ("old@test.com", salt + ":" + hashed.hex()),
            ).fetchone()[0]
            c.execute(
                "insert into workspaces(owner,name) values(?,?)", (uid, "Old brand")
            )
        self.body.update(email="old@test.com", password="wrong")
        self.assertEqual(
            self.c.post("/auth/register", json=self.body).status_code, 403
        )
        self.body["password"] = password
        self.request_link()
        self.assertEqual(self.verified_login().status_code, 200)
        self.assertEqual(self.c.get("/workspaces").json()[0]["name"], "Old brand")

    def test_unverified_login(self):
        with (
            patch("identity.firebase"),
            patch("identity.httpx.post"),
            patch.dict("os.environ", FIREBASE_API_KEY="fake"),
            patch(
                "identity.auth.verify_id_token",
                return_value={"email": self.email, "email_verified": False},
            ),
        ):
            with self.assertRaises(HTTPException):
                sign_in(self.email, "password123")

    def test_callback_workspace(self):
        self.c.sign_in(self.email)
        first = int(self.c.params["workspace"])
        second = self.c.post("/workspaces", json={"name": "Another"}).json()["id"]
        with (
            patch.object(cfg, "ready", return_value=True),
            patch("main.SocialProviders.exchange", return_value={}),
            patch(
                "main.SocialProviders.accounts",
                return_value=[{"name": "Sample", "id": "ws-channel"}],
            ),
        ):
            start = self.c.post("/connect/youtube", json={}).json()
            nonce = parse_qs(urlsplit(start["url"]).query)["state"][0]
            self.c.params = {"workspace": second}
            result = self.c.get(
                "/api/social/youtube/callback",
                params={"state": nonce, "code": "example"},
                follow_redirects=False,
            )
            self.assertEqual(
                result.headers["location"], f"/?result=connected&workspace={first}"
            )
            self.assertFalse(state(self.c)["accounts"])
            self.c.params = {"workspace": first}
            self.assertEqual(state(self.c)["accounts"][0]["remote"], "ws-channel")
