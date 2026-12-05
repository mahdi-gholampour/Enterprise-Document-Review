# Enterprise Document Review

A local reviewer for steel purchase specification certificates. A purchase operator verifies the purchase order ID, grade and mass against page evidence. A quality reviewer makes the handoff decision and can download the approved JSON. The identifiers and mass rules are demo data rules. The workflow qualifies fields for handoff. Product conformity, plant deployment, recognition accuracy and ERP validation are outside its scope.

[Application and contracts](docs/architecture.md) · [Acceptance results](docs/acceptance.md) · [Evidence and export sample](docs/evidence/README.md) · [Dependency and asset inventory](docs/inventory.md)

## Run locally

The independently verified setup uses Linux x86_64 with glibc 2.28 or later, CPython 3.12, uv 0.9.21 and Chromium. The locked Pillow 13.0.0 x86-64 wheel has manylinux glibc 2.27 and 2.28 tags. Other native platforms were outside the release verification. Work provisions uv and its package cache before a network-isolated task. Exports from that setup shell need to be set again in the task shell.

```bash
export TZ=UTC PYTHONUTF8=1 UV_PYTHON_DOWNLOADS=never
export PATH="$HOME/.local/share/hire-document-review-tools/uv-0.9.21/bin:$PATH"

# Connected setup or CI with the checked-in lock
bash scripts/setup.sh

uv run --no-sync python -m document_review init-demo --data-dir .instance
uv run --no-sync python -m document_review serve --data-dir .instance --port 8000
```

With a preloaded cache, use `bash scripts/setup.sh --offline` instead of connected setup. Both commands check installed dependency consistency. The app binds to `127.0.0.1:8000` with debug off. Open [localhost:8000](http://127.0.0.1:8000) from the same computer. Go to Sign in from the 401 page. Initialization prints one random password for each of `purchase_operator` and `quality_reviewer` on first initialization. Keep them locally. Initializing again retains the existing accounts and data.

1. Sign in as the purchase operator. Import the four files in [fixtures/success](fixtures/success/) or use the local CLI below. The supplied synthetic observations include `1.250 kg`. The table shows `1.250 tonne`.
2. Inspect the PDF and relevant page region. Confirm the PO and grade, correct the mass unit to `tonne`, and record a reason and visual attestation for each field.
3. Sign in as the quality reviewer, inspect the evidence and confirmations, and supply a whole-document attestation and reason. Download approved JSON with `PO-2026-0042`, `TH550` and `1250.000 kg`.
4. As the purchase operator, reopen the approval with a reason. The historical download remains available. The current download becomes available again after three new confirmations and a new quality decision.
5. Import the three files in [fixtures/blocked](fixtures/blocked/) to see a read-only record for a deliberately truncated PDF with a matching selected digest.

```bash
uv run --no-sync python -m document_review import-packet --data-dir .instance --packet-dir fixtures/success
```

The folder accepts only `packet.json`, `manifest.json`, `source.pdf` and the declared `page_<page_number>.png` files. The trusted local CLI records `local_cli_operator` and uses the same validated intake as the UI. Reimport of the exact file set returns the original receipt.

## Verify

```bash
# Use this only when system Chromium supplies the network-isolated browser.
export CHROMIUM_EXECUTABLE="$(command -v chromium)"
uv run --no-sync pytest -q

# Rebuild the checked-in synthetic inputs and generate the larger set.
uv run --no-sync python -m scripts.fixtures work/checked-in
uv run --no-sync python -m scripts.fixtures work/batch --set batch
uv run --no-sync python -m scripts.fixtures work/holdout --set holdout
```

The tests prefer an installed Playwright-managed Chromium. The browser suite fails if neither a managed browser nor the specified system executable is available. Ubuntu 24.04 CI installs Chromium and its OS dependencies using `uv run --no-sync python -m playwright install --with-deps chromium`. The [acceptance results](docs/acceptance.md) identify the environment and local outcomes.

## Evidence and scope

The original synthetic PDF and PNG are generated from one authored layout. The successful fixture has a native bordered table and caption. The other recipes cover a scanned-like PDF with hidden text, a rotated CropBox and failed or partial processing. The checked-in Manifest examples use synthetic projections of the v1 contract. The [independent Router interoperability result](docs/acceptance.md#independent-release-verification) records the real private Router test on synthetic inputs.

For external evidence, the supplier renders the raster from the same PDF bytes, the zero-based page index and the displayed CropBox. The app checks packet digests, PDF identity, PNG decoding and dimensions. Each original and served PNG digest identifies a byte sequence. Image authenticity is unverified. Reviewers attest to visual verification and can inspect the original PDF through the authenticated attachment. The independent Work audit compares the PDF, unmodified Manifest, raster and overlay geometry together.

The two local roles share one SQLite store. Password hashes and the session signing key live in the initialized local directory. Sessions expire after 30 minutes and sign-out clears the browser session. Keep the data directory owner-only, and close the loopback server when finished. Local filesystem access includes access to the data. Use a disposable demo directory for unfamiliar inputs. The app keeps PDF bytes as attachments and runs no PDF parser, OCR, Router, retrieval, model, integration or external asset request. The [inventory](docs/inventory.md) records dependency and asset notices. The application source is publicly inspectable. No new application license is granted in this repository.
