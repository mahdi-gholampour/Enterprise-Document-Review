CREATE TABLE IF NOT EXISTS accounts (
    actor TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    packet_id TEXT UNIQUE NOT NULL,
    pdf_sha256 TEXT UNIQUE NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    router_run_id TEXT NOT NULL,
    router_document_id TEXT NOT NULL,
    router_schema_version TEXT NOT NULL,
    router_software_version TEXT NOT NULL,
    file_name TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation > 0),
    revision INTEGER NOT NULL CHECK (revision > 0),
    processing_reasons TEXT NOT NULL,
    received_at TEXT NOT NULL,
    intake_fingerprint TEXT NOT NULL,
    FOREIGN KEY (id, revision) REFERENCES revisions(document_id, number)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE IF NOT EXISTS revisions (
    document_id TEXT NOT NULL REFERENCES documents(id),
    number INTEGER NOT NULL CHECK (number > 0),
    PRIMARY KEY (document_id, number)
);
CREATE TABLE IF NOT EXISTS artifacts (
    document_id TEXT NOT NULL REFERENCES documents(id),
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    body BLOB NOT NULL,
    PRIMARY KEY (document_id, name)
);
CREATE TABLE IF NOT EXISTS pages (
    document_id TEXT NOT NULL REFERENCES documents(id),
    number INTEGER NOT NULL,
    status TEXT NOT NULL,
    width REAL NOT NULL,
    height REAL NOT NULL,
    rotation INTEGER NOT NULL,
    coordinate_space TEXT NOT NULL,
    source_type TEXT NOT NULL,
    text_layer_status TEXT NOT NULL,
    content_type TEXT NOT NULL,
    routing_strategy TEXT NOT NULL,
    image_sha256 TEXT,
    served_sha256 TEXT,
    raster_width INTEGER,
    raster_height INTEGER,
    PRIMARY KEY (document_id, number)
);
CREATE TABLE IF NOT EXISTS regions (
    document_id TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    id TEXT NOT NULL,
    class TEXT NOT NULL,
    bbox TEXT NOT NULL,
    status TEXT NOT NULL,
    route TEXT NOT NULL,
    extraction_authorized INTEGER NOT NULL CHECK (extraction_authorized IN (0, 1)),
    decision_reason TEXT,
    PRIMARY KEY (document_id, page_number, id),
    FOREIGN KEY (document_id, page_number) REFERENCES pages(document_id, number)
);
CREATE TABLE IF NOT EXISTS observations (
    document_id TEXT NOT NULL REFERENCES documents(id),
    id TEXT NOT NULL,
    field TEXT NOT NULL,
    raw_value TEXT,
    raw_unit TEXT,
    page_number INTEGER,
    region_id TEXT,
    CHECK ((page_number IS NULL) = (region_id IS NULL)),
    PRIMARY KEY (document_id, id),
    FOREIGN KEY (document_id, page_number, region_id) REFERENCES regions(document_id, page_number, id)
);
CREATE TABLE IF NOT EXISTS events (
    sequence INTEGER PRIMARY KEY,
    id TEXT UNIQUE NOT NULL,
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    detail TEXT NOT NULL,
    FOREIGN KEY (document_id, revision) REFERENCES revisions(document_id, number)
);
CREATE INDEX IF NOT EXISTS event_history ON events(document_id, sequence);
CREATE TABLE IF NOT EXISTS confirmations (
    id TEXT PRIMARY KEY REFERENCES events(id),
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    field TEXT NOT NULL,
    raw_value TEXT NOT NULL,
    raw_unit TEXT,
    value TEXT NOT NULL,
    unit TEXT,
    page_number INTEGER NOT NULL,
    region_id TEXT NOT NULL,
    observation_id TEXT,
    FOREIGN KEY (document_id, revision) REFERENCES revisions(document_id, number),
    FOREIGN KEY (document_id, page_number, region_id) REFERENCES regions(document_id, page_number, id),
    FOREIGN KEY (document_id, observation_id) REFERENCES observations(document_id, id),
    UNIQUE (document_id, generation)
);
CREATE INDEX IF NOT EXISTS confirmation_history
    ON confirmations(document_id, revision, field, generation DESC);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY REFERENCES events(id),
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    body BLOB NOT NULL,
    FOREIGN KEY (document_id, revision) REFERENCES revisions(document_id, number),
    UNIQUE (document_id, revision)
);
CREATE TABLE IF NOT EXISTS action_receipts (
    document_id TEXT NOT NULL REFERENCES documents(id),
    actor TEXT NOT NULL,
    operation TEXT NOT NULL,
    action_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    receipt TEXT NOT NULL,
    PRIMARY KEY (document_id, actor, operation, action_key)
);
