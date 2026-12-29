# CruxHub AgentWorks integration — content generation

## Configure
Keep your existing Firebase, social OAuth and encryption environment variables / credentials unchanged.

1. In OneInfer, switch to the CruxHub organization and the project containing the 13-node workflow.
2. Ensure the **CruxHub Social Media AI Agent** webhook is saved, published/activated for external POST requests, and generates drafts only. No publishing node.
3. Copy its full private HTTPS webhook URL (not the console editor URL and not the bare model API key).
4. In the server's existing .env (or deployment secret settings):
   ```env
   ONEINFER_WORKFLOW_URL=
   ONEINFER_WORKFLOW_TOKEN=
   ```
   Paste your URL after the equals sign. The second line is optional: only fill it if the webhook requires an Authorization: Bearer token. If it uses another authentication scheme, confirm the exact header before using this adapter.
5. Restart the app. Rebuild the container if using Docker. Existing direct model settings are not used while a workflow URL is configured. No separate direct inference key or model IDs are required by this mode. OneInfer must still have permission and credits to execute the workflow. Do not commit the private URL or tokens.
6. Open AI Agent, send a text request, review the results. Use Compose to add media for Instagram/YouTube. Existing LinkedIn, Telegram and Threads accounts can receive adapted text after you explicitly select them; the workflow currently generates only Instagram, Facebook and YouTube variants.

## Testing and expected API contract
The user's manual workflow test used the POST body:
```json
{"prompt":"Create professional English social media content for CruxHub Solutions","platforms":["instagram","facebook","youtube"]}
```
The adapter expects the final structured JSON object, directly or nested inside a data/result/output/body/response/final_output/outputs/text field or a "Return Text" node entry, as an object or a JSON string. If a reply cannot be used, the server log lists its field names and types (no values):
```json
{
  "status":"success",
  "generation_type":"content",
  "topic":"CruxHub Solutions",
  "platforms":["Instagram","Facebook","YouTube"],
  "published":false,
  "content":{
    "instagram":{"caption":"Example caption","hashtags":["CruxHub"]},
    "facebook":{"post_text":"Example post","hashtags":["CruxHub"]},
    "youtube":{"title":"Example title","description":"Example description","tags":["CruxHub"]}
  }
}
```
This contract reflects the manual test, not a verified external webhook response. The live endpoint may instead return a queued execution/run ID or need different authentication. In that case, do not guess a polling URL or retry blindly; inspect the exact response and configure a final-response webhook or obtain its documented authenticated run-result endpoint.

Run locally:
```bat
python check_workflow.py
python check_workflow.py --run
```
The first command validates configuration without making a request. The second makes one live workflow call (may consume organization credits); it does not publish or print credentials. Run inside the configured Python environment. If successful, test the dashboard itself. The app's existing per-user and global generation quotas still apply to dashboard requests; the standalone smoke test is an administrator-only local check and bypasses those application quotas.

## Behavior
- The agent remains a chat interface with temporary one-hour history and separate conversations. Up to two preceding text turns may be included in the prompt for follow-up context.
- Workflow mode does not send uploaded image/video bytes or frames, nor social account tokens, to OneInfer. Describe your media in the prompt. Use existing attachments for publishing manually.
- Only caption/title/hashtags/keywords are imported. Image/video generation remains pending, and no direct model fallback occurs when a workflow URL is configured.
- The workflow's supported media branches may return content concepts; actual media generation is not imported by the adapter.
- For any publishing action the user must select the destinations and confirm. YouTube requires an MP4 and Instagram requires an image or video. YouTube keywords are displayed separately; the existing composer has no separate YouTube tags field.
- External webhook authentication and response timing still need real testing. There is no auto-retry of webhook POSTs; the client allows up to 180 seconds of response inactivity. Code handles invalid configuration, access/credit/rate-limit errors, timeouts, invalid output, and run receipts that lack final output.

## Result callback (webhook answers HTTP 202)
1. Set `ONEINFER_CALLBACK_SECRET` on the server to a random value of 16+ characters and redeploy.
2. In the workflow, add an HTTP Request node on the text route: POST `<PUBLIC_BASE_URL>/ai/workflow-callback`, header `X-Crux-Callback: <the same value>`, JSON body `{"request_id": <webhook body.request_id>, "result": <the Return Text output object>}`.
3. Image and video: set `ONEINFER_IMAGE_ENABLED` / `ONEINFER_VIDEO_ENABLED` to `true` or `false`. The webhook body carries `image_enabled` and `video_enabled`; the workflow must use them. Media results add `"media": {"type": "image" or "video", "url": "https://..."}`.
4. Keep the Return Text node. The app waits up to 180 seconds for the callback; it does not repeat the webhook POST.

## Chat replies
For conversation the workflow returns `{"status":"success","generation_type":"chat","reply":"...","published":false}`. Content results may also carry `reply` and a `recommendations` list, and only the platforms the user asked for.
