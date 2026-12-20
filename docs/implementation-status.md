# Verification log

| Check | Evidence and outstanding work |
|---|---|
| C0 Setup | Independent Git root, Python 3.12 and uv lock. Ruff format and lint, mypy and one offline installation test passed on Windows. |
| C1 Domain | 22 pytest cases passed, including JSON Schema round trips and integer property oracle. Repeat delivery belongs to C5. |
| C2 CLI | 27 tests passed including renamed independent PDFs, changed products, process restart, lease fencing and replay. CLI clean PDF gross 126.95. Fixed 90/30 split in data/manifest.json. |
| C3 Documents | 39 tests passed on Windows, including real Tesseract 5.5.4 scans, mixed PDF, JPEG and rotation. See documents.md. |
| C4 Classification | 8 focused model tests passed with a simulated Converse client. Real Bedrock remains unverified. |
| C5 API | 51 pytest cases passed. Newman local collection passed 12 assertions on a separate loopback server with the real worker. |
| C6 Browser | Static Next build, TypeScript and two Chromium scenarios passed at 1440 and 390 px. Review screenshots and recording in docs. Full usability matrix pending. |
| C7 Infrastructure | Four emulator, synthetic event and CDK tests passed including synthesis. Linux ZIP integrity passed. Cloud behavior remains unverified. See aws.md. |
| C8 Live | Offline holdout measured at b446406. 21 correct completions, nine held and no wrong completions in 30. Live model, sandbox, cost approval and deployment pending. |
| C9 Handoff | Pending isolated clone, demo and CI verification |

Docker and AWS CLI were unavailable on the initial Windows host. No live service has been verified.
