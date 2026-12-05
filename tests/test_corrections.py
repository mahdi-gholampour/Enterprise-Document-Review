"""App-owned synthetic controls for audit corrections X1–X4."""

import json
import re
import subprocess
import sys
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
from pydantic import ValidationError
from reportlab.pdfgen.canvas import Canvas

from document_review.contracts import ApprovedDocument, digest, json_bytes
from document_review.store import CLI_ACTOR, OPERATOR, QUALITY, Store
from scripts.fixtures import FONT_DIR, write_packet

from conftest import ROOT
from test_intake import counts, post_packet, repack
from test_workflow import action, confirm_all

VALUES = ("PO-2026-0061", "QA670", "1.875")
REGION = "material-table"


def _png(size):
    png = BytesIO()
    Image.new("1", size, 1).save(png, "PNG")
    return png.getvalue()


def _certificate(width, height, *, crop_box=None, raster_scale=1, png_description=None):
    """Author a letter or wide synthetic certificate without the adapter."""
    out = BytesIO()
    canvas = Canvas(out, pagesize=(width, height), invariant=True)
    if crop_box:
        canvas.setCropBox(crop_box)
    image = Image.new("RGB", (width, height), "white")
    raster = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONT_DIR / "Vera.ttf"), 11)
    text = [
        (54, 74, "Fictional purchase certificate"),
        (54, 117, "Table 1. Material details"),
        (66, 156, "Purchase order ID"), (255, 156, "Grade"), (404, 156, "Mass"),
        (66, 201, VALUES[0]), (255, 201, VALUES[1]), (404, 201, f"{VALUES[2]} tonne"),
    ]
    for x, y, label in text:
        canvas.drawString(x, height - y, label)
        raster.text((x, y), label, font=font, fill="black", anchor="ls")
    canvas.rect(54, height - 220, 504, 90)
    raster.rectangle((54, 130, 558, 220), outline="black")
    for x0, y0, x1, y1 in [(54, 176, 558, 176), (240, 130, 240, 220), (390, 130, 390, 220)]:
        canvas.line(x0, height - y0, x1, height - y1)
        raster.line((x0, y0, x1, y1), fill="black")
    canvas.showPage()
    canvas.save()
    png = BytesIO()
    if raster_scale != 1:
        image = image.resize((width * raster_scale, height * raster_scale), Image.Resampling.NEAREST)
    metadata = PngImagePlugin.PngInfo()
    if png_description:
        metadata.add_text("Description", png_description)
    image.save(png, "PNG", pnginfo=metadata)
    return out.getvalue(), png.getvalue()


@pytest.fixture
def baseline_parts():
    letter = _certificate(612, 792)
    wide = _certificate(2400, 540)
    corrupt = (b"%PDF-1.7\nSynthetic failed page with known identity\n", None)

    def packet(selected="letter", *, only=False, strategy="auto"):
        entries = []
        for doc_id, width, height, input_pair in [
            ("letter", 612, 792, letter), ("wide", 2400, 540, wide), ("failed", 612, 792, corrupt),
        ]:
            if only and doc_id != selected:
                continue
            failed = doc_id == "failed"
            status = "failed" if failed else "ok"
            source = "unknown" if failed else "native"
            page = {
                "page_index": 0, "page_number": 1, "status": status, "source_type": source,
                "text_layer_status": "unknown" if failed else "usable",
                "content_type": "unknown" if failed else "mixed",
                "routing_strategy": strategy if doc_id == selected else "auto",
                "width_pt": width, "height_pt": height, "rotation": 0,
                "coordinate_space": "displayed_cropbox_top_left_pdf_points",
                "regions": [] if failed else [{
                    "id": REGION, "class": "Table", "bbox": [54, 130, 558, 220],
                    "region_status": "accepted", "route": "table_extraction",
                    "extraction_authorized": True, "cells": [],
                }],
                "extraction_region_ids": [] if failed else [REGION],
            }
            entries.append({
                "id": doc_id, "file_name": "purchase-certificate.pdf", "sha256": digest(input_pair[0]),
                "page_count": 1, "status": status, "source_type": source,
                "extraction_authorized": not failed, "pages": [page],
            })
        manifest = json_bytes({
            "schema_version": "1.0", "run_id": "app-synthetic-audit-control",
            "software_version": "7.4.0", "created_at_utc": "2026-01-15T00:00:00Z",
            "status": entries[0]["status"] if only else "partial", "documents": entries,
        })
        pdf, png = {"letter": letter, "wide": wide, "failed": corrupt}[selected]
        packet_body = json_bytes({
            "schema_version": "review_packet.v1", "packet_id": f"audit-{selected}",
            "mode": "operator_supplied", "router_document_id": selected,
            "manifest_sha256": digest(manifest),
            "page_images": [{"page_number": 1, "png_sha256": digest(png)}] if png else [],
            "observations": [] if png is None else [
                {"id": field, "field": field, "raw_value": value, "raw_unit": unit,
                 "page_number": 1, "region_id": REGION}
                for field, value, unit in zip(
                    ("purchase_order_id", "grade", "quantity"), VALUES, (None, None, "tonne"), strict=True
                )
            ],
        })
        parts = {"packet": packet_body, "manifest": manifest, "pdf": pdf}
        if png is not None:
            parts["page_1"] = png
        return parts

    return packet


def _import(client, token, parts, expected_status=303):
    response = post_packet(client, token, parts)
    assert response.status_code == expected_status
    if expected_status == 303:
        return response.location.split("?")[0]


def _attachments(client, path, parts):
    for name in parts:
        response = client.get(f"{path}/attachments/{name}")
        assert response.status_code == 200 and response.data == parts[name]
        assert response.headers["Content-Disposition"].startswith("attachment;")


@pytest.mark.parametrize("strategy", ["auto", "profile/Quality Table"])
def test_page_strategy_is_preserved_in_http_and_cli(strategy, tmp_path, baseline_parts, local_state, signed_in):
    parts = baseline_parts(strategy=strategy)
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    path = _import(client, token, parts)
    _attachments(client, path, parts)
    assert f"<dd class=\"code\">{strategy}</dd>".encode() in client.get(path).data
    raw = json.loads(parts["manifest"])
    assert raw["documents"][1]["pages"][0]["width_pt"] == 2400
    assert raw["documents"][0]["file_name"] == raw["documents"][1]["file_name"]
    assert raw["documents"][0]["sha256"] != raw["documents"][1]["sha256"]
    assert counts(store) == dict(documents=1, revisions=1, artifacts=5, pages=1, regions=1, observations=3,
                                 events=2, confirmations=0, approvals=0, action_receipts=0)

    folder = tmp_path / "input"
    write_packet(folder, parts)
    cli_store = Store(tmp_path / "cli")
    cli_store.initialize()
    cli = subprocess.run(
        [sys.executable, "-m", "document_review", "import-packet", "--data-dir", str(cli_store.data_dir),
         "--packet-dir", str(folder)], cwd=ROOT, capture_output=True, check=True,
    )
    receipt = json.loads(cli.stdout)
    assert receipt["status"] == "REVIEW_REQUIRED"
    for target, doc_id in [(store, path.rsplit("/", 1)[-1]), (cli_store, receipt["document_id"])]:
        doc, pages, regions, *_ = target.dossier(doc_id)
        assert doc["status"] == "REVIEW_REQUIRED" and doc["pdf_sha256"] == digest(parts["pdf"])
        assert (pages[1]["width"], pages[1]["height"], pages[1]["routing_strategy"]) == (612, 792, strategy)
        assert regions[(1, REGION)]["route"] == "table_extraction"
        for name, payload in parts.items():
            assert target.artifact(doc_id, name) == (payload, digest(payload))
    assert cli_store.dossier(receipt["document_id"])[4][-1]["actor"] == CLI_ACTOR


@pytest.mark.parametrize("only", [False, True])
def test_matched_corrupt_failed_page_auto_is_immutable(only, baseline_parts, local_state, signed_in):
    parts = baseline_parts("failed", only=only)
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    path = _import(client, token, parts)
    _attachments(client, path, parts)
    html = client.get(path).data
    assert b"Processing failed" in html and b"Selected page 1 status is failed." in html
    assert b'<dd class="code">auto</dd>' in html and b'data-confirm-form' not in html
    document, pages, *_ = store.dossier(path.rsplit("/", 1)[-1])
    assert document["status"] == "PROCESSING_FAILED"
    assert pages[1]["routing_strategy"] == "auto" and pages[1]["image_sha256"] is None
    assert client.get(path + "/exports/current").status_code == 409
    assert counts(store) == dict(documents=1, revisions=1, artifacts=3, pages=1, regions=0, observations=0,
                                 events=2, confirmations=0, approvals=0, action_receipts=0)


@pytest.mark.parametrize("strategy", [True, 1, 1.5, None])
def test_nonstring_page_strategy_rejects_without_writes(strategy, baseline_parts, local_state, signed_in):
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    _import(client, token, baseline_parts(strategy=strategy), 422)
    assert not any(counts(store).values())


@pytest.mark.parametrize("change", ["required-strategy", "region-auto", "region-unknown", "boolean-width",
                                     "nonfinite-sibling", "nonfinite-selected", "bad-count", "bad-index",
                                     "duplicate-id", "nonstring-sibling-id", "identity-mismatch", "identity-absent",
                                     "identity-malformed", "identity-sentinel"])
def test_invalid_selected_contract_and_global_identity_reject_without_writes(
    change, baseline_parts, local_state, signed_in,
):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    parts = baseline_parts("failed" if change == "identity-sentinel" else "letter")

    def change_fields(packet, manifest, selected):
        page = selected["pages"][0]
        if change == "required-strategy":
            del page["routing_strategy"]
        elif change.startswith("region-"):
            page["regions"][0]["route"] = change.removeprefix("region-")
        elif change == "boolean-width":
            page["width_pt"] = True
        elif change == "bad-count":
            selected["page_count"] = 2
        elif change == "bad-index":
            page["page_index"] = 1
        elif change == "duplicate-id":
            manifest["documents"][1]["id"] = selected["id"]
        elif change == "nonstring-sibling-id":
            manifest["documents"][1]["id"] = True
        elif change == "identity-absent":
            del selected["sha256"]
        elif change == "identity-malformed":
            selected["sha256"] = "bad-digest"
        elif change == "identity-sentinel":
            selected["sha256"] = "0" * 64
        elif change == "identity-mismatch":
            selected["sha256"] = manifest["documents"][1]["sha256"]

    repack(parts, change_fields)
    if change.startswith("nonfinite-"):
        width = 2400 if change.endswith("-sibling") else 612
        old = f'"width_pt": {width}'.encode()
        parts["manifest"] = parts["manifest"].replace(old, b'"width_pt": 1e9999', 1)
        packet = json.loads(parts["packet"])
        packet["manifest_sha256"] = digest(parts["manifest"])
        parts["packet"] = json_bytes(packet)

    response = post_packet(client, token, parts)
    assert response.status_code == 422
    if change.startswith("region-"):
        assert b"manifest_enum" in response.data
    if change.startswith("nonfinite-"):
        assert b"manifest_json" in response.data
    assert not any(counts(store).values())


def test_oversized_sibling_fails_when_it_is_selected(baseline_parts, local_state, signed_in):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    parts = baseline_parts("wide")
    manifest = json.loads(parts["manifest"])
    assert manifest["documents"][1]["sha256"] == digest(parts["pdf"])
    _import(client, token, parts, 422)
    assert not any(counts(store).values())


@pytest.mark.parametrize(("width", "height", "result"), [
    (2000, 2000, 303), (2001, 792, 422), (612, 2001, 422),
])
def test_selected_page_points_limit(width, height, result, baseline_parts, local_state, signed_in):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    parts = baseline_parts()
    parts["pdf"], parts["page_1"] = _certificate(width, height)

    def update(packet, manifest, selected):
        selected["pages"][0].update(width_pt=width, height_pt=height)
        selected["sha256"] = digest(parts["pdf"])
        packet["page_images"][0]["png_sha256"] = digest(parts["page_1"])

    _import(client, token, repack(parts, update), result)
    assert (counts(store)["documents"], counts(store)["artifacts"], counts(store)["events"],
            counts(store)["action_receipts"]) == ((1, 5, 2, 0) if result == 303 else (0, 0, 0, 0))


def test_outside_cropbox_raster_mismatch_is_a_controlled_geometry_rejection(baseline_parts, local_state, signed_in):
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    parts = baseline_parts()
    parts["pdf"], parts["page_1"] = _certificate(612, 792, crop_box=(-4, -4, 650, 802))

    def use_external_crop(packet, manifest, selected):
        selected["sha256"] = digest(parts["pdf"])
        selected["pages"][0].update(width_pt=654, height_pt=806)
        packet["page_images"][0]["png_sha256"] = digest(parts["page_1"])

    response = post_packet(client, token, repack(parts, use_external_crop))
    assert response.status_code == 422 and b"png_scale" in response.data
    assert not any(counts(store).values())


def test_png_preflight_rejects_oversize_and_short_static_bytes_before_open(parts, local_state, signed_in, monkeypatch):
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    original = parts["page_1"]
    oversized = _png((2001, 2000))
    decoder_calls = []
    original_open = Image.open

    def trace(*args, **kwargs):
        decoder_calls.append(True)
        return original_open(*args, **kwargs)

    monkeypatch.setattr(Image, "open", trace)
    for payload, expected in [(oversized, 413), (original[:20], 422), (b"not a PNG header", 422)]:
        parts["page_1"] = payload
        repack(parts, lambda p, m, d: p["page_images"][0].update(png_sha256=digest(payload)))
        response = post_packet(client, token, parts)
        assert response.status_code == expected
        assert (b"png_pixels" if expected == 413 else b"png_invalid") in response.data
        assert not decoder_calls
        assert not any(counts(store).values())


def test_maximum_pixels_preserve_the_supplied_png_and_strip_display_metadata(
    baseline_parts, local_state, signed_in,
):
    client, token = signed_in(OPERATOR)
    store, _ = local_state
    parts = baseline_parts()
    parts["pdf"], parts["page_1"] = _certificate(
        1250, 800, raster_scale=2, png_description="Synthetic pixel boundary control"
    )

    def compatible_display(packet, manifest, selected):
        selected["sha256"] = digest(parts["pdf"])
        selected["pages"][0].update(width_pt=1250, height_pt=800)
        packet["page_images"][0]["png_sha256"] = digest(parts["page_1"])

    path = _import(client, token, repack(parts, compatible_display))
    _attachments(client, path, parts)
    page = store.dossier(path.rsplit("/", 1)[-1])[1][1]
    raw = client.get(path + "/attachments/page_1").data
    served = client.get(path + "/evidence/1").data
    with Image.open(BytesIO(raw)) as original, Image.open(BytesIO(served)) as display:
        assert original.info["Description"] == "Synthetic pixel boundary control"
        assert original.size == display.size == (2500, 1600)
        assert not display.info
    assert page["image_sha256"] == digest(raw) and page["served_sha256"] == digest(served)
    assert raw != served


def test_synthetic_baseline_approval_reopen_and_history(baseline_parts, local_state, signed_in):
    store, _ = local_state
    operator, token = signed_in(OPERATOR)
    quality, _ = signed_in(QUALITY)
    parts = baseline_parts()
    path = _import(operator, token, parts)
    doc_id = path.rsplit("/", 1)[-1]
    assert b"Human transcription" in operator.get(path).data
    assert b"visually verified" in operator.get(path).data
    assert b"Image authenticity is unverified" in operator.get(path).data
    _attachments(quality, path, parts)
    fields = ("purchase_order_id", "grade", "quantity")
    overrides = {field: {"value": value, "region_id": REGION, "observation_id": field}
                 for field, value in zip(fields, VALUES, strict=True)}
    for initial, revision in [(1, 1), (6, 2)]:
        generation = confirm_all(store, doc_id, initial, **overrides)
        store.change(QUALITY, doc_id, "approve", action(generation, attested=True))
        download = quality.get(path + "/exports/current")
        assert download.status_code == 200
        approved = ApprovedDocument.model_validate_json(download.data)
        assert approved.revision == revision and approved.mode == "operator_supplied"
        assert approved.fields.purchase_order_id.value == VALUES[0] and approved.fields.grade.value == VALUES[1]
        assert approved.fields.quantity.value == "1875.000"
        assert approved.fields.quantity.evidence.region_id == REGION
        assert approved.fields.quantity.evidence.bbox == [54, 130, 558, 220]
        if revision == 1:
            original = download.data, download.headers["ETag"]
            store.change(OPERATOR, doc_id, "reopen", action(generation + 1))
            assert quality.get(path + "/exports/current").status_code == 409
        historical = quality.get(path + "/exports/1")
        assert (historical.data, historical.headers["ETag"]) == original


@pytest.mark.parametrize(("value", "accepted"), [
    ("0.000", False), ("0.001", True), ("1250.000", True), ("2375.000", True), ("999999999.999", True),
    ("1000000000.000", False), ("1.00", False), ("1.000\n", False), (1250.000, False),
])
def test_approved_quantity_model_and_published_constraint(value, accepted):
    record = json.loads((ROOT / "docs/evidence/expected-approved.v1.json").read_bytes())
    record["fields"]["quantity"]["value"] = value
    published = json.loads((ROOT / "document_review/schemas/approved_document.v1.json").read_bytes())
    quantity = published["$defs"]["ApprovedQuantity"]["properties"]["value"]
    assert quantity["type"] == "string"
    matches_schema = (isinstance(value, str) and re.search(quantity["pattern"], value) is not None
                      and re.search(quantity["not"]["pattern"], value) is None)
    assert matches_schema is accepted
    if accepted:
        assert ApprovedDocument.model_validate(record).fields.quantity.value == value
    else:
        with pytest.raises(ValidationError):
            ApprovedDocument.model_validate(record)
