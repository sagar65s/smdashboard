# Cruxhub Studio — Firebase email login and workspaces

## Updating an existing Render service

Deploy all changed Python and static files together. Keep your existing secret values and the same Firebase project. If main.py is at the root of your repository, copy the contents of Studio into that root. Do not commit .env or private JSON. Do not initialize a second database over existing data.

For Render Free testing keep CRUX_DATA=/tmp/cruxhub if that is your current writable path. Do not point it at /var/data unless a disk is mounted there. Free storage can disappear on restart, redeploy or spin-down. Back up any data you need before redeploying. Firebase holds authentication identities only. Lost SQLite workspaces, linked channels, posts, files, local roles and sessions cannot be recovered from Firebase. For durable data use persistent storage. If an account needs to remain disabled across lost databases, disable it in Firebase as well.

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

Back up the existing live folder, including app.db, vault.key and uploads, before replacing the deployment. Scheduled jobs resume on startup. Keep just one running instance.

## 1. Email and password setup

1. Open https://console.firebase.google.com and select the same project you configured previously. Enable Authentication → Sign-in method → Email/Password and save. Use password sign-in. Get the web apiKey and projectId from Project settings. Firebase Admin must have permission to create and read users. The server calls the Firebase Auth REST API with the web key. Allow Identity Toolkit API access from the server.
2. Add the service-account JSON privately through Render → Environment → Secret Files as firebase-admin.json. Set GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-admin.json. Keep secrets out of Git and chat.
3. Complete the Gmail setup below. The Firebase service account handles user identities only.
4. Use .env.example as a checklist. On Render use Environment variables. FIREBASE_AUTH_DOMAIN and FIREBASE_APP_ID from the older setup are optional and unused. Review the policy pages and handle deletion requests manually after verifying ownership.
5. Create an account using email, password (10–128 characters) and confirmation. The browser keeps the password in the form during verification. Studio sends a six-digit email OTP, checks the submitted code against a keyed digest, then registers the verified identity in Firebase. Only the latest code works. It expires after ten minutes or five wrong attempts. Wait 60 seconds between sends, up to five per address per hour. For subsequent visits use Sign in with email and password.

| Setting | Value |
|---|---|
| FIREBASE_API_KEY | Firebase Web API key |
| FIREBASE_PROJECT_ID | Firebase project ID |
| OTP_FROM_EMAIL | Authorized Gmail sender |
| GOOGLE_APPLICATION_CREDENTIALS | Absolute private credential path on the server |
| SUPPORT_EMAIL | Operator contact |
| CRUX_DATA | Data parent, e.g. /var/data on Render. The server appends /live |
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

       https://developers.google.com/oauthplayground

   Save this new Client ID and Client Secret privately. Do not change any social callback to this URI.

### B. Authorize the sender

1. Open Google's [OAuth 2.0 Playground](https://developers.google.com/oauthplayground/). Click the gear. Select **Server-side**, **Offline** and **Consent** if shown. Enable **Use your own OAuth credentials**. Enter the new client ID and secret. Close the settings panel.
2. In Step 1 enter only `https://www.googleapis.com/auth/gmail.send` in the custom scope box. Click **Authorize APIs**. Select the exact sender Gmail inbox. Review the app and permission before allowing it. Stop if the app or permissions are unexpected.
3. In Step 2 click **Exchange authorization code for tokens**. Copy the **Refresh token** privately. Do not copy the short-lived Access token, authorization code or the browser URL. If there is no refresh token, check Offline and Consent, then authorize again.
4. Keep these credentials private. Never share a Playground link, screenshot, .env or JSON key. The default Playground client revokes its refresh tokens after 24 hours, so using your own credentials is essential.

### C. Deploy the update

In [Render](https://dashboard.render.com/) open the existing web service. Under **Environment**, enter each key and value separately. Keep the existing Firebase, storage, Meta, YouTube and public URL settings.

| Key | Value |
|---|---|
| GMAIL_CLIENT_ID | New web client ID ending in .apps.googleusercontent.com |
| GMAIL_CLIENT_SECRET | Secret for the same web client |
| GMAIL_REFRESH_TOKEN | Refresh token from Step 2 |
| OTP_FROM_EMAIL | Gmail address that granted consent in Step 1 |
| SUPPORT_EMAIL | Monitored public support address, optionally the same Gmail |

Save the environment changes and deploy the new code. The old email provider key is unused by this version. Remove it after the new deployment works. Do not put Gmail tokens in the Firebase JSON file. No SMTP settings or separate email domain are required.

### D. Verify and maintain

- Open Studio in a private window. Choose **Create an account** and use a different inbox you control. Accept the policies, request the code, check spam and enter the six digits. Sign out and sign back in with email and password. Check that the workspace remains available. Never send anyone your code.
- External **Testing** refresh tokens for Gmail expire after seven days. Before ongoing use, complete Google’s required Branding and policy details, go to **Audience → Publish app** and complete any required Google review. After changing status, repeat B and replace GMAIL_REFRESH_TOKEN on Render. Revoked tokens still require new authorization.
- Gmail API Standard Tier has usage limits. Gmail also limits sending. Every new code consumes another send. Monitor the dedicated mailbox, secure its Sent folder and review retention. Never assume unlimited sending.
- In Render Logs search for `Gmail OTP`. A config error names the missing setting. For invalid_client check that ID and secret match. For invalid_grant repeat B. For accessNotConfigured enable Gmail API in the client project. For insufficientPermissions repeat B with gmail.send. For a limit error wait for quota recovery. If redirect_uri_mismatch appears in the Playground, compare section A step 7 character by character.
- A Gmail message ID confirms acceptance, not inbox delivery. If delivery is uncertain, check Sent and spam before requesting another code.

References: [OAuth Playground](https://developers.google.com/oauthplayground/) · [Token expiry](https://developers.google.com/identity/protocols/oauth2#expiration) · [Gmail send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send) · [Render storage](https://render.com/docs/disks)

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
