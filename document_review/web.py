"""Loopback-only Flask interface."""

import hmac
import ipaddress
import json
import secrets
from datetime import timedelta
from io import BytesIO

from flask import Flask, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from .contracts import IMAGE_BOUNDARY, MODE_LABELS, REQUEST_LIMIT, ReviewError
from .intake import read_part
from .presentation import review_fields
from .store import ACTORS, OPERATOR, QUALITY, STATUSES, Store

FILE_NAMES = {
    "pdf": ("source.pdf", "application/pdf"),
    "manifest": ("manifest.json", "application/json"),
    "packet": ("packet.json", "application/json"),
}


def create_app(store: Store) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=store.session_key(), MAX_CONTENT_LENGTH=REQUEST_LIMIT, MAX_FORM_MEMORY_SIZE=128 * 1024,
        MAX_FORM_PARTS=16, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
        SESSION_REFRESH_EACH_REQUEST=False, PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"],
    )
    app.jinja_env.globals.update(statuses=STATUSES, modes=MODE_LABELS, operator=OPERATOR, quality=QUALITY,
                                 image_boundary=IMAGE_BOUNDARY, new_action_key=lambda: secrets.token_urlsafe(24))

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def authorize():
        try:
            loopback = ipaddress.ip_address(request.remote_addr).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ReviewError("loopback_only", "Open the reviewer on this computer through localhost.", 403)
        if request.endpoint in {"login", "static", None}:
            return
        if session.get("actor") not in ACTORS:
            raise ReviewError("login_required", "Sign in with a local review account to continue.", 401)
        if request.method == "POST":
            role = {"intake": OPERATOR, "confirm": OPERATOR, "approve": QUALITY, "reopen": OPERATOR}
            if request.endpoint in role and session["actor"] != role[request.endpoint]:
                raise ReviewError("role_forbidden", "This action requires the other local review role.", 403)
            _require_csrf()

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'"
        )
        return response

    @app.errorhandler(ReviewError)
    def review_error(error):
        return render_template("error.html", error=error), error.status

    @app.errorhandler(RequestEntityTooLarge)
    def large_request(_error):
        return review_error(ReviewError("request_too_large", "Use a bounded packet with at most six file parts.", 413))

    @app.errorhandler(HTTPException)
    def http_error(error):
        return review_error(ReviewError("http_error", "This address or request format is unavailable.", error.code))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html")
        _require_csrf()
        _check_form({"actor", "password", "csrf"})
        actor, password = request.form.get("actor", ""), request.form.get("password", "")
        if not store.authenticate(actor, password):
            raise ReviewError("login_failed", "The local account name or password was incorrect.", 401)
        session.clear()
        session.permanent = True
        session["actor"] = actor
        csrf_token()
        return redirect(url_for("queue"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), code=303)

    @app.get("/")
    def queue():
        return render_template("queue.html", documents=store.queue())

    @app.post("/intake")
    def intake():
        if request.mimetype != "multipart/form-data":
            raise ReviewError("intake_multipart", "Submit the packet through the multipart import form.")
        _check_form({"csrf"}, files_allowed=True)
        parts = {}
        for name, part in request.files.items(multi=True):
            if name in parts:
                raise ReviewError("duplicate_part", "Attach each named input file only once.")
            parts[name] = read_part(name, part.stream)
        receipt = store.import_parts(session["actor"], parts)
        return redirect(url_for("document", doc_id=receipt["document_id"], imported=1), code=303)

    @app.get("/documents/<uuid:doc_id>")
    def document(doc_id):
        doc_id = str(doc_id)
        doc, pages, regions, observations, events, approvals, confirmations, previous = store.dossier(doc_id)
        fields = review_fields(observations, regions, confirmations, previous)
        receipt_id = request.args.get("receipt")
        receipt = store.receipt(doc_id, session["actor"], receipt_id) if receipt_id else None
        return render_template(
            "document.html", doc=doc, pages=pages, regions=regions, fields=fields,
            events=events, approvals=approvals, receipt=receipt, confirmed_count=len(confirmations),
            region_choices=[{
                **region, "key": json.dumps([number, region["id"]], separators=(",", ":"), ensure_ascii=False),
                "width": pages[number]["width"], "height": pages[number]["height"],
            } for (number, _), region in regions.items() if pages[number]["image_sha256"]],
        )

    @app.post("/documents/<uuid:doc_id>/confirm")
    def confirm(doc_id):
        _check_form({"csrf", "generation", "action_key", "reason", "attested", "field", "value", "unit",
                     "evidence", "observation_id"})
        payload = _action_fields()
        evidence = request.form.get("evidence", "")
        try:
            number, region = json.loads(evidence)
            if type(number) is not int or type(region) is not str:
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            number, region = None, None
        payload.update(
            field=request.form.get("field"), value=request.form.get("value"),
            unit=request.form.get("unit") or None, observation_id=request.form.get("observation_id") or None,
            page_number=number, region_id=region, attested=request.form.get("attested") == "yes",
        )
        return _change(store, str(doc_id), "confirm", payload)

    @app.post("/documents/<uuid:doc_id>/approve")
    def approve(doc_id):
        _check_form({"csrf", "generation", "action_key", "reason", "attested"})
        return _change(store, str(doc_id), "approve",
                       {**_action_fields(), "attested": request.form.get("attested") == "yes"})

    @app.post("/documents/<uuid:doc_id>/reopen")
    def reopen(doc_id):
        _check_form({"csrf", "generation", "action_key", "reason"})
        return _change(store, str(doc_id), "reopen", _action_fields())

    @app.get("/documents/<uuid:doc_id>/attachments/<name>")
    def attachment(doc_id, name):
        if name in FILE_NAMES:
            filename, content_type = FILE_NAMES[name]
        elif name in {"page_1", "page_2", "page_3"}:
            filename, content_type = f"{name}.png", "image/png"
        else:
            raise ReviewError("artifact_missing", "The requested source attachment is unavailable.", 404)
        body, sha = store.artifact(str(doc_id), name)
        return _file(body, sha, filename, content_type)

    @app.get("/documents/<uuid:doc_id>/evidence/<int(min=1,max=3):page>")
    def page_image(doc_id, page):
        body, sha = store.artifact(str(doc_id), f"served_{page}")
        return _file(body, sha, f"page_{page}.png", "image/png", inline=True)

    @app.get("/documents/<uuid:doc_id>/exports/current")
    @app.get("/documents/<uuid:doc_id>/exports/<int(min=1,max=999999999):revision>")
    def export(doc_id, revision=None):
        body, sha, number = store.export(str(doc_id), revision)
        return _file(body, sha, f"approved-{doc_id}-r{number}.json", "application/json")

    return app


def _require_csrf():
    supplied = request.form.getlist("csrf")
    expected = session.get("csrf")
    if len(supplied) != 1 or not expected or not hmac.compare_digest(supplied[0].encode(), expected.encode()):
        raise ReviewError("csrf_invalid", "Reload the form and submit it again from this session.", 403)


def _check_form(allowed, *, files_allowed=False):
    if (request.form.keys() - allowed or any(len(request.form.getlist(name)) != 1 for name in request.form)
            or (request.files and not files_allowed)):
        raise ReviewError("form_structure", "Submit the fields shown on the current form once each.")


def _action_fields():
    return {name: request.form.get(name) for name in ("generation", "action_key", "reason")}


def _change(store, doc_id, operation, payload):
    receipt = store.change(session["actor"], doc_id, operation, payload)
    return redirect(url_for("document", doc_id=doc_id, receipt=receipt["event_id"]), code=303)


def _file(body, sha, name, mimetype, *, inline=False):
    response = send_file(BytesIO(body), mimetype=mimetype, as_attachment=not inline, download_name=name,
                         conditional=False, etag=False, max_age=0)
    response.set_etag(sha)
    return response
