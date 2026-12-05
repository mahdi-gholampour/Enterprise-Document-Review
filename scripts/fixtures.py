"""Generate original synthetic fixtures from a shared displayed-page layout."""

import argparse
import hashlib
import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT_DIR = Path(reportlab.__file__).parent / "fonts"
FONT_FILES = {"Vera": "Vera.ttf", "Vera Bold": "VeraBd.ttf"}
SPACE = "displayed_cropbox_top_left_pdf_points"
FIELDS = ("purchase_order_id", "grade", "quantity")
LAYOUTS = ("native", "scanned", "rotated")
REGIONS = {
    "native": {"po": [45, 99, 235, 144], "grade": [45, 151, 235, 196], "mass": [45, 236, 605, 319]},
    "scanned": {"po": [45, 120, 235, 165], "grade": [275, 120, 465, 165], "mass": [45, 220, 605, 303]},
    "rotated": {"po": [65, 50, 195, 100], "grade": [250, 50, 440, 100], "mass": [65, 225, 585, 308]},
}
NORMAL_COLOR = "#182c26"
OUTLINE = "#6b8074"
ACCENT = "#295f4a"
SCALE = 2


@dataclass(frozen=True)
class Mark:
    kind: str
    xy: tuple
    color: str
    text: str = ""
    size: int = 0
    bold: bool = False
    fill: str | None = None


def layout(variant, po, grade, mass):
    marks = []
    boxes = REGIONS[variant]

    def text(x, y, value, size, bold=False, color=NORMAL_COLOR):
        marks.append(Mark("text", (x, y), color, value, size, bold))

    def rect(box, fill=None, color=OUTLINE):
        marks.append(Mark("rect", tuple(box), color, fill=fill))

    def line(x0, y0, x1, y1):
        marks.append(Mark("line", (x0, y0, x1, y1), OUTLINE))

    rect((0, 0, 650, 500), "#f8f6ee" if variant == "scanned" else "#ffffff", "#ffffff")
    top = 121 if variant == "rotated" else 32
    text(45, top, "ALDER RIDGE MATERIALS", 12, True, ACCENT)
    text(45, top + 32, "Steel purchase specification certificate", 23, True)
    line(45, top + 48, 605, top + 48)
    for key, label, value in [("po", "PURCHASE ORDER ID", po), ("grade", "GRADE", grade)]:
        x0, y0, x1, y1 = boxes[key]
        rect((x0, y0, x1, y1), "#f3f7f3")
        text(x0 + 8, y0 + 15, label, 8, True, ACCENT)
        text(x0 + 8, y0 + 34, value, 14, True)

    x0, y0, x1, y1 = boxes["mass"]
    text(x0, y0 - 12, "Table 1. Purchased material", 12, True)
    rect((x0, y0, x1, y1), "#ffffff")
    rect((x0, y0, x1, y0 + 35), "#dce9df")
    first = x0 + (x1 - x0) // 2
    second = x0 + (x1 - x0) * 3 // 4
    line(first, y0, first, y1)
    line(second, y0, second, y1)
    for x, label, value in [(x0, "Item", "Steel coil"), (first, "Mass", mass), (second, "Unit", "tonne")]:
        text(x + 12, y0 + 23, label, 11, True)
        text(x + 12, y0 + 61, value, 15, label != "Item")

    rect((45, 372, 605, 421), "#f1f5f0")
    text(57, 392, "SYNTHETIC DEMONSTRATION CERTIFICATE", 10, True, ACCENT)
    text(57, 409, "Fictional supplier and reference values for local data review.", 10)
    line(45, 447, 605, 447)
    text(45, 471, "Alder Ridge Materials  /  Purchase records", 9, color=ACCENT)
    text(554, 471, "PAGE 1", 9, True, ACCENT)
    return marks


def make_raster(marks, variant):
    raster = Image.new("RGB", (650 * SCALE, 500 * SCALE), "white")
    draw = ImageDraw.Draw(raster)
    fonts = {}
    for mark in marks:
        scaled = tuple(int(value * SCALE) for value in mark.xy)
        if mark.kind == "text":
            key = ("Vera Bold" if mark.bold else "Vera", mark.size)
            if key not in fonts:
                fonts[key] = ImageFont.truetype(str(FONT_DIR / FONT_FILES[key[0]]), mark.size * SCALE)
            draw.text(scaled, mark.text, font=fonts[key], fill=mark.color, anchor="ls")
        elif mark.kind == "rect":
            draw.rectangle(scaled, fill=mark.fill, outline=mark.color, width=SCALE)
        else:
            draw.line(scaled, fill=mark.color, width=SCALE)
    if variant == "scanned":
        for y in range(8, raster.height, 13):
            for x in range((y * 17) % 31, raster.width, 47):
                if raster.getpixel((x, y)) == (248, 246, 238):
                    raster.putpixel((x, y), (232, 228, 218))
    return raster


def make_pdf(marks, raster, variant):
    for name, file_name in FONT_FILES.items():
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file_name)))
    output = BytesIO()
    canvas = Canvas(output, pagesize=(720, 560) if variant == "rotated" else (650, 500),
                    invariant=True, pageCompression=True)
    canvas.setTitle("Synthetic steel purchase specification certificate")
    canvas.setAuthor("Alder Ridge Materials (fictional)")
    if variant == "rotated":
        canvas.setPageRotation(90)
        canvas.setCropBox((25, 35, 525, 685))
        canvas.transform(0, 1, -1, 0, 525, 35)
    if variant == "scanned":
        canvas.drawImage(ImageReader(raster), 0, 0, width=650, height=500)
    for mark in marks:
        if mark.kind == "text":
            x, y = mark.xy
            font = "Vera Bold" if mark.bold else "Vera"
            canvas.setFillColor(HexColor(mark.color))
            text = canvas.beginText(x, 500 - y)
            text.setFont(font, mark.size)
            if variant == "scanned":
                text.setTextRenderMode(3)
            text.textOut(mark.text)
            canvas.drawText(text)
        elif variant != "scanned":
            canvas.setStrokeColor(HexColor(mark.color))
            x0, y0, x1, y1 = mark.xy
            if mark.kind == "rect":
                if mark.fill:
                    canvas.setFillColor(HexColor(mark.fill))
                canvas.rect(x0, 500 - y1, x1 - x0, y1 - y0, fill=int(mark.fill is not None))
            else:
                canvas.line(x0, 500 - y0, x1, 500 - y1)
    canvas.showPage()
    canvas.save()
    return output.getvalue()


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()


def make_packet(variant="native", *, serial=42, grade="TH550", mass="1.250", blocked=False, partial=False):
    po = f"PO-2026-{serial:04d}"
    name = f"demo-{variant}-{serial:04d}"
    if blocked:
        name += "-corrupt"
    elif partial:
        name += "-partial"
    source_type = "scanned" if variant == "scanned" else "native"
    text_route = "ocr_text_extraction" if variant == "scanned" else "native_text_extraction"
    boxes = REGIONS[variant]
    regions = [
        {"id": key, "class": "Table" if key == "mass" else "Text", "bbox": box,
         "region_status": "accepted", "route": "table_extraction" if key == "mass" else text_route,
         "extraction_authorized": True, "decision_reason": "Synthetic layout region.",
         "cells": [] if key == "mass" else None}
        for key, box in boxes.items()
    ]
    regions.append({"id": "art", "class": "Decoration", "bbox": [45, 372, 605, 421],
                    "region_status": "rejected", "route": "skip_non_target", "extraction_authorized": False})
    status = "failed" if blocked else ("partial" if partial else "ok")
    if blocked:
        pdf = f"%PDF-1.7\nSynthetic truncated certificate {serial}\n".encode()
        png = None
    else:
        marks = layout(variant, po, grade, mass)
        raster = make_raster(marks, variant)
        pdf = make_pdf(marks, raster, variant)
        output = BytesIO()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Description", "Original synthetic demonstration raster")
        raster.save(output, "PNG", pnginfo=metadata)
        png = output.getvalue()

    documents = [{
        "id": "certificate", "file_name": "steel-certificate.pdf", "sha256": sha(pdf),
        "page_count": 0 if blocked else 1, "status": status, "source_type": source_type,
        "extraction_authorized": not blocked,
        "pages": [] if blocked else [{
            "page_index": 0, "page_number": 1, "status": "ok", "source_type": source_type,
            "text_layer_status": "hidden_ocr" if variant == "scanned" else "usable",
            "content_type": "mixed", "routing_strategy": "table_extraction",
            "width_pt": 650, "height_pt": 500, "rotation": 90 if variant == "rotated" else 0,
            "coordinate_space": SPACE, "regions": regions, "extraction_region_ids": list(boxes),
        }],
    }]
    if variant == "rotated" and not blocked:
        # Same basename with a different source identity in a partly failed run.
        documents.insert(0, {"id": "different-certificate", "file_name": "steel-certificate.pdf",
                             "sha256": sha(b"%PDF-1.7\nDifferent fixture identity\n"), "page_count": 0,
                             "status": "failed", "source_type": "unknown", "extraction_authorized": False,
                             "pages": []})
    manifest = encode({
        "schema_version": "1.0", "run_id": f"run-{name}", "software_version": "7.4.0",
        "created_at_utc": "2026-01-01T00:00:00Z",
        "status": "partial" if len(documents) == 2 else status, "documents": documents,
        "synthetic_fixture": True,
    })
    packet = {
        "schema_version": "review_packet.v1", "packet_id": name, "mode": "synthetic_demo",
        "router_document_id": "certificate", "manifest_sha256": sha(manifest),
        "page_images": [] if blocked else [{"page_number": 1, "png_sha256": sha(png)}],
        "observations": [] if blocked else [
            {"id": key, "field": field, "raw_value": value, "raw_unit": "kg" if key == "mass" else None,
             "page_number": 1, "region_id": key}
            for key, field, value in zip(("po", "grade", "mass"), FIELDS, (po, grade, mass))
        ],
    }
    parts = {"packet": encode(packet), "manifest": manifest, "pdf": pdf}
    if png is not None:
        parts["page_1"] = png
    return parts


def write_packet(directory, parts):
    directory.mkdir(parents=True, exist_ok=True)
    filenames = {"packet": "packet.json", "manifest": "manifest.json", "pdf": "source.pdf"}
    for name, payload in parts.items():
        (directory / filenames.get(name, f"{name}.png")).write_bytes(payload)


def batch_cases():
    """The check data is authored here and checked separately from adapter output."""
    for index in range(30):
        serial = 100 + index
        whole, fraction = 1 + index // 5, (250 + index * 17) % 1000
        grade = ("TH550", "MX420", "A350-Q")[index % 3]
        variant = LAYOUTS[index % 3]
        blocked, partial = index in {5, 23}, index in {13, 26}
        millitonne = whole * 1000 + fraction
        expected = {
            "purchase_order_id": f"PO-2026-{serial:04d}", "grade": grade,
            "quantity_kg": f"{millitonne}.000", "printed_mass": f"{whole}.{fraction:03d}",
            "po_bbox_pixels": [130, 100, 390, 200] if variant == "rotated" else (
                [90, 198, 470, 288] if variant == "native" else [90, 240, 470, 330]),
            "blocked_reason": ("Selected Router document status is failed." if blocked else
                               "Selected Router document status is partial." if partial else None),
        }
        parts = make_packet(variant, serial=serial, grade=grade, mass=expected["printed_mass"],
                            blocked=blocked, partial=partial)
        yield f"{index + 1:02d}-{variant}", parts, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--set", choices=["checked-in", "batch", "holdout", "controls"], default="checked-in")
    args = parser.parse_args()
    if args.set == "checked-in":
        write_packet(args.output / "success", make_packet())
        write_packet(args.output / "blocked", make_packet(serial=43, blocked=True))
    elif args.set == "holdout":
        write_packet(args.output / "holdout-rotated", make_packet("rotated", serial=314, grade="MX420", mass="2.375"))
    elif args.set == "controls":
        for variant in LAYOUTS:
            write_packet(args.output / variant, make_packet(variant, serial=50 + LAYOUTS.index(variant)))
        write_packet(args.output / "corrupt", make_packet(serial=53, blocked=True))
        write_packet(args.output / "partial", make_packet("scanned", serial=54, partial=True))
    else:
        expected = {}
        for name, parts, check in batch_cases():
            write_packet(args.output / name, parts)
            expected[name] = check
        (args.output / "expected.json").write_bytes(encode(expected))


if __name__ == "__main__":
    main()
