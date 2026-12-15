import hashlib
import hmac
import time
from urllib.parse import urlencode

import httpx

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YOUTUBE_SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
)


class ProviderError(Exception):
    def __init__(self, invalid=False, message="", uncertain=False):
        self.invalid = invalid
        self.uncertain = uncertain
        super().__init__(
            message
            or (
                "Authorization expired. Connect again."
                if invalid
                else "Unexpected platform reply. Check account access and configuration."
            )
        )


def failure(response, result):
    e = result.get("error") or {}
    code = e.get("code") if isinstance(e, dict) else None
    sub = e.get("error_subcode") if isinstance(e, dict) else None
    invalid = response.status_code == 401 or code in (102, 190) or e == "invalid_grant"
    details = f"HTTP {response.status_code}"
    if isinstance(code, int):
        details += f" / code {code}"
    if isinstance(sub, int):
        details += f" / subcode {sub}"
    if invalid:
        hint = "Authorization invalid or expired. Connect again."
    elif response.status_code == 429 or code in (4, 17, 32, 613):
        hint = "Rate limit reached. Wait before retrying."
    elif code in (10, 200, 294) or response.status_code == 403:
        hint = "Access denied. Check publishing permissions, app review, account role and quota."
    elif code in (9004, 36003, 2207009) or sub in (2207009, 2207052):
        hint = "Media unavailable. Check HTTPS access, format, dimensions and duration."
    elif code == 100:
        hint = "Invalid parameter or object. Check media, callback URL and account ID."
    elif response.status_code >= 500:
        hint = "Platform service temporarily unavailable."
    else:
        hint = "Platform rejected the request. Check app settings, account and media."
    return ProviderError(invalid, details + " · " + hint, response.status_code >= 500)


class SocialProviders:
    def __init__(self, settings, client):
        self.settings = settings
        self.client = client
        self.facebook = f"https://graph.facebook.com/{settings.graph_version}"
        self.instagram = f"https://graph.instagram.com/{settings.graph_version}"

    def authorization(self, platform, state, challenge):
        client_id, _ = self.settings.oauth_credentials(platform)
        args = {
            "client_id": client_id,
            "redirect_uri": self.settings.callback(platform),
            "response_type": "code",
            "state": state,
        }
        if platform == "linkedin":
            url = "https://www.linkedin.com/oauth/v2/authorization"
            args.update(scope="openid profile w_member_social")
        elif platform == "threads":
            url = "https://threads.com/oauth/authorize"
            args.update(scope="threads_basic,threads_content_publish")
        elif platform == "telegram":
            raise ProviderError(message="Use the channel connection form.")
        elif platform == "facebook":
            url = f"https://www.facebook.com/{self.settings.graph_version}/dialog/oauth"
            args.update(
                config_id=self.settings.facebook_config,
                override_default_response_type="true",
            )
        elif platform == "instagram" and self.settings.instagram_config:
            url = "https://www.facebook.com/dialog/oauth"
            args.update(
                config_id=self.settings.instagram_config,
                prompt="login",
                override_default_response_type="true",
            )
        elif platform == "instagram":
            url = "https://www.instagram.com/oauth/authorize"
            args.update(scope="instagram_business_basic", enable_fb_login="0")
        else:
            url = "https://accounts.google.com/o/oauth2/v2/auth"
            args.update(
                scope=" ".join(YOUTUBE_SCOPES),
                access_type="offline",
                prompt="select_account consent",
                code_challenge=challenge,
                code_challenge_method="S256",
            )
        return f"{url}?{urlencode(args)}"

    async def request(self, method, url, **kwargs):
        try:
            response = await self.client.request(method, url, **kwargs)
            result = response.json()
        except httpx.TimeoutException as exc:
            raise ProviderError(
                message="Network timeout. Check the destination before retrying.",
                uncertain=method != "GET",
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(
                message="Network or response error. Check the provider before retrying.",
                uncertain=method != "GET",
            ) from exc
        if not isinstance(result, dict):
            raise ProviderError(uncertain=method != "GET")
        if result.get("error") or not response.is_success:
            error = failure(response, result)
            if url == GOOGLE_TOKEN_URL:
                reason = result.get("error")
                if reason == "invalid_client" or response.status_code == 401:
                    hint = (
                        "Google rejected the OAuth client credentials. In Studio/.env, "
                        "use the Client ID and an active Client Secret from the same "
                        "Google Web application client."
                    )
                    if reason == "invalid_client":
                        hint = "invalid_client. " + hint
                    details = f"HTTP {response.status_code} · {hint}"
                elif reason == "invalid_grant":
                    details = (
                        f"HTTP {response.status_code} · invalid_grant. "
                        "Open Cruxhub at the current HTTPS address and start a fresh "
                        "Connect YouTube attempt. Check that the exact callback URL "
                        "is saved on the Google OAuth client."
                    )
                else:
                    details = str(error)
                raise ProviderError(
                    invalid=error.invalid,
                    message="Google token exchange · " + details,
                    uncertain=error.uncertain,
                )
            if url == f"{self.facebook}/oauth/access_token":
                meta_error = result.get("error")
                code = meta_error.get("code") if isinstance(meta_error, dict) else None
                hint = {
                    101: (
                        "Compare the App ID and App Secret with App settings > Basic on the "
                        "same Meta app that owns the selected login configuration."
                    ),
                    191: (
                        "Register the exact current HTTPS callback URL on this Meta app "
                        "and start a new connection from the dashboard."
                    ),
                }.get(code)
                details = (
                    f"HTTP {response.status_code} / code {code} · {hint}"
                    if hint
                    else str(error)
                )
                raise ProviderError(
                    invalid=error.invalid,
                    message="Meta token exchange · " + details,
                    uncertain=error.uncertain,
                )
            if url == YOUTUBE_CHANNELS_URL:
                hint = {
                    401: (
                        "Google did not accept the granted access token. Start a fresh "
                        "Connect YouTube attempt and grant access to the intended channel."
                    ),
                    403: (
                        "Check that YouTube Data API v3 is enabled in the OAuth client's "
                        "project, and that the requested YouTube permissions were granted."
                    ),
                }.get(response.status_code)
                details = (
                    f"HTTP {response.status_code} · {hint}" if hint else str(error)
                )
                raise ProviderError(
                    invalid=error.invalid,
                    message="YouTube channel lookup · " + details,
                    uncertain=error.uncertain,
                )
            raise error
        return result

    @staticmethod
    def token(data, previous=None):
        value = data.get("access_token")
        if not isinstance(value, str) or not value:
            raise ProviderError()
        previous = previous or {}
        expires_in = data.get("expires_in")
        return {
            "access_token": value,
            "refresh_token": data.get("refresh_token") or previous.get("refresh_token"),
            "expires_at": int(time.time()) + expires_in
            if isinstance(expires_in, int) and expires_in > 0
            else None,
        }

    async def exchange(self, platform, code, verifier):
        client_id, secret = self.settings.oauth_credentials(platform)
        data = {
            "client_id": client_id,
            "client_secret": secret,
            "redirect_uri": self.settings.callback(platform),
            "code": code,
        }
        if platform == "linkedin":
            data["grant_type"] = "authorization_code"
            return self.token(
                await self.request(
                    "POST", "https://www.linkedin.com/oauth/v2/accessToken", data=data
                )
            )
        if platform == "threads":
            data["grant_type"] = "authorization_code"
            short = self.token(
                await self.request(
                    "POST", "https://graph.threads.net/oauth/access_token", data=data
                )
            )
            long = await self.request(
                "GET",
                "https://graph.threads.net/access_token",
                params={
                    "grant_type": "th_exchange_token",
                    "client_secret": secret,
                    "access_token": short["access_token"],
                },
            )
            return self.token(long)
        if platform == "facebook":
            short = await self.request(
                "GET", f"{self.facebook}/oauth/access_token", params=data
            )
            data = await self.request(
                "GET",
                f"{self.facebook}/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": client_id,
                    "client_secret": secret,
                    "fb_exchange_token": self.token(short)["access_token"],
                },
            )
        elif platform == "instagram" and self.settings.instagram_config:
            data = await self.request(
                "GET", f"{self.facebook}/oauth/access_token", params=data
            )
            token = self.token(data)
            result = await self.request(
                "GET",
                f"{self.facebook}/me",
                params={
                    "fields": "client_business_id",
                    "appsecret_proof": self.app_secret_proof(platform, token),
                },
                headers={"Authorization": f"Bearer {token['access_token']}"},
            )
            business_id = result.get("client_business_id")
            if not business_id:
                raise ProviderError(
                    message="No business ID. Check Unified Login system user configuration and portfolio."
                )
            return {
                **token,
                "config_id": self.settings.instagram_config,
                "client_business_id": str(business_id),
            }
        elif platform == "instagram":
            form = {**data, "grant_type": "authorization_code"}
            short = await self.request(
                "POST",
                "https://api.instagram.com/oauth/access_token",
                files={key: (None, value) for key, value in form.items()},
            )
            if isinstance(short.get("data"), list) and short["data"]:
                short = short["data"][0]
            data = await self.request(
                "GET",
                "https://graph.instagram.com/access_token",
                params={
                    "grant_type": "ig_exchange_token",
                    "client_secret": secret,
                    "access_token": self.token(short)["access_token"],
                },
            )
        else:
            data = await self.request(
                "POST",
                GOOGLE_TOKEN_URL,
                data={
                    **data,
                    "grant_type": "authorization_code",
                    "code_verifier": verifier,
                },
            )
        if platform == "youtube":
            scope = data.get("scope")
            if isinstance(scope, str) and not set(YOUTUBE_SCOPES).issubset(
                scope.split()
            ):
                raise ProviderError(
                    message=(
                        "Google returned only some requested YouTube permissions. "
                        "Connect again and grant both channel access and video upload."
                    )
                )
        return self.token(data)

    def app_secret_proof(self, platform, token):
        _, secret = self.settings.oauth_credentials(platform)
        return hmac.new(
            secret.encode(), token["access_token"].encode(), hashlib.sha256
        ).hexdigest()

    async def accounts(self, platform, token):
        access_token = token["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}
        if platform == "telegram":
            from channels import telegram_channel

            return [await telegram_channel(self.client, access_token, token["channel"])]
        if platform in ("linkedin", "threads"):
            if platform == "linkedin":
                profile = await self.request(
                    "GET", "https://api.linkedin.com/v2/userinfo", headers=headers
                )
                rid, name = (
                    profile.get("sub"),
                    profile.get("name") or profile.get("given_name"),
                )
            else:
                profile = await self.request(
                    "GET",
                    "https://graph.threads.net/v1.0/me",
                    params={"fields": "id,username"},
                    headers=headers,
                )
                rid = profile.get("id")
                name = "@" + str(profile.get("username") or rid)
            if not rid:
                raise ProviderError(
                    message="Profile unavailable. Check profile permission and reconnect."
                )
            return [{"id": str(rid), "name": str(name or rid)}]
        if platform == "instagram" and not token.get("config_id"):
            result = await self.request(
                "GET",
                f"{self.instagram}/me",
                params={"fields": "user_id,username"},
                headers=headers,
            )
            account_id = result.get("user_id") or result.get("id")
            username = result.get("username")
            return (
                [{"id": str(account_id), "name": f"@{username}"}]
                if account_id and username
                else []
            )

        accounts = []
        cursors = set()
        cursor = None
        while True:
            if platform in ("facebook", "instagram"):
                instagram = platform == "instagram"
                edge = "assigned_instagram_accounts" if instagram else "accounts"
                name_field = "username" if instagram else "name"
                params = {
                    "fields": f"id,{name_field}"
                    + ("" if instagram else ",access_token,tasks"),
                    "limit": 100,
                    "appsecret_proof": self.app_secret_proof(platform, token),
                }
                if cursor:
                    params["after"] = cursor
                result = await self.request(
                    "GET", f"{self.facebook}/me/{edge}", params=params, headers=headers
                )
                prefix = "@" if instagram else ""
                accounts += [
                    {
                        "id": str(item["id"]),
                        "name": prefix + item[name_field],
                        "page": item.get("access_token"),
                        "tasks": item.get("tasks"),
                    }
                    for item in result.get("data", [])
                    if item.get("id") and item.get(name_field)
                ]
                paging = result.get("paging", {})
                cursor = (
                    paging.get("cursors", {}).get("after")
                    if paging.get("next")
                    else None
                )
            else:
                params = {"part": "snippet", "mine": "true", "maxResults": 50}
                if cursor:
                    params["pageToken"] = cursor
                result = await self.request(
                    "GET",
                    YOUTUBE_CHANNELS_URL,
                    params=params,
                    headers=headers,
                )
                accounts += [
                    {"id": str(x["id"]), "name": x["snippet"]["title"]}
                    for x in result.get("items", [])
                    if x.get("id") and x.get("snippet", {}).get("title")
                ]
                cursor = result.get("nextPageToken")
            if not cursor:
                return list({item["id"]: item for item in accounts}.values())
            if cursor in cursors or len(cursors) >= 100:
                raise ProviderError()
            cursors.add(cursor)

    async def refresh_if_needed(self, platform, token):
        now = int(time.time())
        expiry = token["expires_at"]
        if (
            platform == "instagram"
            and token.get("config_id", "") != self.settings.instagram_config
        ):
            raise ProviderError(invalid=True)
        if expiry is None:
            return token
        if (
            platform == "instagram"
            and not token.get("config_id")
            and now < expiry <= now + 7 * 86_400
        ):
            data = await self.request(
                "GET",
                "https://graph.instagram.com/refresh_access_token",
                params={
                    "grant_type": "ig_refresh_token",
                    "access_token": token["access_token"],
                },
            )
            return self.token(data)
        if platform == "threads" and now < expiry <= now + 7 * 86400:
            return self.token(
                await self.request(
                    "GET",
                    "https://graph.threads.net/refresh_access_token",
                    params={
                        "grant_type": "th_refresh_token",
                        "access_token": token["access_token"],
                    },
                )
            )
        if (
            platform == "linkedin"
            and token.get("refresh_token")
            and now < expiry <= now + 86400
        ):
            cid, secret = self.settings.oauth_credentials(platform)
            return self.token(
                await self.request(
                    "POST",
                    "https://www.linkedin.com/oauth/v2/accessToken",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": token["refresh_token"],
                        "client_id": cid,
                        "client_secret": secret,
                    },
                ),
                token,
            )
        if expiry > now + 120:
            return token
        if platform == "youtube" and token.get("refresh_token"):
            client_id, secret = self.settings.credentials[platform]
            data = await self.request(
                "POST",
                GOOGLE_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": token["refresh_token"],
                    "client_id": client_id,
                    "client_secret": secret,
                },
            )
            return self.token(data, token)
        if expiry <= now:
            raise ProviderError(invalid=True)
        return token
