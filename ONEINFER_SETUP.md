# Direct model mode (legacy)

For the CruxHub AgentWorks workflow integration, see AGENTWORKS_SETUP.md. When ONEINFER_WORKFLOW_URL is set, no direct model calls are made.

# AI Studio · OneInfer setup

This update extends Cruxhub Studio; original six-platform OAuth callbacks and Firebase data format are unchanged. AI Studio uses OneInfer for writing, image generation and video generation. It never publishes by itself.

## 1. Configure OneInfer
1. Sign in at https://oneinfer.ai/ and obtain an API key from your account. Verify that the account has credits, and that the selected models are available. Model availability and actual billing are controlled by OneInfer.
2. In your existing private .env (or server environment variables), add the following. Do not replace your whole .env or change CRUX_VAULT_KEY. Never commit the key to Git.

       ONEINFER_API_KEY=your_actual_key
       ONEINFER_TEXT_PROVIDER=
       ONEINFER_TEXT_MODEL=google/gemini-3.1-flash-lite
       ONEINFER_IMAGE_PROVIDER=
       ONEINFER_IMAGE_MODEL=google/gemini-3.1-flash-image
       ONEINFER_VIDEO_MODEL=google/veo-3.1-lite
       ONEINFER_DAILY_LIMIT=20
       ONEINFER_USER_DAILY_LIMIT=3
       ONEINFER_VIDEO_DAILY_LIMIT=5
       ONEINFER_ALLOWED_EMAILS=

   **Important migration:** replace the five existing model/provider entries in your private .env or deployment environment. Keeping old values will keep the old models. Preserve all other credentials and settings.
   
   **Gemini 3.1 Flash-Lite:** this model is routed by OneInfer and uses the OneInfer balance, as documented in its model quickstart. No separate Google provider key is specified for this model. The old Gemini 3 Flash override still requires a Google provider key.
   
   **Nano Banana 2:** OneInfer model ID is google/gemini-3.1-flash-image; the documented request uses size auto, standard quality and one image. The requested aspect ratio is included in the prompt, not guaranteed by the provider. Review framing before publishing.
   
   **Veo 3.1 Lite:** use google/veo-3.1-lite. Based on Google's native model capabilities, this release conservatively offers 4, 6 or 8 seconds, portrait 9:16 or landscape 16:9, 720p, with optional audio. The OneInfer example includes camera_fixed=false and service_tier=default; both are sent. Unsupported settings are rejected before paid inference. Images continue to offer square as well. The default duration is 4 seconds to limit testing cost. OneInfer documents multiple audio/no-audio rates depending on request configuration, so check current usage and prices. Images are normalized to JPEG; videos must be MP4 and within the 50 MB preview limit. No new OAuth scopes.
   
   Model-specific references:
   - https://oneinfer.ai/models/google/gemini-3.1-flash-lite
   - https://oneinfer.ai/models/google/gemini-3.1-flash-image
   - https://oneinfer.ai/models/google/veo-3.1-lite
   - https://docs.cloud.google.com/gemini/platform/models/veo/3-1-generate?hl=en
   
   Legacy model overrides are still possible via environment settings; no automatic paid fallback is made. An unavailable model or missing key can still cause a provider error.

3. For an initial test, set ONEINFER_ALLOWED_EMAILS to your verified Studio email. A comma-separated list restricts access to those users. An empty list permits every signed-in verified user to generate. A generation normally makes one chat request and, for image/video, one media request. The configured limits count requested jobs, not currency or exact token usage; failed jobs can consume credits. Set provider-side spending limits separately if available. Quotas reset at midnight UTC. Set ONEINFER_VIDEO_DAILY_LIMIT=0 to disable video. Set ONEINFER_DAILY_LIMIT=0 or remove the key to disable generation.

## 2. Update and start
Preserve your existing .env, Firebase JSON secret, Firestore project and CRUX_VAULT_KEY. Copy *all* source files from this Studio folder to your existing project (including ai_agent.py and static/agent.js, static/agent.css). If using Docker with a live project, stop any other publishing worker using the same database before starting this one.

    docker compose up -d --build
    docker compose ps
    docker compose logs --tail 80 studio
    curl.exe http://localhost:8000/healthz

Use your configured public HTTPS origin to open the dashboard. Localhost is only the health check when the app expects a different public origin. See DOCKER.md for Firebase Admin JSON setup, HTTPS forwarding and secret mounting. Do not run a second scheduler pointed at the production database.

## 3. Chat and publish
- Sign in to a workspace and open **AI Agent**. Type a message, then press Enter or Send. Shift+Enter adds a line break.
- Confirm OneInfer credit usage once per workspace session; subsequent messages are sent directly. Every message may consume credits. The agent interprets the prompt, answers questions, or creates a text post, image or video. Specify tone, aspect ratio, duration or language in the message itself. Video is subject to the configured model settings and daily video limit.
- Follow up in the conversation (for example, "Make the caption shorter" or "Regenerate the image in landscape"). The model sees up to five previous completed turns from the selected chat within the current workspace. Media revisions regenerate from the description, not the previous image pixels.
- Each creative appears in its own conversation turn. Use **Review & publish** to edit the content, select accounts, set YouTube options if needed, and confirm publishing. Choose **Schedule / advanced edits** to transfer it to Compose.
- Use **New chat** to start an independent thread, open **Chat history** inside the AI Agent page to reopen a recent chat or search prompts and replies in the current workspace. Collapse the desktop sidebar to icons with its toggle; on mobile it opens as a drawer.
- Nothing is automatically published. Conversation results are temporary: the process retains them for about an hour after completion. Download media or save a post if you want to keep it. YouTube supports video uploads; Instagram requires media. Existing platform approval and publishing limits still apply.

### Attach a photo or video
- Click **+** beside the prompt (or drag one supported file onto the prompt). Preview and remove it before sending. Accepts JPG/JPEG, PNG, WEBP up to 20 MB, or MP4 up to 50 MB. Empty, unsupported or corrupted files are rejected server-side before generation quota is used.
- Ask the agent to describe the uploaded media, write a caption or create a new creative inspired by it. Sending a file without text requests a caption. The attachment is displayed in the chat. For a post using the upload, choose Review & publish or Review uploaded media.
- Photos are normalized to JPEG. Video reference analysis sends up to four frames sampled at 0, 3, 6 and 9 seconds, when present; the MP4 itself is retained for publishing. Audio and the rest of the timeline are not analyzed. Uploaded files are temporary and workspace-private.
- The multimodal chat request uses OpenAI-style image_url data-URI parts. OneInfer's model catalog lists image input support, but the public chat request schema does not demonstrate this particular wire format. Live support depends on the deployed provider/model/key; no live vision requests were made during testing. If OneInfer rejects it, the app keeps the validated upload available for manual captioning and publishing. Never silently fall back to pretending the AI viewed the attachment.
- Media regeneration uses a description inferred from the visual reference; it is not exact image-to-image, video-to-video editing or audio transcription. Subsequent text-only messages use conversation text context, not the previously uploaded pixels. Reattach the media to analyze it again.

## 4. Errors and limits
- Unconfigured key: generation is disabled, existing social functions continue.
- Auth/permission errors: verify OneInfer key, model and account access, including provider credentials only if the configured model requires them.
- Credits/rate errors: check the OneInfer credit balance/usage; wait if rate-limited.
- Provider timeouts: check provider usage before requesting a new generation. There is no automatic paid retry. A completed text brief is kept if media generation fails.
- Jobs are process-local and bounded (two active jobs globally, one per user, at most 24 retained results). A restart loses temporary results; save a draft or download the result to retain it. A generation may take several minutes. Unimported results expire after an hour. Daily per-user/global counters are persisted in Firestore under cruxhub_private/studio_v1/ai_usage; the expireAt field supports an optional operator-managed TTL policy (Firestore TTL may require billing). They contain only usage counts, expiry and internal numeric user identifiers in document IDs, not prompts or social tokens.
- Review the updated privacy and terms before public rollout. Do not enter sensitive data in prompts.

API references:
- https://oneinfer.ai/docs/api/ula-auth
- https://oneinfer.ai/docs/api/chat-completions
- https://oneinfer.ai/docs/api/generate-image
- https://oneinfer.ai/docs/api/generate-video

No live OneInfer credentials are included. The included tests simulate API responses without using credits.

## Validation performed for this release
- 112 automated Python tests passed with a disposable Firestore emulator. Coverage includes the exact new model IDs, request payloads, Veo duration/aspect-ratio rejection, legacy override, provider error paths, user/workspace isolation, daily quotas, and existing social logic.
- Chromium browser smoke test with mocked API responses passed model labels, dynamic Veo controls, image preview and transfer, video preview and MP4 transfer to YouTube composer, no automatic publishing, and mobile layout.
- Python compilation and JavaScript syntax checks passed. Live paid OneInfer calls, Docker engine startup on your computer, and publication to real social accounts were not tested. Provider access, quotas and media availability may still cause errors.
