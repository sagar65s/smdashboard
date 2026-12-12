# Cruxhub Studio — Firebase email login and workspaces

## Existing Render deployment

Service URL https://smdashboard-1vhv.onrender.com

Extract the ZIP into a new folder first. Keep the existing Render service, secrets and persistent disk. If your repository already has main.py at the root, update it with the contents of Studio. If the repository contains Studio/main.py, keep Studio as the Root Directory. Commit the source files including static/ and policies/ through Git. The bundled .gitignore excludes the local .env. Never replace your working settings with blank values.

Use .env or .env.example as a settings checklist. In Render → Environment, keep the real credentials you configured and check these values.

    PUBLIC_BASE_URL=https://smdashboard-1vhv.onrender.com
    GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json

Use CRUX_DATA=/var/data only if your persistent disk is mounted there. Keep the existing path if your live database is already on a different persistent mount. Save changes and deploy. After deployment open the homepage and check these links.

- https://smdashboard-1vhv.onrender.com/privacy
- https://smdashboard-1vhv.onrender.com/terms
- https://smdashboard-1vhv.onrender.com/delete-data

Back up the existing live folder, including app.db, vault.key and uploads, before replacing the deployment. Scheduled jobs resume on startup. Keep just one running instance.

## 1. Email and password setup

1. Open https://console.firebase.google.com and select the same project you configured previously. Enable Authentication → Sign-in method → Email/Password and save. Use password sign-in. Get the web apiKey and projectId from Project settings. Firebase Admin must have permission to create and read users. The server calls the Firebase Auth REST API with the web key. Allow Identity Toolkit API access from the server.
2. Add the service-account JSON privately through Render → Environment → Secret Files as firebase-admin.json. Set GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json. Keep secrets out of Git and chat.
3. Create a sending API key at https://resend.com/api-keys and set RESEND_API_KEY. For a test to your own Resend account email, set OTP_FROM_EMAIL=onboarding@resend.dev. For other recipients verify a sender domain at https://resend.com/domains and use an address on that domain. The Render app hostname and your email sender domain can differ. SUPPORT_EMAIL is the contact displayed in your policies.
4. Use .env.example as a checklist. On Render use Environment variables. FIREBASE_AUTH_DOMAIN and FIREBASE_APP_ID from the older setup are optional and unused. Review the policy pages and handle deletion requests manually after verifying ownership.
5. Create an account using email, password (10–128 characters) and confirmation. The browser keeps the password in the form during verification. Studio sends a six-digit email OTP, checks the submitted code against a keyed digest, then registers the verified identity in Firebase. Only the latest code works. It expires after ten minutes or five wrong attempts. Wait 60 seconds between sends, up to five per address per hour. For subsequent visits use Sign in with email and password.

| Setting | Value |
|---|---|
| FIREBASE_API_KEY | Firebase Web API key |
| FIREBASE_PROJECT_ID | Firebase project ID |
| RESEND_API_KEY | Server-only sending key |
| OTP_FROM_EMAIL | Verified sender address |
| GOOGLE_APPLICATION_CREDENTIALS | Absolute private credential path on the server |
| SUPPORT_EMAIL | Operator contact |
| CRUX_DATA | Data parent, e.g. /var/data on Render. The server appends /live |
| PUBLIC_BASE_URL | Exact HTTPS origin, no path. Omit on Render for the default onrender.com URL |

## 2. Render

Push the contents of Studio to a private Git repository. Check staged files carefully. Keep .env, private keys, databases, backups, tokens and media outside Git. Select New → Web Service → Python 3. Root Directory is Studio if main.py is in Studio/, otherwise leave it empty when main.py is at repository root. Use the included .python-version (Python 3.12).

Build command

    pip install -r requirements.txt

Start command

    python -m uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --no-access-log

Set Health Check Path to /. Use a paid service with persistent disk mounted at /var/data and set CRUX_DATA=/var/data. Single instance only. The database, uploads and vault key are all required across restarts. Protect backups and monitor memory, disk use and queue delays. Free ephemeral storage loses data. Keep .env out of Git. Set the environment variables using the dashboard. Remove stale PUBLIC_BASE_URL values. If PUBLIC_BASE_URL is unset and no .env is present, the app uses RENDER_EXTERNAL_URL. With a custom domain set PUBLIC_BASE_URL explicitly.

## 3. Social channels

Copy working provider credentials privately into the server environment. Use the App ID, App Secret and matching numeric login configuration ID for each Meta integration. The callbacks below use the current Render service. Update them if you change hostname.

| Platform | Environment variables | Register this callback |
|---|---|---|
| Facebook Page | FACEBOOK_CLIENT_ID, FACEBOOK_CLIENT_SECRET, FACEBOOK_CONFIG_ID | https://smdashboard-1vhv.onrender.com/api/social/facebook/callback |
| Instagram Unified Login | INSTAGRAM_META_APP_ID, INSTAGRAM_META_APP_SECRET, INSTAGRAM_CONFIG_ID | https://smdashboard-1vhv.onrender.com/api/social/instagram/callback |
| YouTube Web client | YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET | https://smdashboard-1vhv.onrender.com/api/social/youtube/callback |

Use your supported META_GRAPH_VERSION. Facebook requires Page content access and pages_show_list, pages_read_engagement and pages_manage_posts. Instagram requires a professional account, eligible business configuration, instagram_basic, instagram_content_publish and the permissions required by Unified Login. Enable YouTube Data API v3 and authorize youtube.readonly and youtube.upload. For external customers complete the provider reviews, required permissions and Live/Production settings. Firebase authenticates Studio users independently from social authorization.

## 4. Using Studio

Sign in with your verified email and password. Studio uses an eight-hour HttpOnly session. Sign out on shared devices. To invalidate an existing Studio session immediately, use the Studio admin block action. Firebase revocation by itself is checked on the next sign-in.

Create your first workspace. Switch or add more in the sidebar. Each workspace has its own Dashboard, Social accounts, Compose and Activity. Choose a platform in Social accounts and approve access. Select only the intended assets on the consent screen. One remote account can be connected to one workspace at a time. Disconnect before moving it. Disconnect cancels pending jobs for that account. Revoke provider access separately if needed.

Compose supports one JPG, PNG or MP4 up to 100 MB. A shared MP4 can target all three. Instagram prepares a compatible photo or portrait video copy. Keep /fetch/ media links reachable over HTTPS. Save drafts before switching workspaces. Submitted means a provider returned an ID. Check the destination before retrying a failed or uncertain delivery. Local removal does not delete published posts.

## Verify the deployment

Check the homepage, sign up with email OTP, create a workspace and connect one channel. Save a draft and check it after a redeploy to verify persistence. Review any pending posts before retrying them.
