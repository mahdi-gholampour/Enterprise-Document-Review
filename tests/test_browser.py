import json
import os
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from document_review.store import OPERATOR, QUALITY
from scripts.fixtures import make_packet, write_packet

from conftest import ROOT

pytestmark = pytest.mark.browser


@pytest.fixture
def live_app(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as playwright:
        managed = playwright.chromium.executable_path
        system = os.environ.get("CHROMIUM_EXECUTABLE")
        if Path(managed).is_file():
            browser = playwright.chromium.launch(channel="chromium")
        elif system and Path(system).is_file():
            browser = playwright.chromium.launch(executable_path=system)
        else:
            pytest.fail("Chromium is required. Install Playwright Chromium or set CHROMIUM_EXECUTABLE.")
        try:
            yield browser
        finally:
            browser.close()


def login(page, base, actor, password):
    page.goto(f"{base}/login")
    page.get_by_label("Account").select_option(actor)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="Review queue")).to_be_visible()


def import_ui(page, directory):
    for name, label in [("packet.json", "Packet JSON"), ("manifest.json", "Router Manifest"),
                        ("source.pdf", "Source PDF"), ("page_1.png", "Page 1 evidence PNG")]:
        if (directory / name).is_file():
            page.get_by_label(label).set_input_files(directory / name)
    page.get_by_role("button", name="Import for review").click()
    expect(page.get_by_text("Packet received.", exact=False).first).to_be_visible()
    return page.url.split("?")[0]


def assert_bounds(page):
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    expect(page.locator("main")).to_be_visible()


def focus_evidence(page, card):
    control = card.get_by_role("button", name="Show selected evidence")
    control.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#evidence")).to_be_focused()
    expect(page.locator(".highlight:visible")).to_have_count(1)


def capture(page, name):
    directory = os.environ.get("REVIEW_EVIDENCE_DIR")
    if directory:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=path / f"{name}.png", animations="disabled")


def approve(quality):
    quality.get_by_label("Approval reason").fill("Reviewed purchase order, grade and mass against the certificate.")
    quality.get_by_label("I visually reviewed this certificate").check()
    quality.get_by_role("button", name="Approve and create export").click()
    expect(quality.get_by_text("Quality approval recorded.", exact=False)).to_be_visible()


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)], ids=["desktop", "mobile"])
def test_corrected_review_reopen_and_blocked_ui(chromium, live_app, local_state, width, height):
    _, credentials = local_state
    viewport = {"width": width, "height": height}
    operator_context = chromium.new_context(viewport=viewport)
    quality_context = chromium.new_context(viewport=viewport)
    try:
        operator = operator_context.new_page()
        quality = quality_context.new_page()
        errors = []
        external_requests = []
        for page in (operator, quality):
            page.set_default_timeout(8_000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: external_requests.append(request.url)
                    if not request.url.startswith(live_app + "/") else None)
        login(operator, live_app, OPERATOR, credentials[OPERATOR])
        assert_bounds(operator)
        url = import_ui(operator, ROOT / "fixtures" / "success")
        expect(operator.locator(".state-block").get_by_text("Review required", exact=True)).to_be_visible()
        assert_bounds(operator)
        assert operator_context.request.get(f"{url}/exports/current").status == 409
        original = operator_context.request.get(f"{url}/attachments/pdf")
        assert original.ok and original.body() == (ROOT / "fixtures/success/source.pdf").read_bytes()
        for field in ("purchase_order_id", "grade", "quantity"):
            card = operator.locator(f"#field-{field}")
            if field == "quantity":
                expect(card.get_by_text("1.250 kg", exact=True)).to_be_visible()
                focus_evidence(operator, card)
                card.get_by_label("Unit", exact=True).select_option("tonne")
            card.get_by_label("Reason for confirmation or correction").fill(
                "Read the tonne unit in the native table." if field == "quantity" else "Matched the printed reference."
            )
            card.get_by_label("I visually verified").check()
            card.locator("button[type=submit]").click()
            expect(operator.get_by_text("Field confirmation recorded.", exact=False)).to_be_visible()
        expect(operator.get_by_text("Ready for approval", exact=True)).to_be_visible()
        expect(operator.locator("#field-quantity").get_by_text("1250.000 kg", exact=True)).to_be_visible()
        operator.locator("#region-selector").select_option(label="Page 1 · mass · Table")
        capture(operator, "review-corrected-desktop" if width > 400 else "review-corrected-mobile")

        login(quality, live_app, QUALITY, credentials[QUALITY])
        quality.goto(url)
        assert not quality.get_by_text("Edit confirmation").count()
        approve(quality)
        quality.locator("#region-selector").select_option(label="Page 1 · mass · Table")
        expect(quality.locator(".highlight:visible")).to_have_count(1)
        assert_bounds(quality)
        if width == 390:
            jump = quality.get_by_role("link", name="Fields and delivery")
            expect(jump).to_be_visible()
            jump.focus()
            quality.keyboard.press("Enter")
            assert quality.evaluate("window.scrollY > 0")
        capture(quality, "approved-desktop" if width > 400 else "approved-mobile")
        with quality.expect_download() as downloaded:
            quality.get_by_role("link", name="Download approved JSON · v1").click()
        saved_json = Path(downloaded.value.path()).read_bytes()
        response = quality_context.request.get(f"{url}/exports/current")
        assert response.body() == saved_json
        evidence_dir = os.environ.get("REVIEW_EVIDENCE_DIR")
        if evidence_dir and width == 1440:
            (Path(evidence_dir) / "expected-approved.v1.json").write_bytes(saved_json)
        first = json.loads(saved_json)
        assert first["fields"]["quantity"]["value"] == "1250.000"
        assert first["fields"]["quantity"]["evidence"]["region_id"] == "mass"
        assert first["fields"]["purchase_order_id"]["value"] == "PO-2026-0042"
        assert first["fields"]["grade"]["value"] == "TH550"

        operator.goto(url)
        operator.get_by_text("Reopen approved revision").click()
        operator.get_by_label("Reason for reopening").fill("Confirm the purchase record in a fresh revision.")
        operator.get_by_role("button", name="Reopen for review").click()
        expect(operator.get_by_text("New revision opened.", exact=False)).to_be_visible()
        expect(operator.get_by_text("Revision 2 · 0/3 confirmed", exact=True)).to_be_visible()
        expect(operator.get_by_text("Historical approved decision · v1", exact=True)).to_be_visible()
        assert operator_context.request.get(f"{url}/exports/current").status == 409
        old = quality_context.request.get(f"{url}/exports/1")
        assert old.body() == saved_json and old.headers["etag"] == response.headers["etag"]
        assert_bounds(operator)

        operator.get_by_role("link", name="Review queue", exact=False).click()
        blocked_url = import_ui(operator, ROOT / "fixtures" / "blocked")
        expect(operator.get_by_role("heading", name="Processing blocked")).to_be_visible()
        expect(operator.get_by_text("Export unavailable because processing failed.")).to_be_visible()
        assert_bounds(operator)
        assert operator_context.request.get(f"{blocked_url}/exports/current").status == 409
        assert operator_context.request.get(f"{blocked_url}/exports/1").status == 404
        capture(operator, "blocked-desktop" if width > 400 else "blocked-mobile")
        assert not errors and not external_requests
    finally:
        operator_context.close()
        quality_context.close()


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)], ids=["desktop", "mobile"])
def test_rotated_cropbox_overlay_in_image_pixels(chromium, live_app, local_state, tmp_path, width, height):
    _, credentials = local_state
    parts = make_packet("rotated")
    write_packet(tmp_path / "rotation", parts)
    context = chromium.new_context(viewport={"width": width, "height": height})
    try:
        page = context.new_page()
        login(page, live_app, OPERATOR, credentials[OPERATOR])
        import_ui(page, tmp_path / "rotation")
        assert_bounds(page)
        page.locator("#region-selector").select_option(label="Page 1 · po · Text")
        expect(page.get_by_text("Source rotation 90°", exact=False)).to_be_visible()
        image = page.locator(".page-figure:visible img")
        highlight = page.locator(".highlight:visible")
        assert image.evaluate("(img) => [img.naturalWidth, img.naturalHeight]") == [1300, 1000]
        image_bounds, overlay = image.bounding_box(), highlight.bounding_box()
        left = (overlay["x"] - image_bounds["x"]) * 1300 / image_bounds["width"]
        top = (overlay["y"] - image_bounds["y"]) * 1000 / image_bounds["height"]
        right = left + overlay["width"] * 1300 / image_bounds["width"]
        bottom = top + overlay["height"] * 1000 / image_bounds["height"]
        assert [left, top, right, bottom] == pytest.approx([130, 100, 390, 200], abs=0.15)
    finally:
        context.close()
