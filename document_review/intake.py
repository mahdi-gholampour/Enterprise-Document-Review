"""Validate named packet bytes, preserving originals and preparing display PNGs."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from struct import unpack_from
from zlib import crc32

from PIL import Image, UnidentifiedImageError

from .contracts import (
    PAGE_REGION_LIMIT, PART_LIMITS, PIXEL_LIMIT, PNG_LIMIT, REQUEST_LIMIT, SELECTED_PAGE_LIMIT,
    ReviewError, ReviewPacket,
    RouterDocument, RouterManifest, RouterPage, RouterRegion, digest, parse_contract, validate_contract,
)

PAGE_PART = re.compile(r"page_[1-3]")
PNG_IHDR_PREFIX = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"


@dataclass(frozen=True)
class Raster:
    served: bytes
    raw_sha256: str
    served_sha256: str
    width: int
    height: int


@dataclass(frozen=True)
class ValidatedIntake:
    packet: ReviewPacket
    manifest: RouterManifest
    document: RouterDocument
    originals: dict[str, bytes]
    rasters: dict[int, Raster]
    boxes: dict[tuple[int, str], list[float]]
    processing_reasons: list[str]
    fingerprint: str


def part_limit(name: str) -> int:
    if name in PART_LIMITS:
        return PART_LIMITS[name]
    if PAGE_PART.fullmatch(name):
        return PNG_LIMIT
    raise ReviewError("unknown_part", "Send packet, manifest, PDF and only declared page PNG parts.")


def read_part(name, stream) -> bytes:
    limit = part_limit(name)
    payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ReviewError("part_too_large", "An input file exceeds its byte limit.", 413)
    return payload


def read_folder(folder: Path) -> dict[str, bytes]:
    fixed = {"packet.json": "packet", "manifest.json": "manifest", "source.pdf": "pdf"}
    parts = {}
    try:
        for path in folder.iterdir():
            if not path.is_file() or path.is_symlink():
                raise ReviewError("unknown_part", "Use a folder containing only the named packet files.")
            name = fixed.get(path.name, path.stem if path.suffix == ".png" else path.name)
            if path.name not in fixed and not re.fullmatch(r"page_[1-3]\.png", path.name):
                raise ReviewError("unknown_part", "Use only the fixed packet filenames.")
            with path.open("rb") as stream:
                parts[name] = read_part(name, stream)
    except OSError:
        raise ReviewError("packet_folder", "The packet folder could not be read.") from None
    return parts


def _fingerprint(parts: dict[str, bytes]) -> str:
    hash_ = sha256()
    for name, payload in sorted(parts.items()):
        token = name.encode("ascii")
        hash_.update(len(token).to_bytes(4, "big"))
        hash_.update(token)
        hash_.update(len(payload).to_bytes(8, "big"))
        hash_.update(payload)
    return hash_.hexdigest()


def _unique(values, code: str, what: str):
    if len(values) != len(set(values)):
        raise ReviewError(code, f"Use unique {what}.")


def _clipped_box(region: RouterRegion, page: RouterPage) -> list[float]:
    x0, y0, x1, y1 = region.bbox
    right = min(x1, page.width_pt)
    bottom = min(y1, page.height_pt)
    if (x0 < 0 or y0 < 0 or x1 > page.width_pt + 1 or y1 > page.height_pt + 1
            or x0 >= right or y0 >= bottom):
        raise ReviewError("region_geometry", "A region falls outside the allowable displayed CropBox.")
    return [x0, y0, right, bottom]


def _regions(page: RouterPage) -> dict[str, list[float]]:
    if len(page.regions) > PAGE_REGION_LIMIT:
        raise ReviewError("region_limit", "Use at most 250 regions on a selected page.")
    _unique([region.id for region in page.regions], "duplicate_region", "region IDs per page")
    _unique(page.extraction_region_ids, "duplicate_extraction", "extraction region references")
    authorized = set()
    boxes = {}
    for region in page.regions:
        boxes[region.id] = _clipped_box(region, page)
        target = region.region_class in {"Text", "Table"}
        if not target and (region.route != "skip_non_target" or region.extraction_authorized):
            raise ReviewError("non_target_route", "Non-target regions must have the skip route and no authorization.")
        if region.extraction_authorized:
            if region.region_status != "accepted":
                raise ReviewError("region_authorization", "Extraction authorization requires an accepted target region.")
            authorized.add(region.id)
    if not set(page.extraction_region_ids) <= authorized:
        raise ReviewError("extraction_reference", "Extraction entries must reference authorized accepted Text or Table regions.")
    return boxes


def _png_dimensions(raw: bytes) -> tuple[int, int]:
    # The signature, IHDR length/type, 13-byte body and CRC occupy the first 33 bytes.
    if len(raw) < 33 or not raw.startswith(PNG_IHDR_PREFIX):
        raise ReviewError("png_invalid", "A declared page image must start with a complete PNG header.")
    width, height = unpack_from(">II", raw, 16)
    if not width or not height or crc32(raw[12:29]) != unpack_from(">I", raw, 29)[0]:
        raise ReviewError("png_invalid", "A declared page image has an invalid PNG header.")
    if width * height > PIXEL_LIMIT:
        raise ReviewError("png_pixels", "Use a PNG with at most 4 megapixels.", 413)
    return width, height


def _raster(raw: bytes, page: RouterPage) -> Raster:
    width, height = _png_dimensions(raw)
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            if image.size != (width, height):
                raise ReviewError("png_invalid", "The decoded image does not match the PNG header.")
            if image.n_frames != 1 or getattr(image, "is_animated", False):
                raise ReviewError("png_frames", "Use a single-frame PNG.")
            image.verify()
        width_pt, height_pt = page.width_pt, page.height_pt
        # Compare the scale intervals by cross multiplication to avoid dividing by tiny dimensions.
        if ((width - 1) * height_pt > (height + 1) * width_pt
                or (height - 1) * width_pt > (width + 1) * height_pt):
            raise ReviewError("png_scale", "The raster dimensions do not match one displayed CropBox scale.")
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            # Keep alpha where present and drop all metadata from the display copy.
            alpha = "A" in image.getbands() or "transparency" in image.info
            pixels = image.convert("RGBA" if alpha else "RGB")
            pixels.info.clear()
            output = BytesIO()
            pixels.save(output, "PNG")
    except Image.DecompressionBombError:
        raise ReviewError("png_pixels", "Use a PNG with at most 4 megapixels.", 413) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, OverflowError):
        raise ReviewError("png_invalid", "A declared page image could not be decoded as PNG.") from None
    served = output.getvalue()
    return Raster(served, digest(raw), digest(served), width, height)


def validate_intake(parts: dict[str, bytes]) -> ValidatedIntake:
    if sum(map(len, parts.values())) > REQUEST_LIMIT:
        raise ReviewError("request_too_large", "Use a packet at most 16 MiB in total.", 413)
    for name, payload in parts.items():
        if len(payload) > part_limit(name):
            raise ReviewError("part_too_large", "An input file exceeds its byte limit.", 413)
    if not PART_LIMITS.keys() <= parts.keys():
        raise ReviewError("missing_part", "Supply the packet JSON, Manifest JSON and source PDF.")
    packet = parse_contract(parts["packet"], ReviewPacket, "packet")
    if digest(parts["manifest"]) != packet.manifest_sha256:
        raise ReviewError("manifest_digest", "The supplied Manifest does not match the packet digest.")
    manifest = parse_contract(parts["manifest"], RouterManifest, "manifest")
    _unique([doc.id for doc in manifest.documents], "duplicate_document", "Router document IDs")
    entry = next((doc for doc in manifest.documents if doc.id == packet.router_document_id), None)
    if entry is None:
        raise ReviewError("pdf_identity", "The selected Router entry must identify the supplied PDF by a matching SHA-256.")
    selected = validate_contract({"id": entry.id, **(entry.model_extra or {})}, RouterDocument, "manifest")
    if selected.sha256 == "0" * 64 or selected.sha256 != digest(parts["pdf"]):
        raise ReviewError("pdf_identity", "The selected Router entry must identify the supplied PDF by a matching SHA-256.")
    if not parts["pdf"].startswith(b"%PDF-"):
        raise ReviewError("pdf_format", "Use PDF bytes beginning with a PDF header.")
    if selected.page_count != len(selected.pages) or selected.page_count > SELECTED_PAGE_LIMIT or (
        selected.page_count == 0 and selected.status != "failed"
    ):
        raise ReviewError("page_count", "The selected document must have a consistent page count of at most three.")

    pages = {}
    boxes = {}
    processing_reasons = []
    if selected.status != "ok":
        processing_reasons.append(f"Selected Router document status is {selected.status}.")
    for number, page in enumerate(selected.pages, 1):
        if page.page_number != number or page.page_index != number - 1:
            raise ReviewError("page_sequence", "Use consecutive page numbers and matching zero-based page indexes.")
        pages[number] = page
        boxes.update({(number, key): box for key, box in _regions(page).items()})
        if page.status != "ok":
            processing_reasons.append(f"Selected page {number} status is {page.status}.")

    _unique([declaration.page_number for declaration in packet.page_images], "duplicate_image", "page image declarations")
    declared = {item.page_number for item in packet.page_images}
    if not declared <= pages.keys() or not {n for n, p in pages.items() if p.status == "ok"} <= declared:
        raise ReviewError("page_image_reference", "Declare an image for every OK page and refer only to selected pages.")
    if parts.keys() != PART_LIMITS.keys() | {f"page_{n}" for n in declared}:
        raise ReviewError("page_image_parts", "Supply exactly the declared PNG parts.")
    rasters = {}
    for item in packet.page_images:
        raw = parts[f"page_{item.page_number}"]
        if digest(raw) != item.png_sha256:
            raise ReviewError("png_digest", "A supplied page PNG does not match its declared digest.")
        rasters[item.page_number] = _raster(raw, pages[item.page_number])

    _unique([item.id for item in packet.observations], "duplicate_observation", "observation IDs")
    for item in packet.observations:
        pair = (item.page_number, item.region_id)
        if pair != (None, None) and pair not in boxes:
            raise ReviewError("observation_reference", "Link an observation to an existing region or omit both references.")
        if item.field != "quantity" and item.raw_unit is not None:
            raise ReviewError("observation_unit", "Use a unit only for quantity observations.")
    return ValidatedIntake(packet, manifest, selected, parts.copy(), rasters, boxes,
                           processing_reasons, _fingerprint(parts))
