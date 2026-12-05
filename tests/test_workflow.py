import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from document_review.contracts import ApprovedDocument, ReviewError, digest, json_bytes, normalize_field
from document_review.store import OPERATOR, QUALITY, Store
from scripts.fixtures import batch_cases

from test_intake import counts, post_packet, repack


def action(generation, reason="Verified against certificate.", **values):
    return dict(generation=generation, action_key=secrets.token_urlsafe(24), reason=reason, **values)


def confirmation(generation=1, field="purchase_order_id", **overrides):
    defaults = {
        "purchase_order_id": ("PO-2026-0042", None, "po"), "grade": ("TH550", None, "grade"),
        "quantity": ("1.250", "tonne", "mass"),
    }
    value, unit, region = defaults[field]
    request = action(generation, field=field, value=value, unit=unit, region_id=region, observation_id=region,
                     page_number=1, attested=True)
    return {**request, **overrides}


def confirm_all(store, doc_id, generation=1, **values):
    for field in ("purchase_order_id", "grade", "quantity"):
        request = confirmation(generation, field, **values.get(field, {}))
        result = store.change(OPERATOR, doc_id, "confirm", request)
        generation = result["generation"]
    assert result["status"] == "READY_FOR_APPROVAL"
    return generation


def test_correction_approval_reopen_history_after_restart(local_state, parts, signed_in):
    store, _ = local_state
    initial = store.import_parts(OPERATOR, parts)
    doc_id = initial["document_id"]
    quality, _ = signed_in(QUALITY)
    path = f"/documents/{doc_id}/exports"
    assert quality.get(f"{path}/current").status_code == 409
    assert quality.get(f"{path}/1").status_code == 404
    for generation, field in enumerate(("purchase_order_id", "grade", "quantity"), 1):
        result = store.change(OPERATOR, doc_id, "confirm", confirmation(generation, field))
        assert result["generation"] == generation + 1
        assert result["status"] == ("READY_FOR_APPROVAL" if generation == 3 else "REVIEW_REQUIRED")
    approve_one = action(4, attested=True)
    first = store.change(QUALITY, doc_id, "approve", approve_one)
    assert first["generation"] == 5
    current = quality.get(f"{path}/current")
    export = ApprovedDocument.model_validate_json(current.data)
    assert current.mimetype == "application/json"
    assert current.headers["Content-Disposition"].startswith("attachment;")
    assert current.headers["ETag"] == f'"{digest(current.data)}"'
    assert current.data == json_bytes(export.model_dump(mode="json"))
    assert export.revision == 1 and export.fields.quantity.value == "1250.000"
    assert export.fields.purchase_order_id.value == "PO-2026-0042" and export.fields.grade.value == "TH550"
    assert export.fields.quantity.unit == "kg"
    evidence = export.fields.quantity.evidence
    assert evidence.region_id == "mass" and evidence.page_number == 1 and evidence.region_class == "Table"
    assert evidence.bbox == [45, 236, 605, 319] and evidence.image_sha256 == digest(parts["page_1"])
    assert export.source.pdf_sha256 == digest(parts["pdf"]) and export.source.router_software_version == "7.4.0"
    assert export.source.manifest_sha256 == digest(parts["manifest"]) and export.source.router_schema_version == "1.0"
    assert store.dossier(doc_id)[3][2]["raw_unit"] == "kg"
    with pytest.raises(ReviewError, match="current revision") as error:
        store.change(OPERATOR, doc_id, "confirm", confirmation(5))
    assert error.value.status == 409

    reopened = store.change(OPERATOR, doc_id, "reopen", action(5))
    assert reopened["generation"] == 6 and reopened["revision"] == 2 and reopened["status"] == "REVIEW_REQUIRED"
    assert not store.dossier(doc_id)[6] and store.dossier(doc_id)[7]["quantity"]["value"] == "1250.000"
    assert quality.get(f"{path}/current").status_code == 409
    historical = quality.get(f"{path}/1")
    assert (historical.data, historical.headers["ETag"]) == (current.data, current.headers["ETag"])
    assert quality.get(f"{path}/2").status_code == 404
    assert store.change(QUALITY, doc_id, "approve", approve_one) == first
    with pytest.raises(ReviewError) as error:
        store.change(QUALITY, doc_id, "approve", action(6, attested=True))
    assert error.value.status == 409
    reopened_store = Store(store.data_dir)
    generation = confirm_all(reopened_store, doc_id, generation=6)
    second = reopened_store.change(QUALITY, doc_id, "approve", action(generation, attested=True))
    assert second["revision"] == 2 and second["generation"] == 10
    second_export = ApprovedDocument.model_validate_json(quality.get(f"{path}/current").data)
    assert second_export.revision == 2 and second_export.fields.quantity.value == "1250.000"
    for field in ("purchase_order_id", "grade", "quantity"):
        assert getattr(second_export.fields, field).evidence.field_confirmation_id != getattr(export.fields, field).evidence.field_confirmation_id
    assert second_export.decision.id != export.decision.id
    assert reopened_store.export(doc_id, 1) == (current.data, digest(current.data), 1)
    assert reopened_store.artifact(doc_id, "pdf")[0] == parts["pdf"]


def test_manual_confirmation_and_proposal_blockers(local_state, parts, signed_in):
    store, _ = local_state

    def change(packet, manifest, document):
        page = document["pages"][0]
        region = next(region for region in page["regions"] if region["id"] == "mass")
        region.update(region_status="uncertain", extraction_authorized=False, route="review_required")
        page["extraction_region_ids"].remove("mass")
        observations = packet["observations"]
        observations[2]["raw_unit"] = "lb"
        observations.extend([
            {**observations[2], "id": "mass-copy", "raw_unit": "kg"},
            {**observations[2], "id": "mass-duplicate", "raw_unit": "kg"},
            {**observations[2], "id": "mass-other", "raw_value": "20", "raw_unit": "kg"},
        ])
        observations[0].update(raw_value=None, page_number=None, region_id=None)
        observations[1]["region_id"] = "art"

    doc_id = store.import_parts(OPERATOR, repack(parts, change))["document_id"]
    operator, _ = signed_in(OPERATOR)
    rendered = operator.get(f"/documents/{doc_id}").data
    for expected in [b"Conflicting normalized", b"Missing source evidence", b"Use kg or tonne", b"Uncertain source region",
                     b"Awaiting explicit confirmation", b"Source region is unavailable", b"2 observations"]:
        assert expected in rendered
    before = counts(store)
    for kwargs in [{"attested": False}, {"reason": "yes"}, {"region_id": "art"}, {"region_id": "missing"},
                   {"observation_id": "po"}, {"page_number": 2}, {"unit": "pound"}]:
        with pytest.raises(ReviewError) as error:
            store.change(OPERATOR, doc_id, "confirm", confirmation(1, "quantity", **kwargs))
        assert error.value.status == 422
        assert counts(store) == before
    result = store.change(OPERATOR, doc_id, "confirm", confirmation(1, "quantity", observation_id="mass-other"))
    assert result["status"] == "REVIEW_REQUIRED" and result["generation"] == 2
    assert store.dossier(doc_id)[4][0]["detail"]["region_status"] == "uncertain"


@pytest.mark.parametrize(("value", "unit"), [
    ("0", "kg"), ("0.000", "tonne"), ("-1", "kg"), ("1.0001", "tonne"), ("1e3", "kg"),
    ("1,250", "kg"), ("1.250", "KG"), ("1.250", " kg "), ("1.250", None), ("1000000", "tonne"),
    ("1000000000", "kg"), ("1\t", "kg"), (1.25, "kg"),
])
def test_mass_strict_values(value, unit):
    with pytest.raises(ReviewError):
        if type(value) is not str:
            # The mutation boundary validates strings before calling the shared normalizer.
            Store._action_payload("confirm", confirmation(1, "quantity", value=value, unit=unit))
        else:
            normalize_field("quantity", value, unit)


def test_mass_precision_and_ascii_trim():
    assert normalize_field("quantity", " 001.001 ", "tonne") == ("1001.000", "kg")
    assert normalize_field("quantity", "999999999.999", "kg") == ("999999999.999", "kg")
    assert normalize_field("quantity", "0.001", "kg") == ("0.001", "kg")
    assert normalize_field("purchase_order_id", " PO-2026-0042 ", None) == ("PO-2026-0042", None)
    with pytest.raises(ReviewError):
        normalize_field("grade", "\u00a0TH550", None)


def test_exact_replay_after_later_action_and_identity_conflicts(local_state, parts):
    store, _ = local_state
    initial = store.import_parts(OPERATOR, parts)
    doc_id = initial["document_id"]
    first = confirmation()
    result = store.change(OPERATOR, doc_id, "confirm", first)
    store.change(OPERATOR, doc_id, "confirm", confirmation(2, "grade"))
    store.change(OPERATOR, doc_id, "confirm", confirmation(3, "quantity"))
    store.change(QUALITY, doc_id, "approve", action(4, attested=True))
    before = counts(store)
    assert store.import_parts(OPERATOR, dict(reversed(list(parts.items())))) == initial
    assert store.change(OPERATOR, doc_id, "confirm", {**first, "reason": f" {first['reason']} "}) == result
    assert counts(store) == before
    with pytest.raises(ReviewError) as conflict:
        store.change(OPERATOR, doc_id, "confirm", {**first, "reason": "Changed payload."})
    assert conflict.value.code == "action_key_conflict"
    with pytest.raises(ReviewError) as conflict:
        store.change(OPERATOR, doc_id, "confirm", confirmation(1, "grade"))
    assert conflict.value.code == "stale_generation"
    with pytest.raises(ReviewError) as conflict:
        store.import_parts(OPERATOR, repack(parts.copy(), lambda p, m, d: p.update(packet_id="new-packet")))
    assert conflict.value.status == 409
    changed = {**parts, "pdf": parts["pdf"] + b"\n% second byte identity\n"}
    with pytest.raises(ReviewError) as conflict:
        store.import_parts(OPERATOR, repack(changed, lambda p, m, d: d.update(sha256=digest(changed["pdf"]))))
    assert conflict.value.status == 409
    assert counts(store) == before


def test_races_and_transaction_rollback(local_state, parts):
    store, _ = local_state
    fault_at = {"operation": "intake"}

    def fault(operation):
        if fault_at["operation"] == operation:
            raise OSError("injected local storage failure")

    faulty = Store(store.data_dir, test_fault=fault)
    with pytest.raises(ReviewError) as error:
        faulty.import_parts(OPERATOR, parts)
    assert error.value.status == 503
    assert all(count == 0 for count in counts(store).values())

    def race(callbacks):
        barrier = Barrier(len(callbacks))

        def run(callback):
            barrier.wait(timeout=10)
            try:
                return callback()
            except ReviewError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=len(callbacks)) as executor:
            return list(executor.map(run, callbacks))

    intake = race([lambda: store.import_parts(OPERATOR, parts)] * 2)
    assert intake[0] == intake[1] and counts(store)["events"] == 2
    doc_id = intake[0]["document_id"]
    first = confirmation()
    same = race([lambda: store.change(OPERATOR, doc_id, "confirm", first)] * 2)
    assert same[0] == same[1] and counts(store)["confirmations"] == counts(store)["action_receipts"] == 1
    requests = [confirmation(2, field) for field in ("grade", "quantity")]
    outcomes = race([lambda payload=payload: store.change(OPERATOR, doc_id, "confirm", payload) for payload in requests])
    assert outcomes.count(409) == 1 and counts(store)["confirmations"] == 2
    missing = ({"grade", "quantity"} - store.dossier(doc_id)[6].keys()).pop()
    last = confirmation(3, missing)
    fault_at["operation"] = "confirm"
    before = counts(store)
    with pytest.raises(ReviewError) as error:
        faulty.change(OPERATOR, doc_id, "confirm", last)
    assert error.value.status == 503 and counts(store) == before and store.dossier(doc_id)[0]["generation"] == 3
    store.change(OPERATOR, doc_id, "confirm", last)

    for operation, role, generation in [("approve", QUALITY, 4), ("reopen", OPERATOR, 5)]:
        fault_at["operation"] = operation
        before = counts(store)
        payload = action(generation, attested=True)
        with pytest.raises(ReviewError) as error:
            faulty.change(role, doc_id, operation, payload)
        assert error.value.status == 503 and counts(store) == before
        assert store.dossier(doc_id)[0]["generation"] == generation
        repaired = store.change(role, doc_id, operation, payload)
        assert repaired["generation"] == generation + 1
    assert store.export(doc_id, 1)[2] == 1


def test_role_csrf_attachment_escape_and_receipt(app, signed_in, local_state, parts):
    store, _ = local_state
    client = app.test_client()
    html = '<img src=x onerror=alert(1)>'

    def change(packet, manifest, document):
        packet["mode"] = "operator_supplied"
        packet["observations"][0]["raw_value"] = html
        document["file_name"] = html

    doc_id = store.import_parts(OPERATOR, repack(parts, change))["document_id"]
    path = f"/documents/{doc_id}"
    for url in ["/", path, f"{path}/attachments/pdf", f"{path}/attachments/manifest",
                f"{path}/evidence/1", f"{path}/exports/current", f"{path}/exports/1"]:
        assert client.get(url).status_code == 401
    assert client.get("/login", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    operator, token = signed_in(OPERATOR)
    quality, quality_token = signed_in(QUALITY)
    before = counts(store)
    assert quality.post(f"{path}/confirm", data={"csrf": quality_token}).status_code == 403
    assert operator.post(f"{path}/approve", data={"csrf": token}).status_code == 403
    assert quality.post(f"{path}/reopen", data={"csrf": quality_token}).status_code == 403
    assert post_packet(quality, quality_token, parts).status_code == 403
    assert operator.post(f"{path}/confirm").status_code == 403
    assert counts(store) == before
    shown = operator.get(path)
    assert html.encode() not in shown.data and b"&lt;img" in shown.data
    assert b"Human transcription" in shown.data and "default-src 'self'" in shown.headers["Content-Security-Policy"]
    fields = {**confirmation(), "csrf": token, "attested": "yes", "evidence": '[1,"po"]'}
    del fields["page_number"], fields["region_id"], fields["unit"]
    first = operator.post(f"{path}/confirm", data=fields)
    assert first.status_code == 303 and b"Field confirmation recorded." in operator.get(first.location).data
    assert quality.get(first.location).status_code == 404
    assert operator.post(f"{path}/confirm", data=fields).location == first.location
    logout = operator.post("/logout", data={"csrf": token})
    assert logout.status_code == 303
    assert "HttpOnly" in logout.headers["Set-Cookie"] and "SameSite=Strict" in logout.headers["Set-Cookie"]
    assert operator.get(f"{path}/attachments/pdf").status_code == 401


def test_batch_30_independent_expected_values_and_boxes(local_state):
    store, _ = local_state
    coverage = {"approved": 0, "failed": 0, "partial": 0}
    for _, parts, expected in batch_cases():
        receipt = store.import_parts(OPERATOR, parts)
        doc_id = receipt["document_id"]
        document, pages, regions, *_ = store.dossier(doc_id)
        if expected["blocked_reason"]:
            assert receipt["status"] == "PROCESSING_FAILED"
            assert document["processing_reasons"] == [expected["blocked_reason"]]
            coverage["failed" if "failed" in expected["blocked_reason"] else "partial"] += 1
            continue
        page = pages[1]
        box = regions[(1, "po")]["bbox"]
        projected = [int(value * (page["raster_width"] / page["width"] if index % 2 == 0
                                  else page["raster_height"] / page["height"]))
                     for index, value in enumerate(box)]
        assert projected == expected["po_bbox_pixels"]
        # Shift the three decimal places directly, independent of application normalization.
        expected_kilograms = int(expected["printed_mass"].replace(".", ""))
        assert expected["quantity_kg"] == f"{expected_kilograms}.000"
        generation = confirm_all(store, doc_id, purchase_order_id={"value": expected["purchase_order_id"]},
                                 grade={"value": expected["grade"]},
                                 quantity={"value": expected["printed_mass"]})
        store.change(QUALITY, doc_id, "approve", action(generation, attested=True))
        exported = json.loads(store.export(doc_id)[0])
        assert all(exported["fields"][key]["value"] == expected[key] for key in ["purchase_order_id", "grade"])
        assert exported["fields"]["quantity"]["value"] == expected["quantity_kg"]
        coverage["approved"] += 1
    assert coverage == {"approved": 26, "failed": 2, "partial": 2}


def test_changed_invalid_payload_with_old_key_conflicts_and_raw_first_value_is_retained(local_state, parts):
    store, _ = local_state
    doc_id = store.import_parts(OPERATOR, parts)["document_id"]
    request = confirmation(value=" PO-2026-0042 ")
    first = store.change(OPERATOR, doc_id, "confirm", request)
    assert store.change(OPERATOR, doc_id, "confirm", {**request, "value": "PO-2026-0042"}) == first
    with pytest.raises(ReviewError) as error:
        store.change(OPERATOR, doc_id, "confirm", {**request, "attested": False})
    assert error.value.code == "action_key_conflict"
    assert store.dossier(doc_id)[4][0]["detail"]["raw_value"] == " PO-2026-0042 "
