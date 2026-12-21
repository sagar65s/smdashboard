# Cruxhub Studio on Docker

This is a source package for a single Linux container running Python 3.12. Firebase Authentication and Cloud Firestore stay external. Start with Docker Desktop using Linux containers on Windows, or Docker Engine with Compose v2 on Linux. Use the Studio folder as the build context.

## Build without connecting to any database

Open PowerShell in Studio. Run the following commands.

    docker version
    docker compose version
    docker build -t cruxhub-studio:local .

The build installs the pinned application packages and checks FFmpeg. No private credentials are needed to build. Keep secrets out of the image and Git.

## Configure before starting

1. Use a separate Firebase test project and test credentials for a trial. Startup runs the publishing scheduler. Do not point a second copy at the live project while the original is running. For a live move, back up the database and secrets, finish active uploads and stop the old worker first. Never change CRUX_VAULT_KEY on an existing database.
2. In PowerShell, if you do not already have a .env file, run the following.

       Copy-Item .env.example .env
       New-Item -ItemType Directory -Force secrets
       notepad .env

3. Place the private Firebase Admin service account JSON for that project in Studio/secrets/firebase-admin.json. Use a dedicated account with the required Firebase and Firestore permissions. Compose mounts this file at /run/secrets/firebase-admin.json. On Linux ensure UID 10001 can read that file, for example using a file ACL. Keep it private.
4. Fill in PUBLIC_BASE_URL, FIREBASE_API_KEY, FIREBASE_PROJECT_ID, CRUX_VAULT_KEY and SUPPORT_EMAIL. Use the existing provider credentials for the services you want. Leave CRUX_DATA and GOOGLE_APPLICATION_CREDENTIALS at their container values. For an empty test database only, generate a fresh vault key with the following command and save its output privately.

       docker run --rm cruxhub-studio:local python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

5. Use a stable public HTTPS origin with no path for PUBLIC_BASE_URL. Configure an HTTPS reverse proxy or a secure tunnel on the host to forward to http://127.0.0.1:8000 while preserving the external Host header. Allow uploads up to 106 MB. Point DNS at that proxy. An old URL that still routes to another server will open the old app. Add the hostname to Firebase Authentication authorized domains and register the exact OAuth callbacks for each provider when the hostname changes. Use /api/social/youtube/callback for YouTube and substitute facebook, instagram, linkedin or threads as appropriate. Keep the application at the domain root.

## Run and verify

    docker compose config --quiet
    docker compose up -d --build
    docker compose ps
    docker compose logs --tail 50 studio
    curl.exe http://127.0.0.1:8000/healthz
    docker compose exec studio python check_setup.py

Use curl instead of curl.exe on Linux. Health checks confirm the process only. Open your public HTTPS URL to test signup, sign-in, the privacy page and a test post. The homepage redirects to the configured public origin. Configuration checks may flag unused providers. Verify Firebase permissions and provider approvals separately. Keep one worker and one instance. Keep the machine on for scheduled delivery.

## Stop or update

    docker compose down
    docker compose up -d --build

The first command stops and removes this container and its temporary media cache. Firestore retains the application records. The second starts a new build. For rollback, stop the new worker before bringing the previous deployment back online.

## Validation

The source passed 91 automated tests using a Firestore emulator and simulated external APIs. The new Python startup script and health command ran locally against an emulator. The homepage, privacy page, JavaScript and health URL returned HTTP 200. The Docker image build and Compose runtime have not been exercised on a Docker engine. Live credentials and public provider flows were not tested.

## Optional AI Studio
See ONEINFER_SETUP.md for server-side OneInfer settings, spending limits, generation and transfer to the existing composer. The feature is disabled without a configured key. Temporary previews are not a durable media library.
