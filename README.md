# Cruxhub Studio — Firebase email login and workspaces

## Six channels on Render

If your Firebase edition is already running, keep the same Firestore database, service account, Firebase Auth, Gmail, original CRUX_VAULT_KEY and existing provider credentials. Back up before updating. Deploy the entire Studio folder including channels.py, static and policies. No database reset or new database is needed. Follow section 3 for new accounts. The rest of the guide covers first-time setup and legacy migration.

## Updating an existing Render service

Deploy all changed Python and static files together. Keep your existing secret values and the same Firebase project. If main.py is at the root of your repository, copy the contents of Studio into that root. Do not commit .env or private JSON. Do not initialize a second database over existing data.

### Before you change anything

The older local-only edition stored SQLite, the encryption key and uploads in the Render instance. Deployment, restart or sleep can discard them. If you still have access, save an intact, consistent private backup before any deployment or environment change. The old free service may have no shell or file export. In that case save the workspace names, original files and draft text you can access and plan to reconnect your accounts. Firebase alone cannot restore these records.

### One-time Firebase setup

1. Use the existing Studio project in [Firebase Console](https://console.firebase.google.com). Under **Build → Firestore Database → Create database** choose Standard, Native mode, database ID `(default)`, a nearby location and production rules. If the default database exists, inspect its rules and data first.
2. Keep direct client access to `cruxhub_private` and its subcollections closed. For a dedicated Studio project copy **firestore.rules** to Firestore → Rules and publish. For a shared project preserve other apps’ rules and remove overlapping public grants. Admin SDK access uses IAM. The server account needs Cloud Datastore User plus permission to manage Firebase Auth identities. See section 1 for its JSON and web API key.
3. Keep your existing **CRUX_VAULT_KEY**. If you have never set one and this is an empty database, generate it once in a private local terminal.

       python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"

4. Store it in Render Environment, with a secure offline backup. Use **CRUX_DATA=/tmp/cruxhub**. Keep the Firebase project and key unchanged across deployments. A wrong key stops startup. Losing it can make the records unreadable.
5. Complete the Gmail steps before deployment. Decide whether you need the import below **before first sign-in**. No other database connection string is used. This update does not automatically transfer existing data from another database. If using another hosted database, preserve it and arrange a separate migration before switching.

Firestore stores encrypted records and media under `cruxhub_private/studio_v1`. Studio rebuilds an in-memory SQLite index on startup. Only a temporary media cache lives on Render. This design is for a single worker and small installations. Memory and cold start reads grow with record count. Writes share a revision document and large imports or deletions can exceed Firestore request limits. Monitor [usage](https://firebase.google.com/docs/firestore/quotas). A few large videos can use the free storage allowance. A failed upload or interrupted cleanup can leave encrypted chunks. Keep a backup and verify your restore process.

### Optional import from a saved SQLite installation

Use a trusted, consistent backup of the previous Gmail/Firebase version. You need the entire live folder including app.db, vault.key, associated WAL files if present, and uploads. Stop old writers and review scheduled posts before switching. Keep the backup outside the repository.

On a private PC open Studio, install requirements and put the exact same GOOGLE_APPLICATION_CREDENTIALS (local JSON path), CRUX_VAULT_KEY and FIREBASE_PROJECT_ID in your private .env. Use the same PUBLIC_BASE_URL. Run once against an empty target before anyone signs in.

    python -m pip install -r requirements.txt
    python import_backup.py "D:\Private\live"

The import preserves user and workspace IDs, account tokens, media and post history. It re-encrypts tokens and uploads. It excludes sessions, OTPs and login grants in progress. Imported queued or interrupted deliveries are marked Verify so they do not send automatically. It refuses to merge with populated user tables. Missing files or invalid keys abort the import. Keep the original backup until verified. No backup means lost local data cannot be restored by this release.

### Workspace deletion and security

Use Workspaces → Delete beside the intended name. Type the exact name and current sign-in password. No email OTP is requested. Only the owner with an active session and matching verified Firebase identity can confirm. Five failed password confirmations per account in 15 minutes trigger a temporary block. Sending jobs prevent deletion. Queued jobs, drafts, stored media, account links, login requests and activity for that workspace are removed together. Published posts remain on their platforms. Revoke external grants separately if needed. Database backups may retain old copies until their retention window ends.

Social credentials and media chunks are encrypted with the server key. Protect the service account and encryption key separately. Keep database credentials private. Monitor storage, compute and transfer quotas. Large videos can fill a free database quickly. Always-on scheduling requires an awake worker. Render Free can sleep, so due posts may run late.

### Login checks

- New account → verify the six-digit code once → create the first workspace. No code is sent during ordinary sign-in.
- Returning user → Sign in with the original email and password. An existing verified Firebase password identity can start with an empty Studio profile if the local record is gone. This deployment assumes a Firebase project dedicated to Studio. Existing mismatched IDs are never merged.
- If the server reports a service error, search Render logs for `Firebase auth stage=`. For OPERATION_NOT_ALLOWED enable Email/Password. For API key errors match the web key, project ID and firebase-admin.json to the same Firebase project. Check the secret file path and server permissions. Never paste credentials into support messages.
- If the browser cannot keep the session, enable first-party cookies and use the exact HTTPS address configured below. A new sign-in session lasts eight hours.

## Existing Render deployment

Service URL https://smdashboard-1vhv.onrender.com

Extract the ZIP into a new folder first. Keep the existing Render service, secrets and persistent disk. If your repository already has main.py at the root, update it with the contents of Studio. If the repository contains Studio/main.py, keep Studio as the Root Directory. Commit the source files including static/ and policies/ through Git. The bundled .gitignore excludes the local .env. Never replace your working settings with blank values.

Use .env or .env.example as a settings checklist. In Render → Environment, keep the real credentials you configured and check these values.

    PUBLIC_BASE_URL=https://smdashboard-1vhv.onrender.com
    GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json

Use CRUX_DATA=/var/data only if your persistent disk is mounted there. Keep the existing path if your live database is already on a different persistent mount. Finish the Firebase and Gmail settings below before deploying. After deployment open the homepage and check these links.

- https://smdashboard-1vhv.onrender.com/privacy
- https://smdashboard-1vhv.onrender.com/terms
- https://smdashboard-1vhv.onrender.com/delete-data

Scheduled jobs resume on startup. Keep just one running instance.

## 1. Email and password setup

1. Open https://console.firebase.google.com and select the same project you configured previously. Enable Authentication → Sign-in method → Email/Password and save. Use password sign-in. Get the web apiKey and projectId from Project settings. Firebase Admin must have permission to create and read users. The server calls the Firebase Auth REST API with the web key. Allow Identity Toolkit API access from the server.
2. Add the service-account JSON privately through Render → Environment → Secret Files as firebase-admin.json. Set GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json. Keep secrets out of Git and chat.
3. Complete the Gmail setup below. The service account handles Firebase Auth and Firestore.
4. Use .env.example as a checklist. On Render use Environment variables. FIREBASE_AUTH_DOMAIN and FIREBASE_APP_ID from the older setup are optional and unused. Review the policy pages and handle deletion requests manually after verifying ownership.
5. Create an account using email, password (10–128 characters) and confirmation. The browser keeps the password in the form during verification. Studio sends a six-digit email OTP, checks the submitted code against a keyed digest, then registers the verified identity in Firebase. Only the latest code works. It expires after ten minutes or five wrong attempts. Request a replacement only if necessary. Studio imposes no send cooldown or hourly code cap. Gmail and Firebase quotas still apply. Monitor abuse before public rollout, as automated requests can exhaust the sender quota. Sign-in and wrong-code protections remain. For subsequent visits use Sign in with email and password.

| Setting | Value |
|---|---|
| FIREBASE_API_KEY | Firebase Web API key |
| FIREBASE_PROJECT_ID | Firebase project ID |
| OTP_FROM_EMAIL | Authorized Gmail sender |
| GOOGLE_APPLICATION_CREDENTIALS | Absolute private credential path on the server |
| SUPPORT_EMAIL | Operator contact |
| CRUX_DATA | Temporary media cache. Use /tmp/cruxhub on Render Free |
| PUBLIC_BASE_URL | Exact HTTPS origin, no path. Omit on Render for the default onrender.com URL |

## Gmail API setup for the owner

One sender account delivers all registration emails. Customers enter their own email and password, receive a six-digit code and enter it in Studio. They do not grant Gmail access or need a Google developer account. Social channel connections have separate approvals.

### A. Prepare a dedicated sender

1. Choose a Gmail inbox you control, ideally a dedicated mailbox protected by two-step verification. Do not enter its password or an App Password anywhere in Studio.
2. In [Google Cloud](https://console.cloud.google.com/projectcreate), create a separate project such as Cruxhub OTP. Select it in the project picker. Leave your existing YouTube and Firebase projects unchanged.
3. Open [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com) in this project and click **Enable**.
4. Open [Google Auth Platform](https://console.cloud.google.com/auth/overview). If prompted, click **Get started**. Set the app name to Cruxhub OTP, select your support email, choose **External** for personal Gmail and enter your developer contact email. Complete the prompts.
5. In **Data Access → Add or remove scopes**, select only `https://www.googleapis.com/auth/gmail.send`. Update and save. No inbox reading or deletion is needed.
6. In **Audience → Test users**, add only the sending Gmail address if the project is in Testing. You can test now. For ongoing use see section D.
7. In [Clients](https://console.cloud.google.com/auth/clients), click **Create client → Web application**. Name it Cruxhub OTP Sender. Under **Authorized redirect URIs** add this exact URI without a trailing slash and click **Create**.

       http://127.0.0.1:8765/callback

   Save this new Client ID and Client Secret privately. Do not change any social callback to this URI.

### B. Authorize the sender

1. If credentials were exposed, revoke the old sender grant in [Google Account connections](https://myaccount.google.com/connections) and replace the exposed client secret. Use a separate sender client so social login remains independent.
2. On a trusted PC with Python installed, open a terminal in Studio and run `python gmail_setup.py`. Enter the web client ID and its matching secret. The local helper opens a browser and listens on loopback for five minutes. Choose the exact OTP sender Gmail and approve sending only.
3. The helper checks a refresh with Google before writing **.env.gmail** next to itself. A successful refresh does not send an email. Copy all three values privately to Render together. Delete the local file afterwards. Never upload or screenshot it. Repeat this process after changing the sender, client, or publishing status. No local helper needs to stay running.
4. If you get invalid_grant, Google rejected the old token. Repeated resend clicks cannot restore it. Use a new consent grant. If it happens again after a week check section D.

### C. Deploy the update

In [Render](https://dashboard.render.com/) open the existing web service. Under **Environment**, enter each key and value separately. Keep the existing Firebase, storage, Meta, YouTube and public URL settings.

| Key | Value |
|---|---|
| GMAIL_CLIENT_ID | New web client ID ending in .apps.googleusercontent.com |
| GMAIL_CLIENT_SECRET | Secret for the same web client |
| GMAIL_REFRESH_TOKEN | Verified refresh token from .env.gmail |
| OTP_FROM_EMAIL | Gmail address that granted consent in section B |
| SUPPORT_EMAIL | Monitored public support address, optionally the same Gmail |

Save the environment changes and deploy the new code. The old email provider key is unused by this version. Remove it after the new deployment works. Do not put Gmail tokens in the Firebase JSON file. No SMTP settings or separate email domain are required.

### D. Verify and maintain

- Open Studio in a private window. Choose **Create an account** and use a different inbox you control. Accept the policies, request the code, check spam and enter the six digits. Sign out and sign back in with email and password. Check that the workspace remains available. Never send anyone your code.
- External **Testing** refresh tokens for Gmail expire after seven days. Before ongoing use, complete Google’s required Branding and policy details, go to **Audience → Publish app** and complete any required Google review. After changing status, repeat B and replace GMAIL_REFRESH_TOKEN on Render. Revoked tokens still require new authorization.
- Gmail API Standard Tier has usage limits. Gmail also limits sending. Every new code consumes another send. Monitor the dedicated mailbox, secure its Sent folder and review retention. Never assume unlimited sending.
- In Render Logs search for `Gmail OTP`. A config error names the missing setting. For invalid_client check that ID and secret match. For invalid_grant repeat B. For accessNotConfigured enable Gmail API in the client project. For insufficientPermissions repeat B with gmail.send. For a limit error wait for quota recovery. If redirect_uri_mismatch appears during setup, compare section A step 7 character by character.
- A Gmail message ID confirms acceptance, not inbox delivery. If delivery is uncertain, check Sent and spam before requesting another code.

References: [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Token expiry](https://developers.google.com/identity/protocols/oauth2#expiration) · [Gmail send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send) · [Render storage](https://render.com/docs/disks)

## 2. Render

Push the contents of Studio to a private Git repository. Check staged files carefully. Keep .env, private keys, databases, backups, tokens and media outside Git. Select New → Web Service → Python 3. Root Directory is Studio if main.py is in Studio/, otherwise leave it empty when main.py is at repository root. Use the included .python-version (Python 3.12).

Build command

    pip install -r requirements.txt

Start command

    python -m uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --no-access-log

Set Health Check Path to /. Use a single instance and one worker. Cloud Firestore stores the persistent records and encrypted media. Temporary files can be recreated. Keep .env out of Git. Set the environment variables using the dashboard. Remove stale PUBLIC_BASE_URL values. If PUBLIC_BASE_URL is unset and no .env is present, the app uses RENDER_EXTERNAL_URL. With a custom domain set PUBLIC_BASE_URL explicitly.

## 3. Social channels

Copy working provider credentials privately into the server environment. Use the App ID, App Secret and matching numeric login configuration ID for each Meta integration. The callbacks below use the current Render service. Update them if you change hostname.

| Platform | Environment variables | Register this callback |
|---|---|---|
| Facebook Page | FACEBOOK_CLIENT_ID, FACEBOOK_CLIENT_SECRET, FACEBOOK_CONFIG_ID | https://smdashboard-1vhv.onrender.com/api/social/facebook/callback |
| Instagram Unified Login | INSTAGRAM_META_APP_ID, INSTAGRAM_META_APP_SECRET, INSTAGRAM_CONFIG_ID | https://smdashboard-1vhv.onrender.com/api/social/instagram/callback |
| YouTube Web client | YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET | https://smdashboard-1vhv.onrender.com/api/social/youtube/callback |
| LinkedIn profile | LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET, LINKEDIN_VERSION | https://smdashboard-1vhv.onrender.com/api/social/linkedin/callback |
| Threads | THREADS_CLIENT_ID, THREADS_CLIENT_SECRET | https://smdashboard-1vhv.onrender.com/api/social/threads/callback |
| Telegram channel | Private token and channel ID entered in Studio | No callback |

Use your supported META_GRAPH_VERSION. Facebook requires Page content access and pages_show_list, pages_read_engagement and pages_manage_posts. Instagram requires a professional account, eligible business configuration, instagram_basic, instagram_content_publish and the permissions required by Unified Login. Enable YouTube Data API v3 and authorize youtube.readonly and youtube.upload. For external customers complete the provider reviews, required permissions and Live/Production settings. Firebase authenticates Studio users independently from social authorization.

### LinkedIn member profile

1. In [LinkedIn Developers](https://www.linkedin.com/developers/apps) create an app, associate the requested Page and complete any required verification. Under Products request **Sign In with LinkedIn using OpenID Connect** and **Share on LinkedIn**. Check that openid, profile and w_member_social are available.
2. Under Auth add the exact LinkedIn callback above. Copy the client ID and client secret into Render. Set LINKEDIN_VERSION to 202609 or another supported monthly API version. Update before the version retires.
3. In Studio choose Social accounts → Connect LinkedIn. Select the intended profile. Each member grants permission. Posts go to that member’s public feed. Organization Page posting is outside this integration.
4. Test text first, then a small photo and MP4. The integration uses the versioned Posts, Images and Videos APIs. Product access varies. If LinkedIn returns 403, check API access in the app portal and reauthorize. Renew expired authorizations through Add or renew. Refresh is automatic only when a refresh token is issued and still valid.

### Threads

1. At [Meta for Developers](https://developers.facebook.com/apps/) configure the Threads API use case and register the Threads redirect URL above. Use its own Threads app ID and secret in THREADS_CLIENT_ID and THREADS_CLIENT_SECRET. Keep your existing Facebook and Instagram values unchanged.
2. Enable threads_basic and threads_content_publish. During development add the intended tester and accept the invitation from their Threads account. Complete the required review and release steps before opening access to customers.
3. Choose Connect Threads and authorize. The server exchanges the short-lived token and attempts renewal on use in the final week before expiry. Reconnect after expiration or revocation. Media requires public HTTPS access to the temporary signed /fetch/ link. Avoid redirects or authentication on that route.

### Telegram channel

1. In Telegram open the verified [@BotFather](https://t.me/BotFather) and send `/newbot`. Use a dedicated bot for each channel. Store the token privately. Anyone with it can operate the bot.
2. In the channel settings add the bot as administrator. Enable Post Messages. Avoid unnecessary permissions. Each user supplies their own bot. Studio checks bot access, not personal Telegram identity.
3. In the intended workspace open Social accounts → Connect Telegram Channel. Enter @channelname or the private channel numeric ID beginning with -100, plus the token. For a private channel use the ID from a trusted channel admin or your own bot’s channel_post.chat.id update. Never share the token with lookup services.
4. Connect channel checks bot identity, channel type and posting rights. Groups, personal messages and phone login are unsupported. No global token, webhook or redirect is required. Rotate exposed tokens in BotFather and reconnect. Use a different bot for a different workspace.

### Operator checks

Save Render settings and redeploy once. A missing OAuth configuration shows Setup required on that card. Sign in, create a workspace, open Social accounts and connect each service. Check access. In Compose test each channel with a draft. Publish only after confirming the audience. In Activity verify each destination separately. If a provider does not confirm the result, check the destination before resending. LinkedIn, Telegram and Threads provide delivery status in this release. Their analytics are not retrieved.

## 4. Using Studio

Sign in with your verified email and password. Studio uses an eight-hour HttpOnly session. Sign out on shared devices. To invalidate an existing Studio session immediately, use the Studio admin block action. Firebase revocation by itself is checked on the next sign-in.

Create your first workspace. Switch or add more in the sidebar. Each workspace has its own Dashboard, Social accounts, Compose and Activity. Choose a platform in Social accounts and approve access. Select only the intended assets on the consent screen. One remote account can be connected to one workspace at a time. Disconnect before moving it. Disconnect cancels pending jobs for that account. Revoke provider access separately if needed.

Compose supports one JPG, PNG or MP4 up to 100 MB. For all six select an MP4 up to 50 MB with a YouTube title, audience choice and caption up to 500 characters. For best compatibility try a short H.264/AAC video. LinkedIn accepts up to 3,000 characters here. Telegram allows 4,096 for text or 1,024 with media. Threads uses 500. A selected platform can still reject unsupported dimensions, duration, encoding or account permissions. Studio validates basic requirements and keeps separate delivery results. Text-only posts work with Facebook, LinkedIn, Telegram and Threads. Instagram prepares a compatible photo or portrait video copy. Keep /fetch/ media links reachable over HTTPS. Save drafts before switching workspaces. Submitted means a provider returned an ID. Check the destination before retrying a failed or uncertain delivery. Local removal does not delete published posts.

## Verify the deployment

Check the homepage, sign up with email OTP, create a workspace and connect one channel. Save a draft and check it after a redeploy to verify persistence. Review any pending posts before retrying them.
