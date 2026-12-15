import secrets
import unittest, tempfile, os, time, asyncio, io
from unittest.mock import patch, AsyncMock
from contextlib import asynccontextmanager
import httpx
from PIL import Image
from fastapi.testclient import TestClient
from fastapi import HTTPException

if not (os.environ.get("FIREBASE_PROJECT_ID", "").startswith("demo-") and os.environ.get("FIRESTORE_EMULATOR_HOST", "").startswith("127.0.0.1:")):
    raise RuntimeError("Run with python run_tests.py against a local demo emulator only.")

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    CRUX_DATA=tmp.name, DEMO_MODE="true", PUBLIC_BASE_URL="https://smdashboard-1vhv.onrender.com"
)
from main import app
from settings import db, cfg, seal
from providers import SocialProviders
import publish


class Client(TestClient):
    def sign_in(self, identity):
        with (
            patch("main.authenticate", return_value=(identity, identity)),
            patch.dict("main.attempts", clear=True),
        ):
            result = self.post(
                "/auth/login", json={"email": identity, "password": "examplepassword"}
            )
        if result.is_success:
            spaces = self.get("/workspaces").json()
            space = (
                spaces[0]
                if spaces
                else self.post("/workspaces", json={"name": "Test"}).json()
            )
            self.params = {"workspace": space["id"]}
        return result

    def post(self, url, **kw):
        if url == "/posts" and "data" in kw:
            kw["data"] = dict(kw["data"])
            kw["data"].setdefault("request_id", secrets.token_hex(18))
            kw["data"].setdefault("action", "publish")
        return super().post(url, **kw)


def client():
    return Client(app, base_url="https://smdashboard-1vhv.onrender.com", headers={"origin": "https://smdashboard-1vhv.onrender.com", "X-Crux": "1"})


def state(c):
    return c.get("/state").json()


def account(c, p):
    with db() as con:
        uid = int(c.params["workspace"])
        return con.execute(
            "insert into accounts(uid,platform,remote,name,token) values(?,?,?,?,?) returning id",
            (uid, p, secrets.token_hex(5), "testing", seal({})),
        ).fetchone()[0]


class Studio(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cfg, "ready", return_value=True))
        self.enterContext(
            patch.object(publish, "send", AsyncMock(return_value="accepted-id"))
        )
        self.c = client()
        self.login = {
            "email": self._testMethodName + "@example.com",
            "password": "my-test-password",
        }
        self.assertEqual(self.c.sign_in(self.login["email"]).status_code, 200)
        self.a = account(self.c, "facebook")

    def test_no_simulation(self):
        with patch.object(cfg, "ready", return_value=False):
            self.assertEqual(self.c.post("/connect/facebook", json={}).status_code, 400)
            self.assertEqual(
                self.c.post(
                    "/posts", data={"account": self.a, "caption": "Hi"}
                ).status_code,
                400,
            )
        self.assertFalse(state(self.c)["posts"])

    def test_duplicate(self):
        form = {
            "account": self.a,
            "caption": "Hi",
            "request_id": "a" * 32,
            "action": "draft",
        }
        self.assertTrue(self.c.post("/posts", data=form).is_success)
        self.assertTrue(self.c.post("/posts", data=form).json()["duplicate"])
        self.assertEqual(len(state(self.c)["posts"]), 1)

    def test_bad_media(self):
        file = {"file": ("bad.mp4", b"0000ftypisom")}
        self.assertEqual(
            self.c.post("/posts", data={"account": self.a}, files=file).status_code, 400
        )

    def test_uncertain(self):
        self.c.post("/posts", data={"account": self.a, "caption": "Hi"})
        with patch.object(
            publish,
            "send",
            AsyncMock(side_effect=publish.ProviderError(uncertain=True)),
        ):
            asyncio.run(publish.work("facebook"))
        j = state(self.c)["posts"][0]["jobs"][0]
        self.assertEqual(j["status"], "verify")
        self.assertEqual(
            self.c.post("/job/%s/retry" % j["id"], json={}).status_code, 400
        )

    def test_invite(self):
        self.assertEqual(
            self.c.post(
                "/auth/signup", json={**self.login, "invite": "wrong"}
            ).status_code,
            403,
        )

    def test_auth(self):
        self.enterContext(
            patch(
                "identity.sign_in", side_effect=HTTPException(403, "Invalid password")
            )
        )
        self.c.post("/auth/logout", json={})
        self.assertEqual(self.c.get("/state").status_code, 401)
        self.assertEqual(
            self.c.post(
                "/auth/login", json={**self.login, "password": "badpassword1"}
            ).status_code,
            403,
        )
        self.assertTrue(self.c.sign_in(self.login["email"]).is_success)
        self.assertEqual(
            self.c.post(
                "/connect/facebook", headers={"origin": "https://example.net"}, json={}
            ).status_code,
            403,
        )

    def test_isolation(self):
        x = client()
        x.sign_in("other@example.com")
        body = {"caption": "hello", "account": self.a, "action": "draft"}
        f = io.BytesIO()
        Image.new("RGB", (30, 30)).save(f, "PNG")
        pid = self.c.post(
            "/posts", data=body, files={"file": ("a.png", f.getvalue())}
        ).json()["id"]
        self.assertTrue(self.c.get("/preview/" + str(pid)).is_success)
        self.assertFalse(state(x)["posts"] or state(x)["accounts"])
        self.assertEqual(x.get("/preview/" + str(pid)).status_code, 404)
        self.assertEqual(x.post("/posts", data=body).status_code, 400)
        self.assertEqual(x.post("/delete/" + str(pid), json={}).status_code, 400)
        self.assertEqual(x.post("/disconnect/" + str(self.a), json={}).status_code, 400)
        self.assertEqual(x.post("/block/1", json={}).status_code, 403)
        self.assertEqual(x.post("/job/1/retry", json={}).status_code, 400)

    def test_draft(self):
        body = {"caption": "test", "account": self.a, "action": "draft"}
        pid = self.c.post("/posts", data=body).json()["id"]
        body.update(edit=pid, action="publish", due=time.time() + 100)
        self.assertTrue(self.c.post("/posts", data=body).is_success)
        self.assertFalse(asyncio.run(publish.work()))
        j = state(self.c)["posts"][0]["jobs"][0]
        self.assertTrue(self.c.post("/job/%s/cancel" % j["id"], json={}).is_success)

    def test_platforms(self):
        ig = account(self.c, "instagram")
        yt = account(self.c, "youtube")
        self.assertEqual(
            self.c.post("/posts", data={"account": ig, "caption": "bad"}).status_code,
            400,
        )
        body = {"account": [self.a, ig, yt], "title": "video", "kids": "no"}
        self.assertEqual(self.c.post("/posts", data=body).status_code, 400)
        res = self.c.post(
            "/posts",
            data=body,
            files={
                "file": (
                    "sample.mp4",
                    bytes.fromhex("0000000c")
                    + b"ftypisom"
                    + bytes.fromhex("00000008")
                    + b"moov"
                    + bytes.fromhex("00000008")
                    + b"mdat",
                )
            },
        )
        self.assertTrue(res.is_success, res.text)
        for i in range(3):
            self.assertTrue(asyncio.run(publish.work()))
        self.assertFalse(asyncio.run(publish.work()))
        jobs = state(self.c)["posts"][0]["jobs"]
        self.assertEqual([j["status"] for j in jobs], ["submitted"] * 3)
        self.assertFalse(
            self.c.post("/job/%s/retry" % jobs[0]["id"], json={}).is_success
        )

    def test_retry(self):
        self.c.post("/posts", data={"account": self.a, "caption": "hello"})
        with (
            patch.object(
                publish, "send", AsyncMock(side_effect=publish.ProviderError())
            ),
        ):
            asyncio.run(publish.work())
        job = state(self.c)["posts"][0]["jobs"][0]
        self.assertEqual(job["status"], "failed")
        self.assertTrue(self.c.post("/job/%s/retry" % job["id"], json={}).is_success)
        self.assertTrue(asyncio.run(publish.work()))

    def test_connect(self):
        self.assertNotEqual(self.a, account(self.c, "facebook"))
        self.assertTrue(self.c.post("/disconnect/" + str(self.a), json={}).is_success)
        self.assertEqual(len(state(self.c)["accounts"]), 1)


@asynccontextmanager
async def mock_delivery(source):
    yield source


class Publishing(unittest.IsolatedAsyncioTestCase):
    async def test_mock_requests(self):
        def handler(req):
            path = req.url.path
            if "/fetch/" in path:
                video = media.endswith(".mp4")
                return httpx.Response(
                    206,
                    content=b"0000ftyp" if video else bytes.fromhex("ffd8"),
                    headers={"content-type": "video/mp4" if video else "image/jpeg"},
                )
            if path.endswith("/media"):
                data = {"id": "container"}
            elif path.endswith("/container"):
                data = {"status_code": "FINISHED"}
            elif (
                path.endswith("/videos")
                and req.method == "POST"
                and req.url.host == "www.googleapis.com"
            ):
                return httpx.Response(
                    200, headers={"location": "https://www.googleapis.com/session"}
                )
            elif path.endswith("/session"):
                self.assertEqual(req.content, b"fake")
                data = {"id": "remote"}
            elif path.endswith(("/media_publish", "/videos", "/photos", "/feed")):
                data = {"id": "remote"}
            else:
                raise AssertionError(path)
            return httpx.Response(200, json=data)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            api = SocialProviders(cfg, c)
            for p, media in [
                ("youtube", "x.mp4"),
                ("facebook", "x.mp4"),
                ("facebook", ""),
                ("facebook", "x.jpg"),
                ("instagram", "x.jpg"),
                ("instagram", "x.mp4"),
            ]:
                if media:
                    (publish.folder / media).write_bytes(b"fake")
                with (
                    patch.object(
                        publish, "authorize", AsyncMock(return_value=({}, {}))
                    ),
                    patch.object(publish, "instagram_delivery_copy", mock_delivery),
                ):
                    out = await publish.send(
                        api,
                        dict(platform=p, remote="42"),
                        dict(
                            media=media,
                            title="title",
                            caption="text",
                            kids=0,
                            privacy="private",
                        ),
                    )
                    self.assertEqual(out, "remote")


class OAuth(unittest.TestCase):
    def test_bound_once(self):
        import urllib.parse

        a, b = client(), client()
        for n, x in enumerate([a, b]):
            x.sign_in(f"person{n}@test.com")
        with (
            patch.object(cfg, "ready", return_value=True),
            patch.dict(cfg.credentials, {"youtube": ("client", "secret")}),
        ):
            url = a.post("/connect/youtube", json={}).json()["url"]
            params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            self.assertIn("youtube.upload", params["scope"][0])
            path = "/api/social/youtube/callback"
            a.params = b.params = {"code": "fake", "state": params["state"][0]}
            self.assertEqual(b.get(path).status_code, 400)
            with (
                patch.object(
                    SocialProviders,
                    "exchange",
                    AsyncMock(return_value={"access_token": "privateTest123"}),
                ),
                patch.object(
                    SocialProviders,
                    "accounts",
                    AsyncMock(return_value=[{"id": "123", "name": "sample"}]),
                ),
            ):
                self.assertEqual(a.get(path, follow_redirects=False).status_code, 307)
                self.assertEqual(a.get(path).status_code, 400)
            for browser in (a, b):
                browser.params = {
                    "workspace": browser.get("/workspaces").json()[0]["id"]
                }
            self.assertFalse(state(b)["accounts"])
            self.assertEqual(state(a)["accounts"][0]["remote"], "123")
            self.assertNotIn("privateTest123", str(state(a)))
            with db() as c:
                self.assertNotIn(
                    b"privateTest123",
                    c.execute(
                        "select token from accounts where remote='123'"
                    ).fetchone()[0],
                )

    def test_moderation(self):
        a, b = client(), client()
        for n, x in enumerate([a, b]):
            x.sign_in(f"admin{n}@test.com")
        with db() as c:
            c.execute("update users set admin=1 where email='admin0@test.com'")
        uid = next(
            u["id"] for u in state(a)["users"] if u["email"] == "admin1@test.com"
        )
        self.assertTrue(a.post("/block/" + str(uid), json={}).is_success)
        self.assertEqual(b.get("/state").status_code, 401)


class MetaFlow(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(cfg, "ready", return_value=True))
        self.enterContext(
            patch.dict(
                cfg.credentials,
                {"facebook": ("12", "secret"), "instagram": ("34", "secret")},
            )
        )
        self.enterContext(patch.object(cfg, "instagram_config", "987"))
        self.enterContext(patch.object(publish, "origin", "https://studio.example.org"))

    def account(self, p):
        return dict(
            id=999,
            uid=999,
            platform=p,
            remote="876",
            token=seal(dict(access_token="grant", expires_at=None, config_id="987")),
        )

    async def test_fb_page_token(self):
        def route(r):
            if r.url.path.endswith("/me/accounts"):
                self.assertEqual(r.headers["authorization"], "Bearer grant")
                self.assertIn("access_token", r.url.params["fields"])
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            dict(
                                id="876",
                                name="Test",
                                access_token="page-secret",
                                tasks=["CREATE_CONTENT"],
                            )
                        ]
                    },
                )
            self.assertTrue(r.url.path.endswith("/876/feed"))
            self.assertEqual(r.headers["authorization"], "Bearer page-secret")
            self.assertIn(b"message=hello", r.content)
            self.assertNotIn(b"page-secret", r.content)
            return httpx.Response(200, json={"id": "876_123"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
            result = await publish.send(
                SocialProviders(cfg, client),
                self.account("facebook"),
                dict(media="", caption="hello"),
            )
            self.assertEqual(result, "876_123")

    async def test_instagram_pipeline(self):
        from urllib.parse import parse_qs

        def route(r):
            calls.append(
                r.url.path.split("/")[-1] if "/fetch/" not in r.url.path else "fetch"
            )
            if calls[-1] == "assigned_instagram_accounts":
                return httpx.Response(
                    200, json={"data": [dict(id="876", username="account")]}
                )
            if calls[-1] == "fetch":
                self.assertNotIn("authorization", r.headers)
                return httpx.Response(
                    206,
                    content=bytes.fromhex("ffd8ff"),
                    headers={"content-type": "image/jpeg"},
                )
            if calls[-1] == "media":
                self.assertTrue(
                    parse_qs(r.content.decode())["image_url"][0].startswith(
                        "https://studio.example.org/fetch/"
                    )
                )
                return httpx.Response(200, json={"id": "456"})
            if calls[-1] == "456":
                return httpx.Response(200, json={"status_code": "FINISHED"})
            self.assertEqual(calls[-1], "media_publish")
            self.assertIn(b"creation_id=456", r.content)
            return httpx.Response(200, json={"id": "543"})

        calls = []
        Image.new("RGB", (400, 1000), "blue").save(publish.folder / "photo.jpg")
        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
            result = await publish.send(
                SocialProviders(cfg, client),
                self.account("instagram"),
                dict(media="photo.jpg", caption="hello"),
            )
            self.assertEqual(result, "543")
            self.assertEqual(
                calls,
                [
                    "assigned_instagram_accounts",
                    "fetch",
                    "media",
                    "456",
                    "media_publish",
                ],
            )

    async def test_no_media_login_page(self):
        def route(r):
            self.assertEqual(r.method, "GET")
            return httpx.Response(200, text="login required")

        self.enterContext(
            patch.object(publish, "instagram_delivery_copy", mock_delivery)
        )
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(route)) as client,
            AsyncMockContext(),
        ):
            with self.assertRaisesRegex(publish.ProviderError, "media URL failed"):
                await publish.send(
                    SocialProviders(cfg, client),
                    self.account("instagram"),
                    dict(media="photo.jpg", caption="hello"),
                )

    async def test_safe_errors(self):
        for code, fragment in (
            (190, "expired"),
            (200, "Access denied"),
            (4, "Rate limit"),
            (100, "Invalid parameter"),
        ):

            def route(r):
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "code": code,
                            "message": "sensitive text containing token",
                        }
                    },
                )

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(route)
            ) as client:
                with self.assertRaises(publish.ProviderError) as caught:
                    await SocialProviders(cfg, client).request(
                        "POST", "https://graph.facebook.com/test"
                    )
                self.assertIn(fragment, str(caught.exception))
                self.assertNotIn("sensitive", str(caught.exception))

    async def test_timeout_no_retry(self):
        def route(r):
            raise httpx.ReadTimeout("sensitive url")

        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as client:
            with self.assertRaises(publish.ProviderError) as caught:
                await SocialProviders(cfg, client).request(
                    "POST", "https://graph.facebook.com/test"
                )
            self.assertTrue(caught.exception.uncertain)
            self.assertNotIn("sensitive", str(caught.exception))


class AsyncMockContext:
    async def __aenter__(self):
        self.p = patch.object(publish, "authorize", AsyncMock(return_value=({}, {})))
        self.p.start()

    async def __aexit__(self, *_):
        self.p.stop()


class StoreChecks(unittest.TestCase):
    def test_wide_image_stores_for_all_destinations(self):
        from main import store

        with io.BytesIO() as buffer:
            Image.new("RGB", (1910, 700), "white").save(buffer, "PNG")
            filename = store(buffer.getvalue())

        with Image.open(publish.folder / filename) as result:
            self.assertEqual(result.size, (1910, 700))

    def test_one_worker(self):
        from single_server import exclusive_worker

        with exclusive_worker(), self.assertRaises(RuntimeError), exclusive_worker():
            pass

    def test_local_block(self):
        self.assertFalse(cfg.ready("facebook"))
        self.assertFalse(cfg.ready("instagram"))
        self.assertFalse(cfg.ready("youtube"))

    def test_fetch_range(self):
        name = "e" * 44 + ".jpg"
        (publish.folder / name).write_bytes(bytes.fromhex("ffd8ff00"))
        link = "/fetch/" + publish.vault.encrypt(name.encode()).decode()
        response = client().get(link, headers={"Range": "bytes=0-1"})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, bytes.fromhex("ffd8"))
        self.assertEqual(client().get("/fetch/invalid").status_code, 404)
