import json
from io import BytesIO

import pytest
from PIL import Image

from document_review.contracts import PNG_LIMIT, REQUEST_LIMIT, SCHEMAS, digest, json_bytes
from document_review.intake import validate_intake
from document_review.store import CLI_ACTOR, OPERATOR
from scripts.fixtures import make_packet

from conftest import ROOT, read_parts, select_doc


def repack(parts, change):
    packet, manifest = read_parts(parts)
    change(packet, manifest, select_doc(packet, manifest))
    parts["manifest"] = json_bytes(manifest)
    packet["manifest_sha256"] = digest(parts["manifest"])
    parts["packet"] = json_bytes(packet)
    return parts


def post_packet(client, token, parts, extras=None):
    data = {part: (BytesIO(payload), part) for part, payload in parts.items()}
    if extras:
        data.update(extras)
    return client.post("/intake", data={"csrf": token, **data}, content_type="multipart/form-data")


def counts(store):
    tables = ["documents", "revisions", "artifacts", "pages", "regions", "observations", "events",
              "confirmations", "approvals", "action_receipts"]
    with store._connection() as db:
        return {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in tables}


def test_original_schemas_are_reproducible(tmp_path):
    from document_review.contracts import write_schemas

    write_schemas(tmp_path)
    for name in SCHEMAS:
        committed = ROOT / "document_review" / "schemas" / name
        assert (tmp_path / name).read_bytes() == committed.read_bytes()
        assert "unverified" in json.loads(committed.read_bytes())["description"]
    schemas = {name: json.loads((tmp_path / name).read_bytes()) for name in SCHEMAS}
    manifest, packet, approved = schemas.values()
    assert "additionalProperties" not in manifest
    assert packet["additionalProperties"] is approved["additionalProperties"] is False
    documents = manifest["properties"]["documents"]
    assert documents["items"] == {"$ref": "#/$defs/RouterDocumentIdentity"}
    assert documents["x-unique-by"] == "id"
    assert documents["x-selected-document"]["$ref"] == "#/$defs/RouterDocument"
    page = manifest["$defs"]["RouterPage"]["properties"]
    assert page["page_index"]["type"] == "integer"
    assert page["page_index"]["x-json-token"] == "integer"
    assert page["rotation"]["x-json-token"] == "integer"
    assert page["width_pt"]["type"] == "number"
    assert page["width_pt"]["maximum"] == 2000
    assert page["routing_strategy"]["type"] == "string" and "enum" not in page["routing_strategy"]
    assert manifest["$defs"]["RouterDocument"]["properties"]["pages"]["maxItems"] == 3
    assert page["regions"]["maxItems"] == 250
    assert manifest["$defs"]["RouterRegion"]["properties"]["extraction_authorized"]["type"] == "boolean"


def test_intake_persists_originals_and_only_strips_metadata_on_display(parts, local_state, signed_in):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    response = post_packet(client, token, parts)
    assert response.status_code == 303
    link = response.location
    doc_id = link.split("?")[0].split("/")[-1]
    restarted = type(store)(store.data_dir)
    assert restarted.initialize() == {}
    doc, pages, regions, observations, events, approvals, confirmed, previous = restarted.dossier(doc_id)
    assert doc["status"] == "REVIEW_REQUIRED" and doc["revision"] == doc["generation"] == 1
    assert len(observations) == 3 and not approvals and not confirmed and not previous
    assert [event["kind"] for event in events] == ["intake_outcome", "received"]
    assert events[1]["detail"]["mode"] == "synthetic_demo"
    for name, body in parts.items():
        assert restarted.artifact(doc_id, name) == (body, digest(body))
        response = client.get(f"/documents/{doc_id}/attachments/{name}")
        assert response.data == body
        assert response.headers["Content-Disposition"].startswith("attachment;")
    served = client.get(f"/documents/{doc_id}/evidence/1")
    assert served.mimetype == "image/png"
    assert pages[1]["image_sha256"] == digest(parts["page_1"])
    assert pages[1]["served_sha256"] == digest(served.data) != pages[1]["image_sha256"]
    with Image.open(BytesIO(served.data)) as raster:
        assert raster.size == (1300, 1000)
        assert not raster.info
    assert regions[(1, "po")]["bbox"] == [45, 99, 235, 144]
    assert client.get(link).status_code == 200


def test_rotation_selection_remains_displayed_and_same_basename_is_distinct(local_state):
    store, _ = local_state
    original = store.import_parts(CLI_ACTOR, make_packet())
    parts = make_packet("rotated")
    data = validate_intake(parts)
    assert data.manifest.status == "partial"
    assert data.document.file_name == data.manifest.documents[0].file_name
    assert data.document.sha256 != data.manifest.documents[0].sha256
    assert data.document.sha256 == digest(parts["pdf"])
    assert data.document.pages[0].rotation == 90
    assert [value * 2 for value in data.boxes[(1, "po")]] == [130, 100, 390, 200]
    new = store.import_parts(CLI_ACTOR, parts)
    assert original["document_id"] != new["document_id"]
    assert store.dossier(new["document_id"])[4][-1]["actor"] == CLI_ACTOR


@pytest.mark.parametrize(("field", "value"), [
    ("page_count", True), ("page_count", 1.0), ("page_count", "1"),
    ("page_index", False), ("page_number", "1"), ("page_number", 1.0),
    ("width_pt", True), ("height_pt", "500"), ("width_pt", None), ("width_pt", 2001),
    ("rotation", False), ("rotation", 90.0), ("rotation", 45),
    ("extraction_authorized", 1), ("source_type", "imagined"),
    ("coordinate_space", "different"), ("text_layer_status", "imagined"), ("content_type", "imagined"),
    ("bbox", [True, 0, 10, 10]), ("bbox", ["0", 0, 10, 10]), ("bbox", [0, None, 10, 10]),
    ("bbox", [-1, 0, 10, 10]), ("bbox", [0, 0, 10, 501.01]), ("bbox", [650, 5, 651, 10]),
])
def test_bad_structure_or_geometry_never_persists(field, value, parts, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)

    def set_field(packet, manifest, doc):
        page = doc["pages"][0]
        if field in {"page_count", "extraction_authorized"}:
            doc[field] = value
        elif field == "bbox":
            page["regions"][0][field] = value
        else:
            page[field] = value

    response = post_packet(client, token, repack(parts, set_field))
    assert response.status_code == 422
    assert all(value == 0 for value in counts(store).values())


def set_region(doc, key, value):
    doc["pages"][0]["regions"][0][key] = value


@pytest.mark.parametrize("change", [
    lambda p, m, d: m["documents"].append(d),
    lambda p, m, d: d["pages"][0]["regions"].append(d["pages"][0]["regions"][0]),
    lambda p, m, d: d["pages"][0]["extraction_region_ids"].append("po"),
    lambda p, m, d: d["pages"][0]["extraction_region_ids"].append("missing"),
    lambda p, m, d: d["pages"][0]["extraction_region_ids"].append("art"),
    lambda p, m, d: set_region(d, "region_status", "uncertain"),
    lambda p, m, d: set_region(d, "region_status", "rejected"),
    lambda p, m, d: set_region(d, "class", "Image"),
    lambda p, m, d: set_region(d, "class", "Unknown"),
    lambda p, m, d: set_region(d, "extraction_authorized", "true"),
    lambda p, m, d: p["page_images"].append(p["page_images"][0]),
    lambda p, m, d: p["page_images"][0].update(page_number=2),
    lambda p, m, d: p["page_images"][0].update(page_number=True),
    lambda p, m, d: p["page_images"].clear(),
    lambda p, m, d: p["observations"].append(p["observations"][0]),
    lambda p, m, d: p["observations"][0].update(page_number=None),
    lambda p, m, d: p["observations"][0].update(region_id="elsewhere"),
    lambda p, m, d: p["observations"][0].update(raw_value="control\u0000"),
    lambda p, m, d: p["observations"][0].update(raw_unit="kg"),
    lambda p, m, d: p["observations"][0].update(raw_value=24),
    lambda p, m, d: p["observations"][0].update(id="has spaces"),
    lambda p, m, d: p.update(router_document_id=1),
])
def test_ambiguous_or_invalid_references_never_persist(change, parts, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    assert post_packet(client, token, repack(parts, change)).status_code == 422
    assert all(value == 0 for value in counts(store).values())


@pytest.mark.parametrize("invalid", [
    b'"duplicate":1,"duplicate":2', b'"other":NaN', b'"other":Infinity', b'"other":-Infinity',
    b'"other":1e9999', b'"other":"\xff"', b'"other":}',
])
def test_raw_json_rejection(parts, invalid, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    parts["manifest"] = b"{" + invalid + b"," + parts["manifest"][1:]
    packet = json.loads(parts["packet"])
    packet["manifest_sha256"] = digest(parts["manifest"])
    parts["packet"] = json_bytes(packet)
    response = post_packet(client, token, parts)
    assert response.status_code == 422
    assert b"manifest_json" in response.data
    assert all(value == 0 for value in counts(store).values())


@pytest.mark.parametrize("kind", ["failed", "partial", "sentinel", "absent", "malformed", "mismatch"])
def test_failed_processing_requires_pdf_identity(kind, local_state, signed_in):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    parts = make_packet(blocked=kind != "partial", partial=kind == "partial")
    if kind == "absent":
        repack(parts, lambda p, m, d: d.pop("sha256"))
    elif kind in {"sentinel", "malformed", "mismatch"}:
        supplied = {"sentinel": "0" * 64, "malformed": "invalid", "mismatch": "a" * 64}[kind]
        repack(parts, lambda p, m, d: d.update(sha256=supplied))
    response = post_packet(client, token, parts)
    if kind in {"failed", "partial"}:
        assert response.status_code == 303
        shown = client.get(response.location)
        assert b"Processing failed" in shown.data and b"read-only" in shown.data
        assert client.get(response.location.split("?")[0] + "/exports/current").status_code == 409
        assert counts(store)["events"] == 2 and counts(store)["confirmations"] == 0
    else:
        assert response.status_code == 422
        assert all(value == 0 for value in counts(store).values())


def test_rhs_tolerance_clips_and_raw_remains_unchanged(parts, local_state):
    store, _ = local_state
    repack(parts, lambda p, m, d: set_region(d, "bbox", [600, 450, 651, 501]))
    result = store.import_parts(OPERATOR, parts)
    doc_id = result["document_id"]
    assert store.dossier(doc_id)[2][(1, "po")]["bbox"] == [600, 450, 650, 500]
    assert store.artifact(doc_id, "manifest")[0] == parts["manifest"]


def test_png_identity_geometry_and_reference_only(parts, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    other = make_packet("scanned")
    initial = parts["page_1"]
    parts["page_1"] = other["page_1"]
    invalid = post_packet(client, token, parts)
    assert invalid.status_code == 422 and b"png_digest" in invalid.data
    assert all(value == 0 for value in counts(store).values())
    output = BytesIO()
    Image.new("RGB", (1300, 900), "white").save(output, "PNG")
    parts["page_1"] = output.getvalue()
    repack(parts, lambda p, m, d: p["page_images"][0].update(png_sha256=digest(parts["page_1"])))
    assert b"png_scale" in post_packet(client, token, parts).data
    assert all(value == 0 for value in counts(store).values())
    parts["page_1"] = other["page_1"]
    assert initial != parts["page_1"]
    repack(parts, lambda p, m, d: p["page_images"][0].update(png_sha256=digest(parts["page_1"])))
    result = post_packet(client, token, parts)
    assert result.status_code == 303
    rendered = client.get(result.location).data
    assert b"Image authenticity is unverified" in rendered
    assert b"Original PDF" in rendered
    assert client.get(result.location.split("?")[0] + "/attachments/pdf").data == parts["pdf"]


def test_bad_png_frame_decode_and_pixel_limit(parts, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    frames = [Image.new("RGB", (13, 10), color) for color in ("black", "white")]
    animated = BytesIO()
    frames[0].save(animated, "PNG", save_all=True, append_images=frames[1:], duration=100)
    large = BytesIO()
    Image.new("1", (2200, 2000)).save(large, "PNG")
    for payload, expected, code in [
        (animated.getvalue(), 422, b"png_frames"), (large.getvalue(), 413, b"png_pixels"),
        (b"not a png", 422, b"png_invalid"),
    ]:
        parts["page_1"] = payload
        repack(parts, lambda p, m, d: p["page_images"][0].update(png_sha256=digest(payload)))
        response = post_packet(client, token, parts)
        assert response.status_code == expected and code in response.data
        assert all(value == 0 for value in counts(store).values())


def test_part_constraints_and_request_cap(parts, signed_in, local_state):
    store, _ = local_state
    client, token = signed_in(OPERATOR)
    extras = {"extra": (BytesIO(b"unexpected"), "extra")}
    assert post_packet(client, token, parts, extras).status_code == 422
    two = [(BytesIO(parts["page_1"]), "first"), (BytesIO(parts["page_1"]), "second")]
    assert post_packet(client, token, parts, {"page_1": two}).status_code == 422
    assert post_packet(client, token, parts, {"page_2": (BytesIO(b""), "")}).status_code == 422
    assert post_packet(client, token, {**parts, "page_1": b"x" * (PNG_LIMIT + 1)}).status_code == 413
    oversized = client.post("/intake", data=b"x" * (REQUEST_LIMIT + 1), content_type="multipart/form-data; boundary=a")
    assert oversized.status_code == 413
    assert all(value == 0 for value in counts(store).values())


@pytest.mark.parametrize("with_raster", [True, False])
def test_non_ok_selected_page_can_only_be_kept_for_reference(with_raster, parts, local_state, signed_in):
    store, _ = local_state
    client, token = signed_in(OPERATOR)

    def set_partial(packet, manifest, selected):
        selected["pages"][0]["status"] = "partial"
        if not with_raster:
            packet["page_images"].clear()

    repack(parts, set_partial)
    if not with_raster:
        del parts["page_1"]
    response = post_packet(client, token, parts)
    assert response.status_code == 303
    shown = client.get(response.location).data
    assert b"Selected page 1 status is partial." in shown and b'name="evidence"' not in shown
    doc_id = response.location.split("?")[0].split("/")[-1]
    assert not store.dossier(doc_id)[2][(1, "po")]["eligible"]
    assert client.get(f"/documents/{doc_id}/exports/current").status_code == 409


def test_router_authorization_kept_separate_from_review_eligibility(parts, local_state):
    store, _ = local_state
    repack(parts, lambda p, m, d: set_region(d, "route", "skip_non_target"))
    doc_id = store.import_parts(OPERATOR, parts)["document_id"]
    _, _, regions, *_ = store.dossier(doc_id)
    region = regions[(1, "po")]
    assert region["extraction_authorized"] and not region["eligible"]
