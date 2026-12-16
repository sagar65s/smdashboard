# Cruxhub Studio | Public signup and social connections

Deploy this standalone module on a single public HTTPS origin. Users register by email and password. After email verification, the first browser login creates a private workspace for a new identity. Existing users keep their workspaces. Each connection requires the current user's provider authorization or Telegram bot credentials.

## Deploy an existing installation

1. Compare your current repository with this release. Back up Firestore, the original vault key and private server settings. If you still run a local SQLite version, follow the README migration steps before deploying. Do not run both versions against the same database.
2. Deploy the contents of Studio together. Keep the existing Firebase project, CRUX_VAULT_KEY, API credentials and secret file. Never commit .env or the service account. The included .env.example lists variable names.
3. In Firebase Authentication enable Email/Password, allow end-user signup, and add smdashboard-1vhv.onrender.com to Authorized domains. Verify email templates and quota. Match the Firebase key, project and service account. Keep direct access to cruxhub_private closed. The sample rules assume a dedicated project.
4. On Render use PUBLIC_BASE_URL=https://smdashboard-1vhv.onrender.com or your actual public HTTPS origin. Keep the Host header intact. Build with `pip install -r requirements.txt`. Start with `python -m uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --no-access-log`. Use one instance. Health check /healthz checks only the running process.
5. Run `python check_setup.py` in the service environment when a shell is available. It prints callback URLs and missing setting names without printing secrets. An optional missing platform produces a nonzero exit. Do not make it a mandatory build step.
6. Open /signup in a private window with a fresh address. Verify the email and sign in. From another browser use a different address. Confirm each user sees only their own accounts, posts and drafts. Use /login on a second device to return to the first workspace.

## Open each provider to external users

Register the exact callback from README section 3 on every provider. Client credentials belong on the server. Customers use Social accounts → Connect. A configured button cannot prove a provider has approved the app.

| Service | External access check |
|---|---|
| YouTube | Enable YouTube Data API v3. Check Audience → External and In production. Resolve outstanding issues in Verification Center for the matching project, website and scopes. Check the separate upload audit if videos remain private. |
| Facebook | Use the app's matching Login for Business configuration. Complete the verified business portfolio step if required by App Review. Obtain the required access for pages_show_list, pages_read_engagement and pages_manage_posts. Users need permission to create content on the selected Page. |
| Instagram | This release uses Meta Unified Login, a professional account and a matching system-user configuration. Verify access to assigned Instagram assets, instagram_basic and instagram_content_publish. Complete any external permission review shown by Meta. |
| Threads | Register the Threads redirect with the Threads app credentials. Complete external access review for threads_basic and threads_content_publish as applicable. |
| LinkedIn | Enable Share on LinkedIn and Sign In with LinkedIn using OpenID Connect. Verify openid, profile and w_member_social. Test an ordinary member profile. |
| Telegram | Each customer connects a bot they control with permission to post to their channel. Telegram personal account login is outside this integration. |

Test each approved product with a consenting customer who has no developer or tester role. Choose only the intended assets, run Check access and save a draft. Publish a test post only with that customer's permission. No public rollout should rely on developers logging in as customers.

## Data isolation and compatibility

Each user can independently authorize a shared Page. Tokens are stored separately per workspace and never copied between users. Within your own workspaces the same account may be linked only once. Mixed Page selections skip links already in another of your workspaces. Disconnecting removes the local connection and requests revocation for YouTube. Revoking authorization on a provider can affect other grants for that provider identity. People authorized for the same public Page can see content published on that Page.

The encrypted Firestore record format is unchanged. The rebuilt SQLite index now accepts independently consented accounts with the same remote ID in different users' workspaces. Once shared accounts have been linked, older builds with global uniqueness may fail on restart. Use a compatible build for rollback or restore the matched pre-release backup after accounting for intervening writes.

## Limits and tests

The in-memory index and serialized writes are designed for one worker. Monitor Firebase signup, email delivery, Firestore reads, writes, storage and provider limits. This version limits authentication to 15 attempts per email and IP pair and 120 per source IP per minute, in addition to provider limits. Use a trusted proxy, abuse controls and monitoring. For high traffic, load-test on staging and move to partitioned persistent queries and an independent queue before adding instances. A sleeping web service can delay scheduled posts.

To reproduce backend tests, start a clean disposable Firestore emulator on 127.0.0.1:8080 and run `python run_tests.py` from Studio. Set TEST_FIRESTORE_PORT for another port. The runner uses a random demo project and encryption key. Do not run against production.

References: [Firebase](https://firebase.google.com/docs/auth/web/password-auth) · [Google audience](https://support.google.com/cloud/answer/15549945) · [YouTube](https://developers.google.com/youtube/v3/docs/videos/insert) · [Meta](https://developers.facebook.com/docs/app-review/) · [LinkedIn](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin) · [Telegram](https://core.telegram.org/bots)
