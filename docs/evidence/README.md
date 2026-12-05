# Browser evidence

Captured during the passing real Chromium correction run on 5 December 2026. The tested application tree is `b8a531699625a0522451493a0505b73ec67ba545`, recorded at local capture commit `2bed98a46b5dc2d321ed77bcbe5799d101d18afd` and GitHub source commit `693097df454b9ec57714314ac4ccedb6cf7c9cd6`. The subsequent evidence commit refreshes these records and acceptance documentation. Screenshots use the system Chromium 156.0.8078.79 at 1440 × 900 or 390 × 844 with a temporary local store and original synthetic inputs.

| Observed state | Desktop | Mobile |
|---|---|---|
| Operator confirmed the corrected tonne value | [Corrected review](review-corrected-desktop.png) | [Corrected review](review-corrected-mobile.png) |
| Quality approved, with the printed mass table highlighted | [Approved review](approved-desktop.png) | [Approved review](approved-mobile.png) |
| Matching-digest corrupt PDF remained read-only with delivery blocked | [Blocked review](blocked-desktop.png) | [Blocked review](blocked-mobile.png) |

[Expected approved JSON](expected-approved.v1.json) is the exact downloaded record from the successful desktop flow with the fixture-only inputs and generated document, decision and confirmation IDs. It carries the normalized `1250.000 kg` and raw evidence digest. The sample contains only delivery fields and does not include credentials, direct source contents or private data.

| Input | SHA-256 |
|---|---|
| [Success PDF](../../fixtures/success/source.pdf) | `3b787bd48d5c71e6b7ae3011dd9ee410915fa78d9fa679ba2225a89e9bb45169` |
| [Success Manifest](../../fixtures/success/manifest.json) | `ea8f538fbbe120cf03f814106476616b218922eee2d2c14dba5920890267c47b` |
| [Success packet](../../fixtures/success/packet.json) | `5395952dfb4109da006c4c456c586b0eda0dd7101833e2af8355b4989314f5d5` |
| [Success PNG](../../fixtures/success/page_1.png) | `8b737dd52e60074ad26da5cd377d500f2ea69c3cc552651f4667aff5622f9d6c` |
| [Blocked PDF](../../fixtures/blocked/source.pdf) | `101321745ffb7eb043b3d1921a5d0354eed1cf42f0c69ea2d2edd5d48e3804f4` |
| [Blocked Manifest](../../fixtures/blocked/manifest.json) | `fb94be4880f7e7af767f961a84aec6c3f735c62931b3fee761acf707a379230d` |
| [Blocked packet](../../fixtures/blocked/packet.json) | `73a37c02b03dbaec55cf5812bb41525731a4419714d6c66c18677b15568bb8dd` |
| [Approved sample](expected-approved.v1.json) | `9f5c7cfb6fab57111d03398a832d5e1f70bdb440a2162b80872fbfc86f92fbb7` |

```bash
export CHROMIUM_EXECUTABLE="$(command -v chromium)"
REVIEW_EVIDENCE_DIR=work/captures uv run --no-sync pytest -q -m browser
```
