# Integration test report

- 133 backend tests passed using a disposable Firestore emulator, including nine new workflow adapter/API tests.
- Mocked Chromium browser test passed: three platform variants, explicit publish confirmation, Facebook text queued, YouTube text transferred to Compose without publication, chat history search, new chat, mobile width.
- JavaScript syntax checks and Python compilation passed.
- Docker explicit COPY list and .dockerignore allowlist include workflow_agent.py and check_workflow.py.
- Live external OneInfer webhook and real social publishing were not tested. The private webhook URL is not included. Live testing requires the activated webhook and appropriate OneInfer organization access and credits. See AGENTWORKS_SETUP.md; run receipts without final JSON require the verified external run-result contract.
