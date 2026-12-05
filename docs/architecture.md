# Application and contracts

`document_review.intake.validate_intake` builds a bounded intake from the same named payload bytes for HTTP and CLI. `document_review.store.Store` handles review operations without Flask. Flask/Jinja, CSS and vanilla JavaScript render the authenticated interface. The browser displays a sanitized PNG with percentage-based highlight coordinates over the image's own bounds. The app preserves rotation metadata and uses the already upright displayed CropBox.

## Interchange

| Contract | Implementation |
|---|---|
| [`router_manifest.v1.json`](../document_review/schemas/router_manifest.v1.json) | The RunManifest envelope and unique string document IDs are validated run-wide. The packet's ID selects the entry whose details and evidence limits are validated. That entry's SHA-256 establishes PDF identity. The raw bytes retain all entries and coordinates. |
| [`review_packet.v1.json`](../document_review/schemas/review_packet.v1.json) | Strict packet metadata and original observations. The raw Manifest and declared PNG digests are checked before intake. An observation points to a source region or records missing provenance. |
| [`approved_document.v1.json`](../document_review/schemas/approved_document.v1.json) | One quality decision, three verified field values and their server-resolved provenance. Source and raw PNG digests, field confirmation IDs and clipped displayed coordinates are included. |

Pydantic validates typed fields. The JSON reader rejects invalid UTF-8, duplicate object keys and nonfinite numbers across the entire run. `x-json-token: integer` marks fields that require a lexical JSON integer. JSON Schema's numeric type system considers an integral decimal such as `1.0` an integer, so Python also checks token types. The Router schema uses `x-unique-by` for run-wide ID uniqueness and `x-selected-document` to describe which definition applies to the entry selected in the separate packet. Python applies those relationships, digest matching, the page sequence and CropBox tolerance. An unrelated sibling can have a larger page or a different processing status.

Page `routing_strategy` is required string metadata such as `auto`. The app preserves the value and displays it under Source files. The region `route` remains a fixed processing enum and appears beside evidence. Evidence eligibility and approval use the existing review rules.

The packet limit is 16 MiB including HTTP framing. The per-input limits are 5 MiB PDF, 2 MiB raw Manifest, 128 KiB packet and 2 MiB for each PNG. The selected document has up to three pages with displayed dimensions through 2,000 pt and at most 250 regions each. The v1 packet has up to 30 observations. The app reads the first 33 PNG bytes to check the header and four-megapixel cap before opening the image with Pillow. A decoded single-frame PNG is verified and re-encoded for display. The store keeps the separately bounded original and display bytes. The selected PDF is opaque to this app.

A supplier renders page rasters from the same PDF bytes, page index and displayed CropBox. Raw and served image digests identify bytes. The app checks geometry and identity and leaves image authenticity unverified. The reviewer visually compares the page evidence and can use the authorized original-PDF attachment. Work independently verifies the selected PDF, unmodified Manifest, raster and overlay together.

## Review and storage

| Current state | Change |
|---|---|
| Intake | A structurally valid packet with matching identity enters `REVIEW_REQUIRED` or read-only `PROCESSING_FAILED`. Rejected input leaves no records or receipts. |
| `REVIEW_REQUIRED` | Operator confirmations with evidence, reason and visual attestation accumulate in the current revision. Three confirmed fields make it `READY_FOR_APPROVAL`. |
| `READY_FOR_APPROVAL` | The operator can update a confirmation. Quality alone can approve after reviewing the full document. Approval stores the decision and immutable JSON together. |
| `APPROVED` | The operator can reopen with a reason. Reopen creates a fresh revision with zero confirmations and preserves all approved history. |
| `PROCESSING_FAILED` | Both roles can read the original attachments and processing reasons. No review actions or approved export are available. |

SQLite WAL, foreign keys, unique keys, a five-second busy timeout and explicit transactions govern persistence. Intake stores source bytes, normalized evidence, proposals and two audit events together. Confirmation rows and immutable audit events preserve the first raw value and its normalized result. Every mutation requires the expected generation and advances it once. Receipt lookup uses actor, operation, document and action key. A matching request returns that receipt before checking freshness. Conflicting keys, stale actions and incompatible transitions return 409. SQLite failures return a retryable 503 with transactional rollback. The test fault callback lives in the Python store constructor and has no runtime request or CLI switch.

`GET /documents/<id>/exports/current` requires the current revision to be approved. The numbered export endpoint reads an explicitly requested approved version. Both require a local signed-in account. Stored exports use sorted UTF-8 JSON with one trailing LF and a strong ETag over the exact stored bytes. Consumers use current for handoff and numbered versions for deliberate audit history.

## Independent Work interoperability

Use a disposable local data directory and rights-cleared original synthetic inputs. The private Router revision for this audit is `55f7be20489ba22730e53c8701e7c609034f5e2d`. Work runs it using the documented command in its private checkout. The reviewer repository uses its outputs as supplied artifacts.

```bash
uv run --no-sync python -m scripts.fixtures work/audit-inputs --set controls
uv run --no-sync python -m scripts.fixtures work/audit-holdout --set holdout
sha256sum work/audit-inputs/{native,scanned,rotated,corrupt}/source.pdf
pdfinfo -box work/audit-inputs/rotated/source.pdf
pdftotext -layout work/audit-inputs/scanned/source.pdf -
```

1. On the Work side, run the pinned Router against the native bordered table, scanned hidden layer, rotated/cropped holdout and corrupt PDF. Record source and raw Manifest hashes, the selected ID, status, page number, displayed dimensions, rotation, bbox, route and region class. Retain the output Manifest exactly as emitted. The selected PDF digest must match the bytes sent to the reviewer.
2. For each usable selected page, create an unannotated raster from the same PDF. The CLI flags below select the first page, which is index 0 in JSON, and render its displayed CropBox at 144 DPI. Use `page_1.png` for JSON page number 1. Compare visual landmarks and the expected pixel rectangle. For the authored holdout's control bbox `[65,50,195,100]` and 650 × 500 pt at 2×, the rectangle is `[130,100,390,200]` on a 1300 × 1000 PNG. Actual Router bboxes may differ. Project the actual bbox by the measured raster scale and compare it with the UI overlay on the same landmarks.
3. Make an operator-supplied `packet.json` using the contract. Choose the selected document ID, add the raw Manifest and PNG SHA-256 values, and record independently transcribed observations with existing page and region references. `fixtures/success/packet.json` gives the shape. A genuinely failed selection can have zero pages and empty image and observation arrays. A raw Router failed entry with a 64-zero SHA or absent/malformed/mismatched SHA must return 422 with no intake record. Use the checked-in matching-digest corrupt fixture as the synthetic control if the real Router only emits the sentinel for that failure.
4. Sign in and verify the original PDF attachment matches the sent bytes, the named raster digests match, the overlay follows the displayed CropBox without another rotation, and the human visual attestations are separate. Repeat with an intentionally unrelated raster of compatible dimensions and its recomputed PNG digest in a fresh store. Byte checks can pass for that control. Record the visible mismatch independently and check the same original PDF attachment.
5. Record the observed results for the real Router and the selected provenance together. Codex's [local results](acceptance.md) cover the synthetic app contract.

For the correction rerun, Work supplies the unmodified Manifest with `auto`, the native table and caption, hidden OCR, in-bounds rotated CropBox, healthy selection in a partial run with an oversized unselected sibling, matching-digest corrupt/failed pages and the PDF-identity sentinel. The independent holdout expects `PO-2026-0097`, `QA780` and `2375.000 kg`, with real region `p1-table-01`, bbox `[60,142,552,292]` and 2× raster rectangle `[120,284,1104,584]`. Keep the older out-of-MediaBox CropBox with inconsistent raster dimensions as a geometry-rejection control. Work records the results independently on the corrected head.

```bash
# Run in the independent audit environment using its installed Poppler.
mkdir -p work/audit-packet
cp work/audit-holdout/holdout-rotated/source.pdf work/audit-packet/source.pdf
pdftocairo -f 1 -l 1 -singlefile -cropbox -r 144 -png work/audit-packet/source.pdf work/audit-packet/page_1
# Place the unmodified Router manifest.json and Work's packet.json alongside those files.
sha256sum work/audit-packet/{source.pdf,manifest.json,page_1.png}
uv run --no-sync python -m document_review init-demo --data-dir work/audit-store
uv run --no-sync python -m document_review import-packet --data-dir work/audit-store --packet-dir work/audit-packet
uv run --no-sync python -m document_review serve --data-dir work/audit-store --port 8000
```
