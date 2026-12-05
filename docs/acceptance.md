# Acceptance results

## X3 dependency verification

The Pillow security update starts at `0a626fc5c9ffaa610820d4784b04449a9318d902`. Work independently passed X1, X2, X4, E and J on that candidate and will repeat J on the final head.

The existing offline cache lacked the Pillow 13.0.0 artifacts. After verifying the Work-supplied bootstrap checksum, the task seeded its existing uv cache and kept runtime networking disabled. With uv 0.9.21 on CPython 3.12.14 and Linux x86_64, `uv lock --offline --upgrade-package pillow`, `uv sync --offline --locked --extra dev` and `uv pip check --python .venv/bin/python` all exited 0. The installed distribution and Python import both reported Pillow 13.0.0.

The [lock](../uv.lock) retains the official PyPI registry and Linux x86_64/Python 3.12 artifact coverage. The CPython manylinux wheel's SHA-256 is `42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca`. Parsed lock comparison confirmed that all 22 other third-party package records are identical to the starting commit. [Pillow distribution files](https://pypi.org/project/Pillow/13.0.0/#files) · [Release notes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html) · [Security advisory](https://github.com/advisories/GHSA-5xm2-6676-qcp9)

Regeneration under the locked Pillow 13.0.0 environment matched all seven tracked success and blocked fixture files byte for byte. The PDF, Manifest and PNG digests referenced by the evidence and approved sample also matched. [Fixture and evidence provenance](evidence/README.md)

| Command | Passed | Failed | Skipped | Time |
|---|---:|---:|---:|---:|
| `uv run --no-sync pytest -q -m 'not browser'` | 129 | 0 | 0 | 35.64 s |
| `uv run --no-sync pytest -q -m browser` | 4 | 0 | 0 | 10.19 s |

Both commands exited 0 on 5 December 2026. The Chromium suite used `/usr/bin/chromium`, Debian Chromium 156.0.8078.79, at 1440 × 900 and 390 × 844. Benign PNG controls confirmed that the image-size cap rejects an oversized static PNG with 413 before opening the decoder. Invalid and short headers were rejected before opening, a normal animated PNG was rejected, and an image at the pixel limit retained its supplied bytes and digest with metadata stripped from the served copy.

## Correction verification

Work recorded the original audit at `ad296c862cbbce44273966cd99826680a9266f70` as FAIL. The results in this section record the ensuing synthetic correction run on the prior Pillow 11.3.0 lock.

On 5 December 2026 a clean worktree ran `bash scripts/setup.sh --offline` with uv 0.9.21 and the existing lock, SHA-256 `69f19375cbbd04608d2096206981a1372769c779d80a89bbbdc677daab78670c`. Both locked sync and dependency consistency exited 0 on Debian 13 Linux x86_64, CPython 3.12.14 and SQLite 3.53.1. The resolved binary was `/usr/bin/chromium`, Debian Chromium 156.0.8078.79, used through `CHROMIUM_EXECUTABLE` because managed Chromium was unavailable locally. `uv run --no-sync pytest -q --durations=6` exited 0 with **133 passed, 0 failed** in 47.34 seconds. This includes 129 regression checks and four real Chromium checks at 1440 × 900 and 390 × 844. The browser checks observed no external requests. Schema regeneration and fixture regeneration agreed byte for byte with the checkout. The updated raw digests are recorded alongside the [browser evidence](evidence/README.md).

| Audit item | Observed result |
|---|---|
| X1 | Multipart HTTP and the installed CLI imported `auto` and a second string profile label. The original PDF, Manifest and PNG matched their authenticated attachments and the stored page strategy and region route matched the source. Matching-digest corrupt selections with a failed `auto` page stayed read-only, with their original attachments and current export 409. Unknown region routes, missing or non-string page strategies and invalid geometry returned 422 with zero writes. |
| X2 | The synthetic 612 × 792 pt selection imported from a partial run with a 2,400 × 540 pt same-name sibling and a failed sibling. Selecting the wider PDF returned 422. The suite checked inclusive 2,000 pt and rejected over-limit geometry, bad page index/count, duplicate IDs, wrong hashes and the selected zero sentinel with a healthy sibling present. A CropBox/raster mismatch returned a controlled 422. |
| X3 | A valid oversized static PNG returned 413 before `Image.open`. Short and invalid headers bypassed the decoder. A tiny ordinary APNG was rejected, and a 4,000,000-pixel static PNG kept its raw bytes, digest and dimensions and stripped display metadata. The prior task cache blocked the dependency upgrade at that stage. [Pillow 13.0.0 verification](#x3-dependency-verification) |
| X4 | The model and the published Draft 2020-12 schema rejected `0.000` and accepted `0.001`, `1250.000`, `2375.000` and `999999999.999`. The independent jsonschema 4.26.0 validation also checked the selected-document schema reference and the positive range and precision. Historical approved JSON bytes and the strong ETag stayed identical through reopen and reapproval. |

The app-owned native letter fixture has its own bordered table, caption and authored synthetic human-transcription values. It delivered `PO-2026-0061`, `QA670` and `1875.000 kg`, returned 409 for current during reopen, then delivered revision 2 while preserving revision 1 bytes and ETag. The separate, compatible unrelated-raster control still passed when its new SHA-256 was declared. Its UI identified image authenticity as unverified, retained the distinct visual attestation and exposed the authenticated original-PDF attachment. Work's [J procedure](architecture.md#independent-work-interoperability) covers the independent Router holdout.

## Original A–J synthetic acceptance

Tested on 5 December 2026 from a clean Git worktree on Debian 13 Linux x86_64, CPython 3.12.14, SQLite 3.53.1 and uv 0.9.21. The Work-provided uv cache supplied the exact checked-in lock offline. Access to that preloaded cache was granted to the test command. The Chromium suite used the preinstalled Debian Chromium 156.0.8078.79 through `CHROMIUM_EXECUTABLE`. No package or browser downloads took place in the task shell. The CI target is Ubuntu 24.04 with the Playwright-managed browser.

`uv run --no-sync pytest -q --durations=6` passed **95 tests** in 35.32 seconds. That includes 91 regression checks and four Chromium checks. The CLI smoke test initialized and reused a store, imported both checked-in inputs and reported the expected statuses. Regeneration matched the checked-in fixture bytes. The browser checks observed no external requests.

| ID | Observed outcome |
|---|---|
| A | Successful intake created revision 1 in `REVIEW_REQUIRED`. Reopened store preserved the original PDF, packet, Manifest, raw PNG, prepared raster and hashes. All three confirmations were required. |
| B | Duplicate basename entries stayed distinct by ID and PDF bytes. The rotated fixture selected the intended SHA and rendered `[65,50,195,100]` to `[130,100,390,200]` in image pixels at both viewports. Duplicate IDs/references, wrong image hashes, invalid numeric tokens, nonfinite JSON and invalid geometry returned 422 without writes. A compatible unrelated raster passed after its hash was declared. The UI stated image authenticity was unverified and exposed the authenticated original PDF. |
| C | Missing value/evidence, unsupported unit, grouped duplicate values, conflicting proposals and uncertain regions displayed specific reasons. Invalid source evidence left no writes. The uncertain Text/Table source was confirmable with correct evidence and explicit visual attestation. |
| D | Operator changed the observed `1.250 kg` to printed `1.250 tonne`. Quality approved a stored JSON record with `PO-2026-0042`, `TH550` and `1250.000 kg`. The raw proposal remained visible. |
| E | Matching-digest corrupt PDF, partial document and a selected non-OK page became read-only processing failures. The 64-zero, absent, malformed and mismatched PDF digests and malformed Manifest returned 422 with no intake artifacts or events. An OK selection in a partial aggregate run entered review. |
| F | Reopen reset confirmations and returned 409 for current. Historical v1 bytes and strong ETag stayed identical after restart and v2 approval. Revision 2 used different confirmation and decision IDs and exported the same confirmed mass. |
| G | Exact intake and normalized action replays returned original receipts after later changes. Key/content conflicts and stale generations returned 409. Two actions racing on a generation committed one mutation. Injected intake, confirmation, approval and reopen failures rolled back fully and successful retries persisted. |
| H | Unauthorized reads returned 401. Wrong-role and missing-CSRF requests returned 403. Executable-looking input was escaped. Authenticated downloads used attachment responses and verified digests. |
| I | Chromium at 1440 × 900 and 390 × 844 completed multipart import, visual correction, approval and download, blocked export and reopen. Keyboard focus reached the evidence, the overlay aligned and the page stayed within each viewport width. |
| J | The original synthetic run left J for Work's separate audit. Work passed J on the corrected candidate and will repeat it on the final head. [Independent Router procedure](architecture.md#independent-work-interoperability) |

The 30-packet run covered ten native, ten scanned and ten rotated layouts. It checked 26 approvals, two matching-digest corrupt PDFs and two partial cases. It compared independent authored values, pixel rectangles and blocked reasons. The mass check independently moved three decimal places from tonne to kg. This run took 2.75 seconds in the suite above.

Poppler 25.03.0 rendered each available PDF CropBox to 1300 × 1000. The native, scanned and rotated PDF renders were visually compared with their independently drawn supplied PNGs. The scanned PDF carried one raster and extractable hidden text. The rotated PDF kept nonzero CropBox offsets and rotation 90° in the raw PDF while its landmarks remained upright in the supplied image. The [screenshots and export sample](evidence/README.md) identify their source tree and fixtures.

## Independent release verification

The independently audited application candidate was `067ab1a9501c711278912445a1619e70b8890d94`, tree `f4f94504a34a95a5fdab4c4df9da775ca06d8cd8`. Work installed the checked-in lock with uv 0.9.21 and CPython 3.12.16 on Linux x86_64 with glibc 2.41. The installed Pillow import and distribution metadata both reported 13.0.0. Installed dependency consistency passed. All seven tracked synthetic fixtures regenerated byte-for-byte, including their declared digests. All 129 regression tests and four actual Chromium tests passed. PNG checks covered pre-decode bounds, malformed and multi-frame rejection, original bytes and stripped display metadata using benign test inputs. See the [candidate CI](https://github.com/mahdi-gholampour/Enterprise-Document-Review/actions/runs/47530650746).

### Real Router interoperability

A private, read-only run of Router baseline `55f7be20489ba22730e53c8701e7c609034f5e2d` generated the original v1 Manifest on wholly synthetic PDFs. The reviewer used the unchanged Manifest, matching PDF and raw PDFium raster rendered from the matching page. The audit repeated the workflow on the application candidate above with Pillow 13.0.0 and Chromium 158.0.8127.0. Sources covered native tables and captions, hidden OCR, in-bounds CropBox with page rotation, a partial multi-document run and a corrupt PDF with identifiable source bytes.

| Independent holdout | Observed |
| --- | --- |
| Review values | A purchase operator manually transcribed `PO-2026-0097`, `QA780` and `2.375 tonne`, verified the region and recorded reasons. An independent quality reviewer approved the record. The exported `approved_document.v1` validated and reported `2375.000 kg`. |
| Evidence geometry | Region `p1-table-01`, box `[60,142,552,292]` pt. The expected 2× raster rectangle was `[120,284,1104,584]` px. |
| Desktop, 1440 × 900 | Measured overlay `[120.00,283.98,1103.97,583.97]` px. |
| Mobile, 390 × 844 | Measured overlay `[119.97,283.95,1103.92,583.93]` px. |
| Reopen and reapprove | Reopening returned HTTP 409 for the current export. The first export stayed available with identical bytes and ETag through reopening and the second approval. |
| Negative controls | Out-of-MediaBox CropBox and an invalid input identity returned HTTP 422 with zero writes. Selecting a valid document alongside an unselected 2400-point page succeeded. Selecting the oversized document failed. A genuine failure with matching source digest remained readable as `PROCESSING_FAILED`. |

Router supplied routing and geometry. Field values came from human transcription. This is a compatibility result on synthetic documents, with no recognition accuracy or deployment claim. Private Manifests and private source PDFs are outside the evidence committed here.

### Separately released Router source

The separate [PDF Router 7.4.0 structural source release](https://github.com/mahdi-gholampour/Enterprise-Document-Review/releases/tag/router-structural-v7.4.0) includes a [direct download](https://github.com/mahdi-gholampour/Enterprise-Document-Review/releases/download/router-structural-v7.4.0/pdf-router-structural-7.4.0-55f7be2.tar.gz), file-by-file provenance, hashes, notices, reproducible commands and generated samples. It preserves 34 baseline modules, seven baseline test files and the v1 JSON Schema. Its own clean CPU test passed 27 tests and ran four successful synthetic pages plus an intentional failure without PyMuPDF. Its rights and scope are documented inside the download.
