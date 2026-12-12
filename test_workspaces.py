import hashlib
import secrets
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
from test_studio import client, account, state, cfg, db
from main import add
from fastapi import HTTPException
from identity import verify_phone


class Workspaces(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts", clear=True))
        self.c = client()
        self.phone = "+91" + str(secrets.randbelow(10**10)).zfill(10)
        self.proof = {"token": secrets.token_hex(20), "accepted": True}

    def login(self):
        with patch("main.verify_phone", return_value=(self.phone, self.phone)):
            return self.c.post("/auth/firebase", json=self.proof)

    def test_gate_and_replay(self):
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.login().status_code, 403)
        self.assertEqual(self.c.get("/workspaces").json(), [])
        self.assertEqual(self.c.post("/connect/facebook", json={}).status_code, 403)
        self.assertEqual(self.c.get("/state").status_code, 403)
        self.assertEqual(
            self.c.post("/workspaces", json={"name": " "}).status_code, 400
        )

    def test_cross_workspace(self):
        self.c.sign_in(self.phone)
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
        other.sign_in(self.phone + "1")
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
                "insert into users(email,password) values(?,?)",
                ("old@test.com", salt + ":" + hashed.hex()),
            ).lastrowid
            c.execute(
                "insert into workspaces(owner,name) values(?,?)", (uid, "Old brand")
            )
        self.proof.update(email="old@test.com", password="wrong")
        self.assertEqual(self.login().status_code, 403)
        self.proof.update(password=password)
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.c.get("/workspaces").json()[0]["name"], "Old brand")

    def test_identity_rejects_non_phone(self):
        with (
            patch("identity.web_config", return_value={"projectId": "studio"}),
            patch("identity.get_app"),
            patch(
                "identity.auth.verify_id_token",
                return_value={"firebase": {"sign_in_provider": "password"}},
            ),
        ):
            with self.assertRaises(HTTPException):
                verify_phone("fake")

    def test_callback_workspace(self):
        self.c.sign_in(self.phone)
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
