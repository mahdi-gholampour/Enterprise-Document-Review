"""Original models for the three versioned interchange contracts."""

import json
import math
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

PDF_LIMIT = 5 * 1024**2
MANIFEST_LIMIT = 2 * 1024**2
PACKET_LIMIT = 128 * 1024
PNG_LIMIT = 2 * 1024**2
REQUEST_LIMIT = 16 * 1024**2
PIXEL_LIMIT = 4_000_000
SELECTED_PAGE_LIMIT = 3
PAGE_REGION_LIMIT = 250
COORDINATE_SPACE = "displayed_cropbox_top_left_pdf_points"
FIELDS = {
    "purchase_order_id": "Purchase order ID",
    "grade": "Grade",
    "quantity": "Mass quantity",
}
PART_LIMITS = {"packet": PACKET_LIMIT, "manifest": MANIFEST_LIMIT, "pdf": PDF_LIMIT}
MODE_LABELS = {"synthetic_demo": "Synthetic fixture", "operator_supplied": "Human transcription"}
IMAGE_BOUNDARY = (
    "The supplier provides a raster from the same PDF bytes, zero-based page index and displayed "
    "CropBox. Hash checks identify the supplied and served byte sequences. The reviewer checks "
    "the visible evidence and can inspect the original PDF attachment. Image authenticity is "
    "unverified. The independent Work audit compares the PDF, unmodified Manifest, raster and overlay."
)


class ReviewError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def digest(payload: bytes) -> str:
    return sha256(payload).hexdigest()


def has_controls(value: str) -> bool:
    return any(unicodedata.category(char) in {"Cc", "Cs"} for char in value)


def clean_text(value: str) -> str:
    if has_controls(value):
        raise ValueError("control or surrogate character")
    return value


def utc_timestamp(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value)
        if "T" not in value or dt.utcoffset() is None or dt.utcoffset().total_seconds() != 0:
            raise ValueError
    except ValueError:
        raise ValueError("expected an ISO 8601 UTC timestamp") from None
    return value


def integer_token(value):
    if type(value) is not int:
        raise ValueError("expected a JSON integer token")
    return value


def finite_number(value):
    if type(value) not in {int, float}:
        raise ValueError("expected a finite JSON number")
    try:
        if math.isfinite(value):
            return value
    except OverflowError:
        pass
    raise ValueError("expected a finite JSON number")


def bbox_length(value):
    if type(value) is not list:
        raise ValueError("expected a JSON array")
    return value


Token = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Digest = Annotated[str, Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")]
SourceString = Annotated[str, Field(min_length=1), AfterValidator(clean_text)]
RawText = Annotated[str, Field(max_length=120, pattern=r"^[^\x00-\x1F\x7F-\x9F]*$"), AfterValidator(clean_text)]
UtcTime = Annotated[str, Field(json_schema_extra={"format": "date-time"}), AfterValidator(utc_timestamp)]
PositiveInteger = Annotated[int, Field(gt=0, json_schema_extra={"x-json-token": "integer"}),
                            BeforeValidator(integer_token)]
NonnegativeInteger = Annotated[int, Field(ge=0, json_schema_extra={"x-json-token": "integer"}),
                               BeforeValidator(integer_token)]
Number = Annotated[float, BeforeValidator(finite_number)]
PageDimension = Annotated[float, Field(gt=0, le=2000), BeforeValidator(finite_number)]
Box = Annotated[list[Number], BeforeValidator(bbox_length), Field(min_length=4, max_length=4)]
Rotation = Annotated[Literal[0, 90, 180, 270], BeforeValidator(integer_token),
                     Field(json_schema_extra={"x-json-token": "integer"})]
Mode = Literal["synthetic_demo", "operator_supplied"]
FieldName = Literal["purchase_order_id", "grade", "quantity"]
SourceStatus = Literal["ok", "partial", "failed"]
SourceType = Literal["native", "native_broken_layer", "scanned", "hybrid", "unknown"]
LayerStatus = Literal["usable", "partially_usable", "broken", "hidden_ocr", "absent", "unknown"]
ContentType = Literal["text_only", "table_only", "mixed", "no_target", "unknown"]
Route = Literal["native_text_extraction", "ocr_text_extraction", "table_extraction",
                "skip_non_target", "review_required"]
TargetClass = Literal["Text", "Table"]
RegionClass = Literal["Text", "Table", "Image", "Logo", "Stamp", "Signature", "Handwriting",
                      "Watermark", "Decoration", "Chart", "Formula", "NonTarget"]
RegionStatus = Literal["accepted", "uncertain", "rejected"]
Space = Literal["displayed_cropbox_top_left_pdf_points"]


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Projection(Contract):
    model_config = ConfigDict(extra="ignore")


class RouterRegion(Projection):
    id: SourceString
    region_class: RegionClass = Field(alias="class")
    bbox: Box
    region_status: RegionStatus
    route: Route
    extraction_authorized: bool
    decision_reason: Annotated[str, AfterValidator(clean_text)] | None = None


class RouterPage(Projection):
    page_index: NonnegativeInteger
    page_number: PositiveInteger
    status: SourceStatus
    source_type: SourceType
    text_layer_status: LayerStatus
    content_type: ContentType
    routing_strategy: Annotated[str, AfterValidator(clean_text)] = Field(
        description="Required page strategy metadata. Region routes use a separate enum."
    )
    width_pt: PageDimension
    height_pt: PageDimension
    rotation: Rotation
    coordinate_space: Space
    regions: Annotated[list[RouterRegion], Field(json_schema_extra={"maxItems": PAGE_REGION_LIMIT})]
    extraction_region_ids: list[SourceString]


class RouterDocumentIdentity(Contract):
    """Run-wide document identity with opaque details until selection."""

    model_config = ConfigDict(extra="allow")
    id: SourceString


class RouterDocument(RouterDocumentIdentity):
    model_config = ConfigDict(extra="ignore")

    file_name: SourceString
    sha256: Digest
    page_count: Annotated[NonnegativeInteger, Field(json_schema_extra={"maximum": SELECTED_PAGE_LIMIT})]
    status: SourceStatus
    source_type: SourceType
    extraction_authorized: bool
    pages: Annotated[list[RouterPage], Field(json_schema_extra={"maxItems": SELECTED_PAGE_LIMIT})]


class RouterManifest(Projection):
    """RunManifest envelope and run-wide document identities."""

    schema_version: Literal["1.0"]
    run_id: SourceString
    software_version: SourceString
    created_at_utc: UtcTime
    status: SourceStatus
    documents: Annotated[list[RouterDocumentIdentity], Field(min_length=1, json_schema_extra={"x-unique-by": "id"})]


class PageImage(Contract):
    page_number: PositiveInteger
    png_sha256: Digest


class Observation(Contract):
    id: Token
    field: FieldName
    raw_value: RawText | None
    raw_unit: RawText | None
    page_number: PositiveInteger | None
    region_id: SourceString | None


class ReviewPacket(Contract):
    schema_version: Literal["review_packet.v1"]
    packet_id: Token
    mode: Mode
    router_document_id: SourceString
    manifest_sha256: Digest
    page_images: Annotated[list[PageImage], Field(max_length=SELECTED_PAGE_LIMIT)]
    observations: Annotated[list[Observation], Field(max_length=30)]


class ApprovedSource(Contract):
    pdf_sha256: Digest
    manifest_sha256: Digest
    router_run_id: SourceString
    router_document_id: SourceString
    router_schema_version: Literal["1.0"]
    router_software_version: SourceString


class Decision(Contract):
    id: Token
    actor: Literal["quality_reviewer"]
    reason: Annotated[str, Field(min_length=5, max_length=240), AfterValidator(clean_text)]
    decided_at_utc: UtcTime


class Evidence(Contract):
    page_number: PositiveInteger
    region_id: SourceString
    region_class: TargetClass
    bbox: Box
    coordinate_space: Space
    page_width_pt: PageDimension
    page_height_pt: PageDimension
    image_sha256: Digest
    field_confirmation_id: Token


class ApprovedPurchaseOrder(Contract):
    value: Annotated[str, Field(min_length=12, max_length=12, pattern=r"^PO-[0-9]{4}-[0-9]{4}$")]
    unit: None
    evidence: Evidence


class ApprovedGrade(Contract):
    value: Annotated[str, Field(min_length=1, max_length=16, pattern=r"^[A-Z0-9][A-Z0-9-]{0,15}$")]
    unit: None
    evidence: Evidence


class ApprovedQuantity(Contract):
    value: Annotated[str, Field(
        pattern=r"^(?:[1-9][0-9]{0,8}\.[0-9]{3}|0\.(?:[1-9][0-9]{2}|0[1-9][0-9]|00[1-9]))$",
        json_schema_extra={"not": {"pattern": "[^0-9.]"}},
    )]
    unit: Literal["kg"]
    evidence: Evidence


class ApprovedFields(Contract):
    purchase_order_id: ApprovedPurchaseOrder
    grade: ApprovedGrade
    quantity: ApprovedQuantity


class ApprovedDocument(Contract):
    schema_version: Literal["approved_document.v1"]
    document_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")]
    revision: PositiveInteger
    mode: Mode
    document_type: Literal["steel_purchase_specification_certificate"]
    source: ApprovedSource
    decision: Decision
    fields: ApprovedFields


SCHEMAS = {
    "router_manifest.v1.json": (RouterManifest,
        "Run envelope and unique document identities are validated run-wide. The separate "
        "packet ID selects the document evaluated against the selected-document definition and "
        "its page, region and geometry limits. Raw Manifest bytes are preserved. The selected "
        "PDF is matched by SHA-256. " + IMAGE_BOUNDARY),
    "review_packet.v1.json": (ReviewPacket,
        "Manifest, PDF and supplied PNGs are verified against their declared digests. "
        + IMAGE_BOUNDARY),
    "approved_document.v1.json": (ApprovedDocument,
        "Each confirmation records manual visual review. image_sha256 identifies the raw PNG. "
        + IMAGE_BOUNDARY),
}


def write_schemas(directory: Path) -> None:
    for name, (model, description) in SCHEMAS.items():
        projection = model.model_json_schema()
        if model is RouterManifest:
            selected = RouterDocument.model_json_schema()
            projection["$defs"].update(selected.pop("$defs"))
            projection["$defs"]["RouterDocument"] = selected
            projection["properties"]["documents"]["x-selected-document"] = {
                "id_from": "review_packet.v1.json#/properties/router_document_id",
                "$ref": "#/$defs/RouterDocument",
            }
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "./" + name,
            **projection,
            "description": description,
        }
        (directory / name).write_bytes(json_bytes(schema))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _finite_float(value: str) -> float:
    return finite_number(float(value))


def parse_contract(payload: bytes, model: type[Contract], label: str):
    try:
        value = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object,
                           parse_float=_finite_float, parse_constant=_finite_float)
    except (ValueError, RecursionError):
        raise ReviewError(f"{label}_json", "Use UTF-8 JSON with unique keys and finite numbers.") from None
    return validate_contract(value, model, label)


def validate_contract(value, model: type[Contract], label: str):
    try:
        return model.model_validate(value)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        if issue["type"] in {"literal_error", "enum"}:
            raise ReviewError(f"{label}_enum", f"The {label} contains an unsupported version or enum.") from None
        raise ReviewError(f"{label}_structure", f"The {label} has missing or incorrectly typed fields.") from None


def normalize_field(field: str, raw_value: str | None, raw_unit: str | None) -> tuple[str, str | None]:
    if field not in FIELDS:
        raise ReviewError("field_unknown", "Choose one of the three certificate fields.")
    if raw_value is not None and type(raw_value) is not str:
        raise ReviewError("value_format", "Use a text value.")
    if raw_value is None or not raw_value.strip(" "):
        raise ReviewError("value_missing", "Enter a field value.")
    if len(raw_value) > 120 or has_controls(raw_value):
        raise ReviewError("value_format", "Use a value of at most 120 characters without control characters.")
    value = raw_value.strip(" ")
    if field == "quantity":
        if raw_unit not in {"kg", "tonne"}:
            raise ReviewError("unit_unsupported", "Use kg or tonne with the quantity.")
        if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,3})?", value):
            raise ReviewError("quantity_format", "Use an unsigned decimal with up to three fractional digits.")
        kg = Decimal(value) * (1000 if raw_unit == "tonne" else 1)
        if not 0 < kg <= Decimal("999999999.999"):
            raise ReviewError("quantity_range", "Enter a mass above 0 and at most 999999999.999 kg.")
        return format(kg, ".3f"), "kg"
    if raw_unit is not None:
        raise ReviewError("unit_unexpected", "Use a unit only for mass quantity.")
    pattern = r"PO-[0-9]{4}-[0-9]{4}" if field == "purchase_order_id" else r"[A-Z0-9][A-Z0-9-]{0,15}"
    if not re.fullmatch(pattern, value):
        raise ReviewError("value_format", f"Use the demo format for {FIELDS[field].lower()}.")
    return value, None
