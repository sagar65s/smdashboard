"""Exercise all three callbacks with representative provider responses."""

from urllib.parse import parse_qs, urlsplit
from unittest import TestCase
from unittest.mock import patch

import httpx

from test_studio import client, state
from settings import cfg
from providers import YOUTUBE_SCOPES


class Connections(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("main.attempts", clear=True))
        self.browser = client()
        result = self.browser.sign_in(self._testMethodName + "@oauth.test")
        self.assertTrue(result.is_success)
        self.enterContext(patch.object(cfg, "ready", return_value=True))
        self.enterContext(patch.object(cfg, "facebook_config", "20"))
        self.enterContext(patch.object(cfg, "instagram_config", "30"))
        self.enterContext(
            patch.dict(
                cfg.credentials,
                {
                    "facebook": ("2", "private-metasecret"),
                    "instagram": ("3", "private-instasecret"),
                    "youtube": ("mock.apps.googleusercontent.com", "private-google"),
                },
            )
        )

    def connect(self, platform, handler, **kwargs):
        response = self.browser.post(f"/connect/{platform}", json={})
        self.assertTrue(response.is_success)
        query = parse_qs(urlsplit(response.json()["url"]).query)
        self.assertEqual(query["client_id"], [cfg.credentials[platform][0]])
        self.assertEqual(query["redirect_uri"], [cfg.callback(platform)])
        if platform == "youtube":
            self.assertIn("select_account", query["prompt"][0])
            self.assertEqual(query["code_challenge_method"], ["S256"])
        else:
            self.assertEqual(query["config_id"], [getattr(cfg, platform + "_config")])
        factory = httpx.AsyncClient

        def mock_client(**options):
            return factory(transport=httpx.MockTransport(handler), **options)

        with patch("main.httpx.AsyncClient", side_effect=mock_client):
            return self.browser.get(
                f"/api/social/{platform}/callback",
                params={"state": query["state"][0], **(kwargs or {"code": "abc"})},
                follow_redirects=False,
            )

    def test_youtube_success(self):
        def route(req):
            if req.url.host == "oauth2.googleapis.com":
                body = parse_qs(req.content.decode())
                self.assertEqual(body["client_secret"], ["private-google"])
                self.assertTrue(body["code_verifier"][0])
                return httpx.Response(
                    200,
                    json={"access_token": "grant", "scope": " ".join(YOUTUBE_SCOPES)},
                )
            self.assertEqual(req.url.params.get("mine"), "true")
            self.assertEqual(req.headers["authorization"], "Bearer grant")
            return httpx.Response(
                200,
                json={"items": [{"id": "UC123", "snippet": {"title": "My Channel"}}]},
            )

        result = self.connect("youtube", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=connected")
        self.assertEqual(state(self.browser)["accounts"][0]["name"], "My Channel")

    def test_instagram_success(self):
        def route(req):
            if req.url.path.endswith("/oauth/access_token"):
                self.assertEqual(req.url.params["client_id"], "3")
                return httpx.Response(200, json={"access_token": "ig-grant"})
            self.assertEqual(req.headers["authorization"], "Bearer ig-grant")
            if req.url.path.endswith("/me"):
                return httpx.Response(200, json={"client_business_id": "biz"})
            self.assertTrue(req.url.path.endswith("/me/assigned_instagram_accounts"))
            return httpx.Response(
                200, json={"data": [{"id": "102", "username": "studio"}]}
            )

        result = self.connect("instagram", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=connected")
        self.assertEqual(state(self.browser)["accounts"][0]["remote"], "102")

    def test_facebook_success(self):
        def route(req):
            if req.url.path.endswith("/oauth/access_token"):
                return httpx.Response(200, json={"access_token": "fb-grant"})
            self.assertTrue(req.url.path.endswith("/me/accounts"))
            self.assertEqual(req.headers["authorization"], "Bearer fb-grant")
            return httpx.Response(
                200,
                json={"data": [{"id": "103", "name": "Page", "access_token": "page"}]},
            )

        result = self.connect("facebook", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=connected")
        self.assertEqual(state(self.browser)["accounts"][0]["name"], "Page")

    def test_youtube_invalid_client(self):
        def route(req):
            return httpx.Response(
                401,
                json={"error": "invalid_client", "error_description": "hidden-secret"},
            )

        result = self.connect("youtube", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=failed")
        data = state(self.browser)
        self.assertIn("Google token exchange", data["notice"])
        self.assertIn("invalid_client", data["notice"])
        self.assertNotIn("hidden-secret", str(data))
        self.assertNotIn("private-google", str(data))
        self.assertFalse(data["accounts"])

    def test_youtube_partial_grant(self):
        def route(req):
            self.assertEqual(req.url.host, "oauth2.googleapis.com")
            return httpx.Response(
                200, json={"access_token": "grant", "scope": YOUTUBE_SCOPES[0]}
            )

        result = self.connect("youtube", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=failed")
        self.assertIn("video upload", state(self.browser)["notice"])

    def test_meta_denied(self):
        def route(req):
            self.fail("A declined callback must not contact Meta.")

        result = self.connect(
            "instagram", route, error="access_denied", error_description="hidden-secret"
        )
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=failed")
        data = state(self.browser)
        self.assertIn("declined or blocked", data["notice"])
        self.assertNotIn("hidden-secret", str(data))

    def test_facebook_no_pages(self):
        def route(req):
            if req.url.path.endswith("/oauth/access_token"):
                return httpx.Response(200, json={"access_token": "fb-grant"})
            return httpx.Response(200, json={"data": []})

        result = self.connect("facebook", route)
        self.assertEqual(result.headers["location"].split("&")[0], "/?result=empty")
        self.assertIn("No Facebook Pages", state(self.browser)["notice"])
