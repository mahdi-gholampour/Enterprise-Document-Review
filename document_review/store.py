"""Transactional SQLite review operations, independent of HTTP."""

import json
import os
import re
import secrets
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from werkzeug.security import check_password_hash, generate_password_hash

from .contracts import (
    FIELDS, ApprovedDocument, ReviewError, digest, has_controls, json_bytes, normalize_field,
)
from .intake import validate_intake

OPERATOR = "purchase_operator"
QUALITY = "quality_reviewer"
CLI_ACTOR = "local_cli_operator"
ACTORS = (OPERATOR, QUALITY)
STATUSES = {
    "REVIEW_REQUIRED": "Review required",
    "READY_FOR_APPROVAL": "Ready for approval",
    "APPROVED": "Approved",
    "PROCESSING_FAILED": "Processing failed",
}
ACTION_ROLES = {"confirm": OPERATOR, "approve": QUALITY, "reopen": OPERATOR}
EMPTY_RECEIPT = "The action receipt is unavailable."


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json_text(data) -> str:
    return json_bytes(data).decode()


def _reason(text: str) -> str:
    if type(text) is not str or has_controls(text):
        raise ReviewError("reason_format", "Use a reason of 5–240 characters without control characters.")
    cleaned = text.strip()
    if not 5 <= len(cleaned) <= 240:
        raise ReviewError("reason_format", "Use a reason of 5–240 characters without control characters.")
    return cleaned


def _positive_number(value, code: str, message: str) -> int:
    if type(value) is str and re.fullmatch(r"[1-9][0-9]{0,17}", value):
        return int(value)
    if type(value) is int and 0 < value < 10**18:
        return value
    raise ReviewError(code, message)


def _forbidden():
    return ReviewError("role_forbidden", "This action requires the other local review role.", 403)


def _missing():
    return ReviewError("document_missing", "The requested document is unavailable.", 404)


def _state_conflict():
    return ReviewError("state_conflict", "This action is unavailable in the current revision. Reload the document.", 409)


def _store_unavailable():
    return ReviewError("store_unavailable", "The local store could not complete this request. Retry shortly.", 503)


def eligible(region, page) -> bool:
    return bool(region and page and page["status"] == "ok" and page["image_sha256"]
                and region["class"] in {"Text", "Table"} and region["status"] in {"accepted", "uncertain"}
                and region["route"] != "skip_non_target")


class Store:
    def __init__(self, data_dir: Path, *, test_fault=None):
        self.data_dir = Path(data_dir)
        self.database = self.data_dir / "review.sqlite3"
        self.test_fault = test_fault

    @contextmanager
    def _connection(self, write=False):
        # mode=rw prevents a mistyped data directory from silently creating an empty store.
        try:
            db = sqlite3.connect(self.database.resolve().as_uri() + "?mode=rw", uri=True,
                                 timeout=5, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        except sqlite3.Error:
            raise _store_unavailable() from None

    def initialize(self) -> dict[str, str]:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.database, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        self._create_session_key()
        db = sqlite3.connect(self.database, timeout=5, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(Path(__file__).with_name("storage.sql").read_text(encoding="utf-8"))
        except sqlite3.Error:
            raise _store_unavailable() from None
        finally:
            db.close()
        with self._connection(write=True) as db:
            if db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                return {}
            passwords = {actor: secrets.token_urlsafe(24) for actor in ACTORS}
            db.executemany("INSERT INTO accounts VALUES (?, ?)", [
                (actor, generate_password_hash(password)) for actor, password in passwords.items()
            ])
            return passwords

    def _create_session_key(self):
        path = self.data_dir / "session.key"
        if path.exists():
            return
        with tempfile.NamedTemporaryFile(dir=self.data_dir) as temporary:
            temporary.write(secrets.token_bytes(32))
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                os.link(temporary.name, path)
            except FileExistsError:
                pass

    def session_key(self) -> bytes:
        path = self.data_dir / "session.key"
        if path.stat().st_mode & 0o077:
            raise OSError("Session key requires owner-only permissions.")
        key = path.read_bytes()
        if len(key) != 32:
            raise OSError("Session key is invalid.")
        return key

    def authenticate(self, actor: str, password: str) -> bool:
        if actor not in ACTORS or not 1 <= len(password) <= 256:
            return False
        with self._connection() as db:
            row = db.execute("SELECT password_hash FROM accounts WHERE actor = ?", (actor,)).fetchone()
        return row is not None and check_password_hash(row["password_hash"], password)

    def _event(self, db, doc_id, revision, actor, kind, detail, *, event_id=None, at=None):
        event_id = event_id or str(uuid4())
        db.execute(
            "INSERT INTO events (id, document_id, revision, actor, kind, occurred_at, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, doc_id, revision, actor, kind, at or now(), _json_text(detail)),
        )
        return event_id

    def _before_commit(self, operation: str):
        if self.test_fault:
            try:
                self.test_fault(operation)
            except Exception:
                raise _store_unavailable() from None

    def import_parts(self, actor: str, parts: dict[str, bytes]) -> dict:
        if actor not in {OPERATOR, CLI_ACTOR}:
            raise _forbidden()
        data = validate_intake(parts)
        packet, manifest, selected = data.packet, data.manifest, data.document
        with self._connection(write=True) as db:
            existing = db.execute(
                "SELECT id, intake_fingerprint FROM documents WHERE packet_id = ? OR pdf_sha256 = ?",
                (packet.packet_id, selected.sha256),
            ).fetchall()
            status = "PROCESSING_FAILED" if data.processing_reasons else "REVIEW_REQUIRED"
            if existing:
                if len(existing) == 1 and existing[0]["intake_fingerprint"] == data.fingerprint:
                    return self._intake_receipt(existing[0]["id"], status)
                raise ReviewError("intake_conflict", "This packet ID or PDF is already stored with different input bytes.", 409)

            doc_id = str(uuid4())
            received = now()
            db.execute(
                """INSERT INTO documents (
                    id, packet_id, pdf_sha256, manifest_sha256, router_run_id, router_document_id,
                    router_schema_version, router_software_version, file_name, mode, status,
                    generation, revision, processing_reasons, received_at, intake_fingerprint
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?)""",
                (doc_id, packet.packet_id, selected.sha256, packet.manifest_sha256, manifest.run_id,
                 packet.router_document_id, manifest.schema_version, manifest.software_version, selected.file_name,
                 packet.mode, status, _json_text(data.processing_reasons), received, data.fingerprint),
            )
            db.execute("INSERT INTO revisions VALUES (?, 1)", (doc_id,))
            artifacts = {name: (digest(blob), blob) for name, blob in data.originals.items()}
            for number, raster in data.rasters.items():
                artifacts[f"served_{number}"] = (raster.served_sha256, raster.served)
            db.executemany("INSERT INTO artifacts VALUES (?, ?, ?, ?)", [
                (doc_id, name, sha, blob) for name, (sha, blob) in artifacts.items()
            ])
            for page in selected.pages:
                number = page.page_number
                raster = data.rasters.get(number)
                raster_values = ((raster.raw_sha256, raster.served_sha256, raster.width, raster.height)
                                 if raster else (None, None, None, None))
                db.execute(
                    "INSERT INTO pages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (doc_id, number, page.status, page.width_pt, page.height_pt, page.rotation,
                     page.coordinate_space, page.source_type, page.text_layer_status, page.content_type,
                     page.routing_strategy, *raster_values),
                )
                db.executemany("INSERT INTO regions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                    (doc_id, number, region.id, region.region_class, _json_text(data.boxes[number, region.id]),
                     region.region_status, region.route, int(region.extraction_authorized), region.decision_reason)
                    for region in page.regions
                ])
            db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (doc_id, item.id, item.field, item.raw_value, item.raw_unit, item.page_number, item.region_id)
                for item in packet.observations
            ])
            self._event(db, doc_id, 1, actor, "received", {
                "packet_id": packet.packet_id, "mode": packet.mode, "pdf_sha256": selected.sha256,
                "manifest_sha256": packet.manifest_sha256, "observation_count": len(packet.observations),
            }, at=received)
            self._event(db, doc_id, 1, actor, "intake_outcome", {
                "status": status, "reasons": data.processing_reasons,
            })
            self._before_commit("intake")
            return self._intake_receipt(doc_id, status)

    @staticmethod
    def _intake_receipt(doc_id, status):
        return {"document_id": doc_id, "revision": 1, "generation": 1, "status": status}

    @staticmethod
    def _document(db, doc_id):
        row = db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise _missing()
        return row

    def change(self, actor: str, doc_id: str, operation: str, request: dict) -> dict:
        if ACTION_ROLES.get(operation) != actor or actor not in ACTORS:
            raise _forbidden()
        key = request.get("action_key")
        if type(key) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key):
            raise ReviewError("action_key", "Reload the document to get a new action key.")
        invalid = None
        generation = None
        fingerprint = None
        try:
            generation = _positive_number(request.get("generation"), "generation_format",
                                          "Reload the document for its current generation.")
            payload = self._action_payload(operation, request)
            canonical = dict(payload)
            if operation == "confirm":
                canonical["raw_value"] = canonical["raw_value"].strip(" ")
            fingerprint = digest(json_bytes({"generation": generation, **canonical}))
        except ReviewError as error:
            invalid = error
        with self._connection(write=True) as db:
            document = self._document(db, doc_id)
            existing = db.execute(
                "SELECT fingerprint, receipt FROM action_receipts"
                " WHERE document_id = ? AND actor = ? AND operation = ? AND action_key = ?",
                (doc_id, actor, operation, key),
            ).fetchone()
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise ReviewError("action_key_conflict", "This action key already has a different request. Reload to continue.", 409)
                return json.loads(existing["receipt"])
            if generation is not None and document["generation"] != generation:
                raise ReviewError("stale_generation", "Someone changed this document. Reload and review its current values.", 409)
            if invalid is not None:
                raise invalid

            revision = document["revision"]
            if operation == "confirm":
                status, event_id = self._confirm(db, document, actor, payload)
            elif operation == "approve":
                event_id = self._approve(db, document, actor, payload["reason"])
                status = "APPROVED"
            else:
                revision, event_id = self._reopen(db, document, actor, payload["reason"])
                status = "REVIEW_REQUIRED"
            updated = db.execute(
                "UPDATE documents SET status = ?, revision = ?, generation = generation + 1"
                " WHERE id = ? AND generation = ?",
                (status, revision, doc_id, generation),
            )
            if updated.rowcount != 1:
                raise ReviewError("stale_generation", "The document changed. Reload and try again.", 409)
            receipt = {"document_id": doc_id, "revision": revision, "generation": generation + 1,
                       "status": status, "operation": operation, "event_id": event_id}
            db.execute("INSERT INTO action_receipts VALUES (?, ?, ?, ?, ?, ?)",
                       (doc_id, actor, operation, key, fingerprint, _json_text(receipt)))
            self._before_commit(operation)
            return receipt

    @staticmethod
    def _action_payload(operation, request):
        payload = {"reason": _reason(request.get("reason"))}
        if operation in {"approve", "confirm"}:
            if request.get("attested") is not True:
                raise ReviewError("attestation_required", "Confirm that you visually reviewed the evidence.")
            payload["attested"] = True
        if operation == "confirm":
            field = request.get("field")
            raw_value = request.get("value")
            unit = request.get("unit")
            region = request.get("region_id")
            observation = request.get("observation_id")
            if type(field) is not str or has_controls(field) or type(raw_value) is not str or has_controls(raw_value) or (
                unit is not None and (type(unit) is not str or has_controls(unit))
            ):
                raise ReviewError("value_format", "Enter a field value and use a unit only for mass quantity.")
            if type(region) is not str or not region or has_controls(region):
                raise ReviewError("evidence_invalid", "Choose a Text or Table region on a usable page.")
            if observation is not None and (type(observation) is not str or has_controls(observation)):
                raise ReviewError("observation_invalid", "Choose an observation from this field or leave it blank.")
            payload.update(field=field, raw_value=raw_value, raw_unit=unit, region_id=region,
                           observation_id=observation,
                           page_number=_positive_number(request.get("page_number"), "evidence_invalid",
                                                        "Choose a page with usable visual evidence."))
        return payload

    @staticmethod
    def _confirmations(db, doc_id, revision):
        rows = db.execute(
            """SELECT * FROM confirmations c WHERE document_id = ? AND revision = ?
               AND generation = (SELECT max(generation) FROM confirmations
                                 WHERE document_id = c.document_id AND revision = c.revision AND field = c.field)""",
            (doc_id, revision),
        )
        return {row["field"]: dict(row) for row in rows}

    @staticmethod
    def _get_evidence(db, doc_id, number, region_id):
        page = db.execute("SELECT * FROM pages WHERE document_id = ? AND number = ?", (doc_id, number)).fetchone()
        region = db.execute(
            "SELECT * FROM regions WHERE document_id = ? AND page_number = ? AND id = ?",
            (doc_id, number, region_id),
        ).fetchone()
        return region, page

    def _confirm(self, db, document, actor, payload):
        if document["status"] not in {"REVIEW_REQUIRED", "READY_FOR_APPROVAL"}:
            raise _state_conflict()
        doc_id, revision = document["id"], document["revision"]
        field, value, unit = payload["field"], payload["raw_value"], payload["raw_unit"]
        normalized, normalized_unit = normalize_field(field, value, unit)
        region, page = self._get_evidence(db, doc_id, payload["page_number"], payload["region_id"])
        if not eligible(region, page):
            raise ReviewError("evidence_invalid", "Choose an eligible Text or Table region on an OK page with an image.")
        observation = payload["observation_id"]
        if observation is not None and not db.execute(
            "SELECT 1 FROM observations WHERE document_id = ? AND field = ? AND id = ?",
            (doc_id, field, observation),
        ).fetchone():
            raise ReviewError("observation_invalid", "Choose an observation from this document and field.")
        event_id = self._event(db, doc_id, revision, actor, "field_confirmed", {
            **payload, "value": normalized, "unit": normalized_unit, "region_status": region["status"],
        })
        db.execute(
            "INSERT INTO confirmations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, doc_id, revision, document["generation"] + 1, field, value, unit, normalized, normalized_unit,
             page["number"], region["id"], observation),
        )
        status = ("READY_FOR_APPROVAL" if self._confirmations(db, doc_id, revision).keys() == FIELDS.keys()
                  else "REVIEW_REQUIRED")
        return status, event_id

    def _approve(self, db, document, actor, reason):
        if document["status"] != "READY_FOR_APPROVAL":
            raise _state_conflict()
        doc_id, revision = document["id"], document["revision"]
        confirmations = self._confirmations(db, doc_id, revision)
        if confirmations.keys() != FIELDS.keys():
            raise _state_conflict()
        decision_id, timestamp = str(uuid4()), now()
        fields = {}
        for field, confirmed in confirmations.items():
            region, page = self._get_evidence(db, doc_id, confirmed["page_number"], confirmed["region_id"])
            if not eligible(region, page):
                raise _state_conflict()
            fields[field] = {
                "value": confirmed["value"], "unit": confirmed["unit"],
                "evidence": {
                    "page_number": page["number"], "region_id": region["id"], "region_class": region["class"],
                    "bbox": json.loads(region["bbox"]), "coordinate_space": page["coordinate_space"],
                    "page_width_pt": page["width"], "page_height_pt": page["height"],
                    "image_sha256": page["image_sha256"], "field_confirmation_id": confirmed["id"],
                },
            }
        source = {key: document[key] for key in (
            "pdf_sha256", "manifest_sha256", "router_run_id", "router_document_id", "router_schema_version",
            "router_software_version",
        )}
        export = ApprovedDocument.model_validate({
            "schema_version": "approved_document.v1", "document_id": doc_id, "revision": revision,
            "mode": document["mode"], "document_type": "steel_purchase_specification_certificate",
            "source": source, "decision": {"id": decision_id, "actor": actor, "reason": reason,
                                          "decided_at_utc": timestamp}, "fields": fields,
        })
        body = json_bytes(export.model_dump(mode="json"))
        sha = digest(body)
        self._event(db, doc_id, revision, actor, "approved", {
            "reason": reason, "attested": True, "export_sha256": sha,
        }, event_id=decision_id, at=timestamp)
        db.execute("INSERT INTO approvals VALUES (?, ?, ?, ?, ?)", (decision_id, doc_id, revision, sha, body))
        return decision_id

    def _reopen(self, db, document, actor, reason):
        if document["status"] != "APPROVED":
            raise _state_conflict()
        revision = document["revision"] + 1
        doc_id = document["id"]
        db.execute("INSERT INTO revisions VALUES (?, ?)", (doc_id, revision))
        event_id = self._event(db, doc_id, revision, actor, "reopened", {"reason": reason, "from_revision": revision - 1})
        return revision, event_id

    def artifact(self, doc_id, name):
        with self._connection() as db:
            self._document(db, doc_id)
            row = db.execute("SELECT body, sha256 FROM artifacts WHERE document_id = ? AND name = ?",
                             (doc_id, name)).fetchone()
            if row is None:
                raise ReviewError("artifact_missing", "The requested source attachment is unavailable.", 404)
            return row["body"], row["sha256"]

    def export(self, doc_id, revision=None):
        with self._connection() as db:
            document = self._document(db, doc_id)
            if revision is None:
                if document["status"] != "APPROVED":
                    raise ReviewError("current_export_blocked", "The current revision needs quality approval before delivery.", 409)
                revision = document["revision"]
            row = db.execute("SELECT body, sha256 FROM approvals WHERE document_id = ? AND revision = ?",
                             (doc_id, revision)).fetchone()
            if row is None:
                raise ReviewError("export_missing", "There is no approved record for that revision.", 404)
            return row["body"], row["sha256"], revision

    def receipt(self, doc_id, actor, event_id):
        with self._connection() as db:
            self._document(db, doc_id)
            row = db.execute(
                "SELECT a.receipt FROM events e JOIN action_receipts a ON a.document_id = e.document_id"
                " AND a.actor = e.actor AND json_extract(a.receipt, '$.event_id') = e.id"
                " WHERE e.document_id = ? AND e.id = ? AND e.actor = ?",
                (doc_id, event_id, actor),
            ).fetchone()
            if row is None:
                raise ReviewError("receipt_missing", EMPTY_RECEIPT, 404)
            return json.loads(row["receipt"])

    def queue(self):
        with self._connection() as db:
            rows = db.execute(
                """SELECT d.*, (SELECT count(DISTINCT field) FROM confirmations
                   WHERE document_id = d.id AND revision = d.revision) AS confirmed_count
                   FROM documents d ORDER BY received_at DESC, id"""
            )
            return [self._document_dict(row) for row in rows]

    @staticmethod
    def _document_dict(row):
        document = dict(row)
        document["processing_reasons"] = json.loads(document["processing_reasons"])
        return document

    def dossier(self, doc_id):
        with self._connection() as db:
            document = self._document_dict(self._document(db, doc_id))
            params = (doc_id,)
            pages = {row["number"]: dict(row) for row in db.execute(
                "SELECT * FROM pages WHERE document_id = ? ORDER BY number", params)}
            regions = {}
            for row in db.execute("SELECT * FROM regions WHERE document_id = ? ORDER BY page_number, id", params):
                region = dict(row)
                region["bbox"] = json.loads(region["bbox"])
                region["eligible"] = (document["status"] != "PROCESSING_FAILED"
                                      and eligible(region, pages[region["page_number"]]))
                regions[(region["page_number"], region["id"])] = region
            observations = [dict(row) for row in db.execute(
                "SELECT * FROM observations WHERE document_id = ? ORDER BY rowid", params)]
            events = [dict(row) for row in db.execute(
                "SELECT * FROM events WHERE document_id = ? ORDER BY sequence DESC", params)]
            for event in events:
                event["detail"] = json.loads(event["detail"])
            approvals = [dict(row) for row in db.execute(
                """SELECT a.id, a.revision, a.sha256, e.actor, e.occurred_at,
                   json_extract(e.detail, '$.reason') AS reason FROM approvals a JOIN events e ON e.id = a.id
                   WHERE a.document_id = ? ORDER BY a.revision DESC""", params)]
            previous = next((approval for approval in approvals if approval["revision"] < document["revision"]), None)
            return document, pages, regions, observations, events, approvals, (
                self._confirmations(db, doc_id, document["revision"])
            ), self._confirmations(db, doc_id, previous["revision"]) if previous else {}
