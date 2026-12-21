# Cruxhub Studio • YouTube privacy update

## Update the existing Firebase build

1. Back up the current deployment, data and secret configuration privately. Compare local changes with this package before replacing files. This update starts from Cruxhub_Studio_MultiUser_Updated.zip.
2. Deploy the contents of Studio in the folder containing main.py. Include google_access.py, policies, static, and all other modules together. Keep your existing Firebase project, database, service account, CRUX_VAULT_KEY, OAuth client, callback and verified domain. Do not commit credentials or reset the database.
3. Set SUPPORT_EMAIL to a monitored public contact. Keep PUBLIC_BASE_URL at the live HTTPS origin. Check the policy against actual company practices, including hosting, backups, administrators, disclosures and any additional analytics or processors. Adjust before publishing.
4. Install requirements.txt and restart the single worker using the existing start command. Run python check_setup.py for configuration hints. See MULTI_USER.md for details.
5. In a signed-out browser, open the homepage, /privacy, /delete-data and /terms. Check the contact, Google sharing and protection sections and Google permissions link. Check that Branding points to the live policy.

## Verify with a dedicated test channel

- Sign in, connect YouTube and check the selected account and requested permissions. Record the complete consent flow if requested. Hide passwords, private keys, tokens and codes.
- Demonstrate youtube.readonly by showing the channel identity and an available video's statistics. Demonstrate youtube.upload with a short original MP4, title, audience setting and Private visibility. Confirm actual delivery in YouTube Studio. Use only a channel you are permitted to test.
- Verify Disconnect on a test account with no important pending deliveries. It removes local credentials, clears saved YouTube delivery metadata and requests Google revocation. Other grants for the same Google identity may be affected. Previously published videos remain online. If warned, remove access at https://myaccount.google.com/connections and verify manually.
- Removing consent directly at Google does not send a guaranteed notification to this build. The operator must separately handle external revocation and data deletion requests, including backup retention. This build does not implement automatic periodic reconciliation with Google.
- Expand App functionality in Verification Center. Follow the actual finding and the review email. A demo may be requested. Do not claim that Google approved the update until the console confirms it.

## Test coverage

91 automated tests passed in a disposable Firestore emulator with simulated external services. Live OAuth, production Firebase, real uploads and Google's review were not exercised. For a repeat test, start a local Firestore emulator on port 8080 and run python run_tests.py.

[Privacy requirements](https://support.google.com/cloud/answer/13806988) · [Demo guidance](https://support.google.com/cloud/answer/13804565) · [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies)
