# Enterprise Document Review

Review a steel purchase certificate before handing its fields to another system. A purchase operator checks the document against highlighted page evidence, confirms or corrects the proposed values, and sends the record to a separate quality reviewer. The reviewer releases a versioned JSON handoff only after a recorded decision.

[Watch the 26-second review](#from-page-evidence-to-approved-json) · [Approved JSON](docs/showcase/approved_document.v1.json) · [Blocked example](#when-delivery-is-blocked) · [Structural Router research](#structural-router-research)

**The table says 1.250 tonne.** For synthetic purchase order **PO-2026-0042**, the human operator corrects the proposed **1.250 kg**. Quality then approves **TH550 · 1250.000 kg** for delivery.

![Quality approval and download action for PO-2026-0042, with the printed mass table highlighted](docs/showcase/approved-json-ready.webp)

*The still and [linked approved JSON](docs/showcase/approved_document.v1.json) come from the same Work/Codex desktop execution at `3b35e41`.* [Fresh mobile approval](docs/showcase/approved-json-ready-mobile.webp) · [Earlier review evidence at `693097d`](docs/evidence/README.md)

## From page evidence to approved JSON

![Actual browser states show a reviewer selecting the mass table, correcting the proposed unit, obtaining independent quality approval and downloading JSON](docs/showcase/certificate-walkthrough.gif)

1. Open the [success fixture](fixtures/success/), see the [pending review](docs/showcase/review-required.webp), and select the [mass table on page 1](docs/showcase/selected-mass-evidence.webp).
2. [Correct the unit and attest to the source](docs/showcase/human-unit-correction.webp). Confirm the order and grade from the same PDF. The original observation remains visible.
3. Inspect the confirmed fields [ready for Quality](docs/showcase/ready-for-quality.webp) ([mobile](docs/showcase/ready-for-quality-mobile.webp)). [Review the handoff as Quality](docs/showcase/quality-decision.webp), record a reason, and [download approved JSON v1](docs/showcase/approved_document.v1.json). The file links the mass to region `mass` and the page evidence.

*The replay and downloaded file come from a fresh run of public commit `3b35e41`. This is a staged, traceable human review. See [execution and fixture hashes](docs/showcase/execution.json) and [the six replay captions](docs/showcase/certificate-walkthrough.gif.chapters.json).*

## When delivery is blocked

A [different synthetic fixture](fixtures/blocked/) contains a deliberately truncated PDF. The record remains read-only and the current export is withheld. The fresh [desktop failure](docs/showcase/blocked-document.webp) and [mobile failure](docs/showcase/blocked-document-mobile.webp) show that boundary. The [earlier recorded gallery](docs/evidence/README.md) and [acceptance results](docs/acceptance.md) retain their separate provenance.

## Structural Router research

![Cropped output of the public CPU structural research release, with separate boxes for the caption and table region](docs/showcase/router-overlay.webp)

*Existing synthetic Router output. The boxes show routing regions and page geometry. The human-reviewed values above come from a different fixture and are confirmed in the review application.*

[View the synthetic table and caption overlay](docs/showcase/router-overlay.webp) · [Full source image](https://github.com/mahdi-gholampour/mahdi-gholampour/blob/49a5eab1eeb2d3812a5f9d68daf0a0ebad1829e4/portfolio/evidence/router-table-overlay.png) · [Read the 7.4.0 release notes](https://github.com/mahdi-gholampour/Enterprise-Document-Review/releases/tag/router-structural-v7.4.0) · [Download the structural archive](https://github.com/mahdi-gholampour/Enterprise-Document-Review/releases/download/router-structural-v7.4.0/pdf-router-structural-7.4.0-55f7be2.tar.gz)

The CPU research snapshot generates structural routing and page-region geometry for inspection. The demo above uses checked-in contract fixtures. People transcribe and confirm the fields. The separate [independent Router interoperability holdout](docs/acceptance.md#real-router-interoperability) uses **PO-2026-0097 · 2375.000 kg** and its own evidence. The two examples represent different runs. Neither establishes OCR accuracy or automated value extraction.

[Application and contracts](docs/architecture.md) · [Acceptance](docs/acceptance.md) · [Dependency and asset inventory](docs/inventory.md)

**Project scope.** An AI-assisted public portfolio application using fictional certificates and roles. Mohammad Mahdi Gholampour’s earlier institute work included designing and evaluating PDF structure analysis and routing. The review application is a later AI-assisted portfolio product. Work/Codex ran the browser checks and recorded the walkthrough. The [application dependency inventory](docs/inventory.md) and [Router archive and notices](https://github.com/mahdi-gholampour/Enterprise-Document-Review/releases/tag/router-structural-v7.4.0) document their separate provenance. Document field approval covers a handoff. Product conformity, plant deployment and ERP validation are outside the demonstrated scope.

## Run locally

The release was independently verified on Linux x86_64 with glibc 2.28 or later, CPython 3.12, uv 0.9.21 and Chromium. Install uv on PATH before running setup. For an offline setup, prepare the dependency cache first.

```bash
export TZ=UTC PYTHONUTF8=1 UV_PYTHON_DOWNLOADS=never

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
