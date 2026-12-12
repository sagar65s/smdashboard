# Cruxhub Studio — Firebase phone login and workspaces

## 1. Before upgrading an old Studio

Stop the previous server. Keep an offline backup of its .env and entire data/live folder including app.db, vault.key and uploads. Review scheduled posts first. Due jobs resume at startup, even before a user signs in. Use a separate installation directory. If migrating, copy the intact live folder to the empty new data directory before the first start. Never mix databases, keys or uploads from different installations. For Render, transfer the live folder privately to the mounted disk before starting the app with that data. A fresh disk creates a new database. Never put these files in Git or static/.

The first startup migrates each previous owner into “My workspace” and invalidates old web sessions. Existing users must choose **Link my old Studio login** during their first phone sign-in, supply the old email and password and verify the phone. This binds that user to the Firebase UID and clears the old password hash. Signing in without linking creates a separate account. There is no automatic merge. Use the original backup to roll back with the previous application if necessary.

## 2. Configure Firebase

1. Open https://console.firebase.google.com and create or select a project. Under Project settings add a Web app. Copy its apiKey, authDomain, projectId and appId into the corresponding variables below. Use the same Firebase project for Web and Admin. Keep the project stable after enrollment.
2. Open Authentication → Sign-in method → Phone. Enable Phone. Under Authentication settings, allow the SMS destination regions you serve (for example India). Add the deployed hostname under Authorized domains, without https or a path. Use a stable HTTPS site for phone login. A changing tunnel needs new domain and redirect registrations.
3. Start with Firebase's fictional phone numbers and test codes, on a separate test project. Remove test identities from production. Configure billing, SMS limits and abuse monitoring before sending real SMS. Firebase phone sign-in uses reCAPTCHA. Keep Google services accessible from the browser.
4. Supply Google Application Default Credentials to the server. For Render, create a dedicated Firebase service account in the same project with the permissions to check Firebase Authentication users. Save its private JSON as a Render Secret File named firebase-admin.json. Set GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json. On Windows keep the file outside Studio, e.g. D:/Private/firebase-admin.json, and put that path in the local .env. Never put private JSON in the web config or share it. If a key is exposed revoke it.
5. Set SUPPORT_EMAIL to an inbox you monitor. Review /terms, /privacy and /delete-data for the operator's actual practices before release. The deletion page gives instructions for manual requests. Verify request ownership, remove affected data and Firebase identity, manage backups and handle platform revocation. These pages are starter text.

| Setting | Value |
|---|---|
| FIREBASE_API_KEY | Web app apiKey |
| FIREBASE_AUTH_DOMAIN | Web app authDomain |
| FIREBASE_PROJECT_ID | Web app projectId |
| FIREBASE_APP_ID | Web app appId |
| GOOGLE_APPLICATION_CREDENTIALS | Absolute private credential path on the server |
| SUPPORT_EMAIL | Operator contact |
| CRUX_DATA | Data parent, e.g. /var/data on Render. The server appends /live |
| PUBLIC_BASE_URL | Exact HTTPS origin, no path. Omit on Render for the default onrender.com URL |

## 3. Render

Push the contents of Studio to a private Git repository. Check staged files carefully. Keep .env, private keys, databases, backups, tokens and media outside Git. Select New → Web Service → Python 3. Root Directory is Studio if main.py is in Studio/, otherwise leave it empty when main.py is at repository root. Use the included .python-version (Python 3.12).

Build command

    pip install -r requirements.txt

Start command

    python -m uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --no-access-log

Set Health Check Path to /. Use a paid service with persistent disk mounted at /var/data and set CRUX_DATA=/var/data. Single instance only. The database, uploads and vault key are all required across restarts. Protect backups and monitor memory, disk use and queue delays. Free ephemeral storage loses data. Do not upload a local .env with a localhost URL to Render. Set the environment variables using the dashboard. For the default URL the app uses RENDER_EXTERNAL_URL. With a custom domain set PUBLIC_BASE_URL explicitly.

For local Windows testing use Python 3.12, copy .env.example to .env, fill the settings, and run start.bat behind a configured HTTPS proxy to 127.0.0.1:8000. START_HTTPS.bat is an optional temporary Cloudflare test launcher requiring cloudflared.exe. Use only an authorized HTTPS hostname. The landing page can be viewed locally.

## 4. Social channels

Copy working provider credentials privately into the server environment. Use the App ID, App Secret and matching numeric login configuration ID for each Meta integration. Replace HOST below with the same public hostname used for login.

| Platform | Environment variables | Register this callback |
|---|---|---|
| Facebook Page | FACEBOOK_CLIENT_ID, FACEBOOK_CLIENT_SECRET, FACEBOOK_CONFIG_ID | https://HOST/api/social/facebook/callback |
| Instagram Unified Login | INSTAGRAM_META_APP_ID, INSTAGRAM_META_APP_SECRET, INSTAGRAM_CONFIG_ID | https://HOST/api/social/instagram/callback |
| YouTube Web client | YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET | https://HOST/api/social/youtube/callback |

Use your supported META_GRAPH_VERSION. Facebook requires Page content access and pages_show_list, pages_read_engagement and pages_manage_posts. Instagram requires a professional account, eligible business configuration, instagram_basic, instagram_content_publish and the permissions required by Unified Login. Enable YouTube Data API v3 and authorize youtube.readonly and youtube.upload. For external customers complete the provider reviews, required permissions and Live/Production settings. Firebase authenticates Studio users independently from social authorization.

## 5. Using Studio

Sign in with a country code and mobile number. Accept the terms and request an OTP. Enter the six digits. The backend verifies a fresh phone ID token and checks revocation at sign-in. Studio uses an eight-hour HttpOnly session. Sign out on shared devices. To invalidate an existing Studio session immediately, use the Studio admin block action. Firebase revocation by itself is checked on the next sign-in.

Create your first workspace. Switch or add more in the sidebar. Each workspace has its own Dashboard, Social accounts, Compose and Activity. Choose a platform in Social accounts and approve access. Select only the intended assets on the consent screen. One remote account can be connected to one workspace at a time. Disconnect before moving it. Disconnect cancels pending jobs for that account. Revoke provider access separately if needed.

Compose supports one JPG, PNG or MP4 up to 100 MB. A shared MP4 can target all three. Instagram prepares a compatible photo or portrait video copy. Keep /fetch/ media links reachable over HTTPS. Save drafts before switching workspaces. Submitted means a provider returned an ID. Check the destination before retrying a failed or uncertain delivery. Local removal does not delete published posts.

## 6. Verification and operations

Run python -m unittest -q in Studio with dependencies installed. Tests use temporary storage and mocked service calls. In a test project check phone login, create two workspaces, connect distinct channels, save a draft, switch workspaces, then reopen the first. Publish only to authorized test accounts. Restart the deployment to confirm storage persists.

Use python make_admin.py on the server for an existing trusted account only. Enter its phone number including country code or its linked legacy email. Admins can manage user access. Keep logs free of URLs with OAuth codes or signed media tickets. This single-server build needs load testing, per-user storage controls and operational monitoring before large public use.

Firebase references
- https://firebase.google.com/docs/auth/web/phone-auth
- https://firebase.google.com/docs/admin/setup
- https://firebase.google.com/docs/auth/limits
- https://render.com/docs/disks
