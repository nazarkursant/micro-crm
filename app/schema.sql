PRAGMA user_version = 9;

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY,
    parent_id INTEGER REFERENCES collections(id),
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    highest_number INTEGER NOT NULL DEFAULT 0,
    -- SKU prefix (MOD, SSH…), made once when the collection is created; renaming or moving keeps it.
    code TEXT NOT NULL DEFAULT '',
    -- One of the preset colours, or '' (a sub-collection then shows its parent's colour).
    color TEXT NOT NULL DEFAULT '',
    -- An ordered list of attribute definitions for this collection.
    attributes TEXT NOT NULL DEFAULT '[]'
);
CREATE UNIQUE INDEX IF NOT EXISTS collection_name ON collections (COALESCE(parent_id, 0), name_key);
CREATE UNIQUE INDEX IF NOT EXISTS collection_code ON collections (code) WHERE code <> '';

CREATE TABLE IF NOT EXISTS designs (
    id TEXT PRIMARY KEY,
    collection_id INTEGER NOT NULL REFERENCES collections(id),
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    model_id TEXT NOT NULL REFERENCES files(id) DEFERRABLE INITIALLY DEFERRED,
    import_key TEXT NOT NULL UNIQUE,
    import_signature TEXT NOT NULL,
    entry_listing_id TEXT NOT NULL REFERENCES listings(id) DEFERRABLE INITIALLY DEFERRED,
    -- Notes read from a folder import's README or text files; the owner can edit them.
    info TEXT NOT NULL DEFAULT '',
    UNIQUE (collection_id, number)
);

CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY,
    design_id TEXT NOT NULL REFERENCES designs(id),
    kind TEXT NOT NULL CHECK (kind IN ('physical', 'digital')),
    title TEXT NOT NULL DEFAULT '',
    sku TEXT NOT NULL DEFAULT '',
    aliases TEXT NOT NULL DEFAULT '',
    cover_id TEXT REFERENCES files(id),
    price_cents INTEGER,
    stock INTEGER,
    etsy_url TEXT NOT NULL DEFAULT '',
    site_url TEXT NOT NULL DEFAULT '',
    UNIQUE (design_id, kind)
);
-- Title comes from the Etsy link's words; SKU is <collection code>-<number>-<P|D>.
CREATE UNIQUE INDEX IF NOT EXISTS listing_sku ON listings (sku) WHERE sku <> '';

-- Options on one listing (colour, size): each has its own price and stock, nothing else.
CREATE TABLE IF NOT EXISTS variants (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    price_cents INTEGER,
    stock INTEGER,
    UNIQUE (listing_id, position)
);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    design_id TEXT NOT NULL REFERENCES designs(id),
    listing_id TEXT REFERENCES listings(id),
    -- 'part': another STL of the design (e.g. a disc or riser), kept beside the model.
    role TEXT NOT NULL CHECK (role IN ('model', 'part', 'raw', 'ready', 'attribute')),
    original_name TEXT NOT NULL,
    storage_path TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS files_by_listing ON files (listing_id, role);
CREATE INDEX IF NOT EXISTS files_by_content ON files (sha256);

CREATE TABLE IF NOT EXISTS attribute_values (
    design_id TEXT NOT NULL REFERENCES designs(id) ON DELETE CASCADE,
    attribute_id TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('text', 'file', 'image')),
    value TEXT,
    file_id TEXT UNIQUE REFERENCES files(id) ON DELETE CASCADE,
    CHECK ((type = 'text' AND value IS NOT NULL AND file_id IS NULL)
        OR (type IN ('file', 'image') AND value IS NULL AND file_id IS NOT NULL)),
    PRIMARY KEY (design_id, attribute_id, type)
);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    design_id TEXT NOT NULL REFERENCES designs(id),
    listing_id TEXT REFERENCES listings(id),
    file_id TEXT REFERENCES files(id),
    message TEXT NOT NULL,
    happened_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS activity_by_design ON activity (design_id, id);

-- One row per site update prompt: the listing's public fields when the prompt was made.
-- The newest confirmed row is what the website shows; the next prompt asks only for the differences.
CREATE TABLE IF NOT EXISTS site_updates (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    confirmed_at TEXT
);
CREATE INDEX IF NOT EXISTS site_updates_by_listing ON site_updates (listing_id, confirmed_at);
