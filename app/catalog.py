"""Catalog operations and verified copies for one local library."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

CHUNK_SIZE = 1024 * 1024
PHOTO_SUFFIXES = {
    ".avif", ".bmp", ".dng", ".gif", ".heic", ".heif", ".jpeg",
    ".jpg", ".png", ".tif", ".tiff", ".webp",
}
PROJECTS = {"physical": "Physical objects", "digital": "Digital downloads"}
SCHEMA_VERSION = 9
MIGRATE_1_TO_2 = """
ALTER TABLE listings ADD COLUMN price_cents INTEGER;
ALTER TABLE listings ADD COLUMN stock INTEGER;
ALTER TABLE listings ADD COLUMN etsy_url TEXT NOT NULL DEFAULT '';
ALTER TABLE listings ADD COLUMN site_url TEXT NOT NULL DEFAULT '';
CREATE TABLE variants (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    price_cents INTEGER,
    stock INTEGER,
    UNIQUE (listing_id, position)
);
PRAGMA user_version = 2;
"""
MIGRATE_2_TO_3 = """
CREATE TABLE site_updates (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id),
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    confirmed_at TEXT
);
CREATE INDEX site_updates_by_listing ON site_updates (listing_id, confirmed_at);
PRAGMA user_version = 3;
"""
MIGRATE_3_TO_4 = """
ALTER TABLE collections ADD COLUMN code TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX collection_code ON collections (code) WHERE code <> '';
"""
MIGRATE_4_TO_5 = """
ALTER TABLE collections ADD COLUMN color TEXT NOT NULL DEFAULT '';
"""
MIGRATE_5_TO_6 = ""  # data only: new sub-collection codes and SKUs (Catalog.new_item_codes)
# Files can be 'part' STLs and designs keep info text. SQLite can't change a CHECK in place, so `files`
# is rebuilt; migrate() turns foreign keys off around it and runs foreign_key_check before committing.
MIGRATE_6_TO_7 = """
ALTER TABLE designs ADD COLUMN info TEXT NOT NULL DEFAULT '';
CREATE TABLE files_v7 (
    id TEXT PRIMARY KEY,
    design_id TEXT NOT NULL REFERENCES designs(id),
    listing_id TEXT REFERENCES listings(id),
    role TEXT NOT NULL CHECK (role IN ('model', 'part', 'raw', 'ready')),
    original_name TEXT NOT NULL,
    storage_path TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO files_v7 (rowid, id, design_id, listing_id, role, original_name, storage_path, size, sha256, saved_at)
    SELECT rowid, id, design_id, listing_id, role, original_name, storage_path, size, sha256, saved_at FROM files ORDER BY rowid;
DROP TABLE files;
ALTER TABLE files_v7 RENAME TO files;
CREATE INDEX IF NOT EXISTS files_by_listing ON files (listing_id, role);
CREATE INDEX IF NOT EXISTS files_by_content ON files (sha256);
"""
MIGRATE_7_TO_8 = """
ALTER TABLE collections ADD COLUMN attributes TEXT NOT NULL DEFAULT '[]';
"""
MIGRATE_8_TO_9 = """
CREATE TABLE files_v9 (
    id TEXT PRIMARY KEY,
    design_id TEXT NOT NULL REFERENCES designs(id),
    listing_id TEXT REFERENCES listings(id),
    role TEXT NOT NULL CHECK (role IN ('model', 'part', 'raw', 'ready', 'attribute')),
    original_name TEXT NOT NULL,
    storage_path TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO files_v9 (rowid, id, design_id, listing_id, role, original_name, storage_path, size, sha256, saved_at)
    SELECT rowid, id, design_id, listing_id, role, original_name, storage_path, size, sha256, saved_at FROM files ORDER BY rowid;
DROP TABLE files;
ALTER TABLE files_v9 RENAME TO files;
CREATE INDEX files_by_listing ON files (listing_id, role);
CREATE INDEX files_by_content ON files (sha256);

CREATE TABLE attribute_values (
    design_id TEXT NOT NULL REFERENCES designs(id) ON DELETE CASCADE,
    attribute_id TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('text', 'file', 'image')),
    value TEXT,
    file_id TEXT UNIQUE REFERENCES files(id) ON DELETE CASCADE,
    CHECK ((type = 'text' AND value IS NOT NULL AND file_id IS NULL)
        OR (type IN ('file', 'image') AND value IS NULL AND file_id IS NOT NULL)),
    PRIMARY KEY (design_id, attribute_id, type)
);
"""
MAX_INFO = 100_000
TEXT_SUFFIXES = {".md", ".txt", ".markdown"}
# Preset collection colours ('' = none: a sub-collection then shows its parent's colour).
COLLECTION_COLORS = (
    "#f6c945", "#f29e4c", "#ef8a8a", "#e58fc4", "#b39ddb",
    "#7fa7e8", "#6cc4c9", "#8fcf8a", "#c2a27a", "#9aa1a8",
)
MAX_PRICE_CENTS = 100_000_000
MAX_STOCK = 1_000_000
MAX_VARIANTS = 50
ETSY_PROMPT_SKILL = "etsy-stl-listings"


class CatalogError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def new_id():
    return uuid4().hex


def folded(value):
    return unicodedata.normalize("NFC", " ".join(value.split())).casefold()


def basename(value):
    return value.replace("\\", "/").rsplit("/", 1)[-1]


def safe_stem(value, byte_limit=165):
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r'[/\\:<>|?*"\x00-\x1f\x7f]', "-", value).strip(" .")
    return value.encode()[:byte_limit].decode(errors="ignore").rstrip(" .") or "asset"


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", folded(value)).strip("-")[:76] or "asset"


def fingerprint(path):
    sha = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            size += len(chunk)
            sha.update(chunk)
    return size, sha.hexdigest()


def verify_stl(path, size):
    with path.open("rb") as source:
        header = source.read(84)
        if len(header) == 84:
            triangles = struct.unpack_from("<I", header, 80)[0]
            if triangles and 84 + 50 * triangles == size:
                return
        source.seek(0)
        sample = source.read(64 * 1024)
    if sample.lstrip().startswith(b"solid") and b"facet" in sample and b"vertex" in sample:
        return
    raise CatalogError("Choose a valid binary or ASCII STL with at least one triangle.")


def parse_price(value, label="price"):
    """US dollars as typed by the owner ("24", "$24.50", "1,200.00") -> cents; blank -> None."""
    text = re.sub(r"[\s,$]", "", str(value or ""))
    if not text:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = None
    if amount is None or not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal("0.01")):
        raise CatalogError(f"Enter the {label} in dollars, such as 24.00.")
    cents = int(amount * 100)
    if cents > MAX_PRICE_CENTS:
        raise CatalogError(f"Enter a {label} up to $1,000,000.")
    return cents


def parse_stock(value, label="stock"):
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    if not re.fullmatch(r"\d{1,7}", text) or int(text) > MAX_STOCK:
        raise CatalogError(f"Enter the {label} as a whole number from 0 to 1,000,000.")
    return int(text)


def money(cents):
    return "" if cents is None else f"${cents // 100:,}.{cents % 100:02d}"


def parse_url(value, label, hosts=None):
    text = str(value or "").strip()
    if not text:
        return ""
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if len(text) > 2000 or parts.scheme not in ("http", "https") or not host:
        raise CatalogError(f"Paste the full {label}, starting with https://.")
    if hosts and not any(host == allowed or host.endswith("." + allowed) for allowed in hosts):
        raise CatalogError(f"Paste a link from etsy.com for the {label}.")
    return text


SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}
SPECIAL_WORDS = {"stl": "STL", "3d": "3D", "diy": "DIY", "usa": "USA", "mm": "mm", "cm": "cm", "ml": "ml", "oz": "oz"}


def title_from_etsy(url):
    """The listing's words from its Etsy link: …/listing/123/spiral-bud-vase → "Spiral Bud Vase".
    Read offline from the link itself; Etsy shortens long titles there. Short etsy.me links have no words."""
    match = re.search(r"/listing/\d+/([^/?#]+)", urlsplit(url or "").path)
    if not match:
        return ""
    words = [word for word in re.split(r"[-_\s]+", unquote(match.group(1))) if word]
    shown = []
    for index, word in enumerate(words):
        lower = word.casefold()
        if lower in SPECIAL_WORDS:
            shown.append(SPECIAL_WORDS[lower])
        elif index and lower in SMALL_WORDS:
            shown.append(lower)
        else:
            shown.append(word[:1].upper() + word[1:])
    return " ".join(shown)[:200]


def code_base(name):
    """Collection name → SKU prefix: Modern → MOD, S-shaped → SSH, Bud Vase Mini → BVM."""
    tokens = [token.upper() for token in re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", name).casefold())]
    if not tokens:
        return "COL"
    if len(tokens) == 1:
        return tokens[0][:3]
    if len(tokens) == 2:
        return tokens[0][0] + tokens[1][:2]
    return "".join(token[0] for token in tokens[:3])


def first_letter(name):
    for char in unicodedata.normalize("NFKD", name).upper():
        if char.isascii() and char.isalnum():
            return char
    return "X"


def item_code(parent_name, name):
    """Sub-collection → SKU prefix: first letter of the top-level collection, then its own: 3d Printed/Modern → 3M."""
    return first_letter(parent_name) + first_letter(name)


def new_code(db, name, parent_name=None, exclude_id=None):
    """A free code: a sub-collection's comes from item_code, a top-level one's from code_base. A taken one gets 2, 3…"""
    base = item_code(parent_name, name) if parent_name is not None else code_base(name)
    code, attempt = base, 1
    while db.execute("SELECT 1 FROM collections WHERE code = ? AND id IS NOT ?", (code, exclude_id)).fetchone():
        attempt += 1
        code = f"{base}{attempt}"
    return code


def make_sku(code, number, kind):
    return f"{code}-{number:03d}-{'P' if kind == 'physical' else 'D'}"


def move_to_trash(path):
    """Move one file to the macOS Trash, where the owner can recover it."""
    try:
        subprocess.run(["/usr/bin/trash", str(path)], check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv", "-e",
             'tell application "Finder" to delete (POSIX file (item 1 of argv) as alias)', "-e", "end run", str(path)],
            check=True, capture_output=True, timeout=30,
        )


class Catalog:
    def __init__(self, root, trash=None):
        self.root = Path(root).resolve()
        self.staging = self.root / "staging"
        self.trash = trash

    def connect(self):
        db = sqlite3.connect(self.root / "catalog.sqlite", timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def read(self):
        db = self.connect()
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self):
        with self.read() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def initialize(self):
        self.staging.mkdir(parents=True, exist_ok=True)
        with self.read() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= version <= SCHEMA_VERSION:
                raise RuntimeError("This catalog needs a newer version of the Library.")
            db.execute("PRAGMA journal_mode = WAL")
            if not version:
                schema = Path(__file__).with_name("schema.sql").read_text()
                db.executescript("BEGIN IMMEDIATE;\n" + schema + "\nCOMMIT;")
            else:
                for step in range(version, SCHEMA_VERSION):
                    self.migrate(db, step)
            for staged in self.staging.glob("*.part"):
                self.reconcile(db, staged)
            for journal in self.staging.glob("*.json"):
                if not journal.with_suffix(".part").exists():
                    journal.unlink()
        for operation in self.staging.glob("replace-*"):
            self.finish_replace(operation)
        for operation in self.staging.glob("remove-*"):
            self.finish_removal(operation)
        for operation in self.staging.glob("move-*"):
            self.finish_move(operation)
        for operation in self.staging.glob("swap-*"):
            self.finish_swap(operation)

    def migrate(self, db, version):
        """Move the catalog from `version` to the next one. A full copy of the old catalog is kept beside it first."""
        script = {1: MIGRATE_1_TO_2, 2: MIGRATE_2_TO_3, 3: MIGRATE_3_TO_4, 4: MIGRATE_4_TO_5, 5: MIGRATE_5_TO_6,
                  6: MIGRATE_6_TO_7, 7: MIGRATE_7_TO_8, 8: MIGRATE_8_TO_9}[version]
        backup = self.root / f"catalog-before-v{version + 1}.sqlite"
        if not backup.exists():
            draft = backup.with_suffix(".tmp")
            draft.unlink(missing_ok=True)
            target = sqlite3.connect(draft)
            try:
                db.backup(target)
            finally:
                target.close()
            os.replace(draft, backup)
        rebuild_files = version in (6, 8)
        if rebuild_files:
            # Rebuilding `files` drops a table other tables point at; checked below before the commit.
            db.execute("PRAGMA foreign_keys = OFF")
        try:
            if version < 3:
                db.executescript("BEGIN IMMEDIATE;\n" + script + "\nCOMMIT;")
            else:
                # The transaction stays open across the SQL and the Python steps, so a failure undoes both.
                db.executescript("BEGIN IMMEDIATE;\n" + script)
                if version == 3:
                    self.fill_codes_and_titles(db)
                if version == 5:
                    self.new_item_codes(db)
                if version == 8:
                    for row in db.execute("SELECT id, attributes FROM collections WHERE attributes <> '[]'").fetchall():
                        attributes = [{**attribute, "id": new_id()} for attribute in json.loads(row["attributes"])]
                        db.execute("UPDATE collections SET attributes = ? WHERE id = ?",
                                   (json.dumps(attributes, ensure_ascii=False), row["id"]))
                if rebuild_files and db.execute("PRAGMA foreign_key_check").fetchall():
                    raise CatalogError("The catalog could not be upgraded: some links between records are broken.", 500)
                db.execute(f"PRAGMA user_version = {version + 1}")
                db.commit()
        except (sqlite3.Error, CatalogError):
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.execute("PRAGMA foreign_keys = ON")

    def fill_codes_and_titles(self, db):
        """v3 -> v4: give each collection its SKU code, fill empty SKUs, and take titles from Etsy links.
        A hand-typed title that the link's words replace is kept in the aliases, so search still finds it."""
        for row in db.execute("SELECT id, name FROM collections ORDER BY id").fetchall():
            db.execute("UPDATE collections SET code = ? WHERE id = ?", (new_code(db, row["name"]), row["id"]))
        rows = db.execute(
            """SELECT l.id, l.kind, l.title, l.sku, l.aliases, l.etsy_url, d.number, c.code
               FROM listings AS l JOIN designs AS d ON d.id = l.design_id
               JOIN collections AS c ON c.id = d.collection_id ORDER BY c.id, d.number, l.kind DESC"""
        ).fetchall()
        for row in rows:
            sku = row["sku"] or self.free_sku(db, row["code"], row["number"], row["kind"])
            title, aliases = row["title"], row["aliases"]
            if row["etsy_url"]:
                title = title_from_etsy(row["etsy_url"])
                if row["title"] and folded(row["title"]) != folded(title):
                    kept = [part.strip() for part in re.split(r"[,\n]", aliases) if part.strip()]
                    if folded(row["title"]) not in map(folded, kept):
                        aliases = ", ".join([*kept, row["title"].replace(",", " ")])[:1000]
            db.execute("UPDATE listings SET sku = ?, title = ?, aliases = ? WHERE id = ?", (sku, title, aliases, row["id"]))
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS listing_sku ON listings (sku) WHERE sku <> ''")

    def new_item_codes(self, db):
        """v5 -> v6: SKUs become first letter of the top-level collection + first letter of the sub-collection
        + number (MOD-001-P → 3M-001-P). A SKU still as generated moves to the new form and the old one joins
        the aliases; a hand-edited SKU stays as it is."""
        subs = db.execute(
            """SELECT c.id, c.name, c.code, p.name AS parent_name FROM collections AS c
               JOIN collections AS p ON p.id = c.parent_id ORDER BY c.id"""
        ).fetchall()
        old_codes = {row["id"]: row["code"] for row in subs}
        db.executemany("UPDATE collections SET code = '' WHERE id = ?", [(row["id"],) for row in subs])
        for row in subs:
            db.execute("UPDATE collections SET code = ? WHERE id = ?", (new_code(db, row["name"], row["parent_name"]), row["id"]))
        rows = db.execute(
            """SELECT l.id, l.kind, l.sku, l.aliases, l.design_id, d.number, d.collection_id, c.code
               FROM listings AS l JOIN designs AS d ON d.id = l.design_id
               JOIN collections AS c ON c.id = d.collection_id
               WHERE c.parent_id IS NOT NULL ORDER BY c.id, d.number, l.kind DESC"""
        ).fetchall()
        rows = [row for row in rows if re.fullmatch(
            re.escape(make_sku(old_codes[row["collection_id"]], row["number"], row["kind"])) + r"(-\d+)?", row["sku"])]
        db.executemany("UPDATE listings SET sku = '' WHERE id = ?", [(row["id"],) for row in rows])
        for row in rows:
            sku = self.free_sku(db, row["code"], row["number"], row["kind"])
            kept = [part.strip() for part in re.split(r"[,\n]", row["aliases"]) if part.strip()]
            aliases = row["aliases"]
            if folded(row["sku"]) not in map(folded, kept):
                aliases = ", ".join([*kept, row["sku"]])[:1000]
            db.execute("UPDATE listings SET sku = ?, aliases = ? WHERE id = ?", (sku, aliases, row["id"]))
            self.log(db, row["design_id"], row["id"], f"SKU {row['sku']} is now {sku} (new SKU format)")

    @staticmethod
    def free_sku(db, code, number, kind):
        """The generated SKU, or with a -2, -3… suffix in the rare case someone already typed it by hand."""
        base = make_sku(code, number, kind)
        sku, attempt = base, 1
        while db.execute("SELECT 1 FROM listings WHERE lower(sku) = lower(?)", (sku,)).fetchone():
            attempt += 1
            sku = f"{base}-{attempt}"
        return sku

    def path(self, relative):
        path = self.root / relative
        if not path.resolve().is_relative_to(self.root):
            raise CatalogError("That file is outside the local library.")
        return path

    def reconcile(self, db, staged):
        journal = staged.with_suffix(".json")
        if journal.exists():
            try:
                destination = self.path(json.loads(journal.read_text()))
            except (ValueError, CatalogError):
                destination = None
            if destination and destination.exists() and destination.samefile(staged):
                relative = destination.relative_to(self.root).as_posix()
                saved = db.execute("SELECT 1 FROM files WHERE storage_path = ?", (relative,)).fetchone()
                if not saved:
                    destination.unlink()
            journal.unlink()
        staged.unlink(missing_ok=True)

    @contextmanager
    def stage(self, stream):
        staged = self.staging / (new_id() + ".part")
        try:
            size = 0
            sha = hashlib.sha256()
            with staged.open("xb") as target:
                for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                    size += len(chunk)
                    if size > 512 * CHUNK_SIZE:
                        raise CatalogError("Each file must be 512 MB or smaller.", 413)
                    target.write(chunk)
                    sha.update(chunk)
                target.flush()
                os.fsync(target.fileno())
            if not size:
                raise CatalogError("This file is empty.")
            if fingerprint(staged) != (size, sha.hexdigest()):
                raise CatalogError("The staged copy could not be verified.", 500)
            yield staged, size, sha.hexdigest()
        finally:
            if staged.exists():
                with self.read() as db:
                    self.reconcile(db, staged)

    def save_file(self, db, staged, size, sha, directory, filename, original_name, design, listing, role):
        folder = self.path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        suffix = Path(filename).suffix
        stem = Path(filename).stem
        attempt = 1
        while True:
            name = filename if attempt == 1 else f"{stem}-{attempt}{suffix}"
            destination = folder / name
            relative = destination.relative_to(self.root).as_posix()
            if not db.execute("SELECT 1 FROM files WHERE storage_path = ?", (relative,)).fetchone():
                journal = staged.with_suffix(".json")
                with journal.open("w") as record:
                    json.dump(relative, record)
                    record.flush()
                    os.fsync(record.fileno())
                try:
                    os.link(staged, destination)
                except FileExistsError:
                    pass
                else:
                    break
            attempt += 1
        file_id = new_id()
        db.execute(
            """INSERT INTO files (id, design_id, listing_id, role, original_name, storage_path, size, sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (file_id, design, listing, role, original_name, relative, size, sha),
        )
        self.log(db, design, listing, f"Added {name}", file_id)
        return file_id

    @staticmethod
    def log(db, design, listing, message, file_id=None):
        db.execute(
            "INSERT INTO activity (design_id, listing_id, file_id, message) VALUES (?, ?, ?, ?)",
            (design, listing, file_id, message),
        )

    def collections(self):
        with self.read() as db:
            rows = db.execute(
                """SELECT c.id, c.name, c.parent_id, c.highest_number, c.code, c.color, c.attributes,
                          COALESCE(NULLIF(c.color, ''), parent.color, '') AS effective_color,
                          (SELECT COUNT(*) FROM designs WHERE collection_id = c.id) AS designs,
                          (SELECT COUNT(*) FROM collections WHERE parent_id = c.id) AS children,
                          (SELECT COUNT(*) FROM listings JOIN designs ON designs.id = listings.design_id
                           WHERE designs.collection_id = c.id AND listings.kind = 'physical') AS physical,
                          (SELECT COUNT(*) FROM listings JOIN designs ON designs.id = listings.design_id
                           WHERE designs.collection_id = c.id AND listings.kind = 'digital') AS digital
                   FROM collections AS c LEFT JOIN collections AS parent ON parent.id = c.parent_id
                   ORDER BY c.name_key"""
            )
            return [
                {**dict(row), "attributes": json.loads(row["attributes"]),
                 "next_filename": safe_stem(f"{row['name']} {row['highest_number'] + 1}") + ".stl"}
                for row in rows
            ]

    def collection(self, db, collection_id):
        row = db.execute("SELECT * FROM collections WHERE id = ?", (collection_id,)).fetchone()
        if not row:
            raise CatalogError("Choose an existing collection.", 404)
        return row

    def item_collection(self, db, collection_id):
        """Items live only in sub-collections: a top-level collection holds sub-collections, never designs."""
        collection = self.collection(db, collection_id)
        if collection["parent_id"] is None:
            raise CatalogError(
                f"{collection['name']} is a top-level collection. Items go in a sub-collection: "
                f"choose one inside {collection['name']}, or create one there first."
            )
        return collection

    @staticmethod
    def check_color(color):
        color = (color or "").strip().lower()
        if color and color not in COLLECTION_COLORS:
            raise CatalogError("Choose one of the collection colours, or No colour.")
        return color

    def create_collection(self, name, parent_id, color=""):
        name = " ".join(name.split())
        if not name or len(name.encode()) > 100:
            raise CatalogError("Enter a collection name up to 100 bytes.")
        color = self.check_color(color)
        with self.write() as db:
            parent = None
            if parent_id is not None:
                parent = self.collection(db, parent_id)
                if parent["parent_id"] is not None:
                    raise CatalogError("Choose a top-level collection as the parent.")
            existing = db.execute(
                "SELECT id FROM collections WHERE name_key = ? AND parent_id IS ?", (folded(name), parent_id),
            ).fetchone()
            if not existing:
                db.execute(
                    "INSERT INTO collections (name, name_key, parent_id, code, color) VALUES (?, ?, ?, ?, ?)",
                    (name, folded(name), parent_id, new_code(db, name, parent and parent["name"]), color),
                )
            return dict(db.execute(
                "SELECT id, name, parent_id, highest_number, code, color FROM collections WHERE name_key = ? AND parent_id IS ?",
                (folded(name), parent_id),
            ).fetchone())

    @staticmethod
    def check_attributes(attributes, previous):
        cleaned = []
        names = set()
        ids = set()
        previous_ids = {attribute["id"] for attribute in previous}
        by_name = {folded(attribute["name"]): attribute["id"] for attribute in previous}
        claimed = {attribute.get("id") for attribute in attributes}
        for attribute in attributes:
            name = attribute["name"].strip()
            kind = attribute["type"]
            if not name:
                raise CatalogError("Enter a name for each attribute.")
            key = folded(name)
            if key in names:
                raise CatalogError(f"Use a different name for each attribute. “{name}” is already in use.")
            if kind not in {"file", "image", "text"}:
                raise CatalogError("Choose File, Image, or Text for each attribute.")
            attribute_id = attribute.get("id")
            if attribute_id is not None and (attribute_id not in previous_ids or attribute_id in ids):
                raise CatalogError("An attribute changed while you were editing. Reopen Edit collection and try again.", 409)
            if attribute_id is None:
                existing_id = by_name.get(key)
                attribute_id = existing_id if existing_id and existing_id not in claimed else new_id()
            names.add(key)
            ids.add(attribute_id)
            cleaned.append({"id": attribute_id, "name": name, "type": kind})
        return cleaned

    def update_collection(self, collection_id, name, parent_id, color=None, attributes=None):
        """Edit a collection. Omitted colour and attributes keep their saved values."""
        name = " ".join(name.split())
        if not name or len(name.encode()) > 100:
            raise CatalogError("Enter a collection name up to 100 bytes.")
        with self.write() as db:
            collection = self.collection(db, collection_id)
            color = collection["color"] if color is None else self.check_color(color)
            if attributes is not None:
                attributes = json.dumps(self.check_attributes(attributes, json.loads(collection["attributes"])), ensure_ascii=False)
            designs = db.execute("SELECT COUNT(*) FROM designs WHERE collection_id = ?", (collection_id,)).fetchone()[0]
            if name != collection["name"] and designs:
                raise CatalogError(
                    "This collection has designs, and their names and STL files use its name, so it keeps its name. "
                    "You can still change its parent."
                )
            if parent_id is None and designs:
                raise CatalogError("This collection holds items, so it stays inside a top-level collection.")
            if parent_id is not None:
                if parent_id == collection_id:
                    raise CatalogError("A collection can't be its own parent.")
                if self.collection(db, parent_id)["parent_id"] is not None:
                    raise CatalogError("Choose a top-level collection as the parent.")
                if db.execute("SELECT 1 FROM collections WHERE parent_id = ?", (collection_id,)).fetchone():
                    raise CatalogError("This collection has its own sub-collections, so it stays at the top level.")
            if db.execute(
                "SELECT 1 FROM collections WHERE name_key = ? AND parent_id IS ? AND id <> ?",
                (folded(name), parent_id, collection_id),
            ).fetchone():
                raise CatalogError(f"There is already a collection called “{name}” there. Choose another name or parent.", 409)
            db.execute(
                """UPDATE collections SET name = ?, name_key = ?, parent_id = ?, color = ?,
                   attributes = COALESCE(?, attributes) WHERE id = ?""",
                (name, folded(name), parent_id, color, attributes, collection_id),
            )
            # A code follows the names until the collection's first design; after that it and the SKUs made from it stay.
            for row in db.execute(
                """SELECT c.id, c.name, c.code, p.name AS parent_name FROM collections AS c
                   LEFT JOIN collections AS p ON p.id = c.parent_id
                   WHERE (c.id = ? OR c.parent_id = ?)
                     AND c.highest_number = 0""",
                (collection_id, collection_id),
            ).fetchall():
                code = new_code(db, row["name"], row["parent_name"], row["id"])
                if code != row["code"]:
                    db.execute("UPDATE collections SET code = ? WHERE id = ?", (code, row["id"]))
            row = db.execute(
                "SELECT id, name, parent_id, highest_number, code, color, attributes FROM collections WHERE id = ?",
                (collection_id,),
            ).fetchone()
            return {**dict(row), "attributes": json.loads(row["attributes"])}

    def delete_collection(self, collection_id):
        with self.write() as db:
            self.collection(db, collection_id)
            if db.execute("SELECT 1 FROM designs WHERE collection_id = ?", (collection_id,)).fetchone():
                raise CatalogError("Delete or keep this collection's designs first. Only an empty collection can be deleted.", 409)
            if db.execute("SELECT 1 FROM collections WHERE parent_id = ?", (collection_id,)).fetchone():
                raise CatalogError("Move or delete its sub-collections first. Only an empty collection can be deleted.", 409)
            db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))

    def add_listing(self, db, design, kind, listing_id):
        row = db.execute(
            "SELECT d.number, c.code FROM designs AS d JOIN collections AS c ON c.id = d.collection_id WHERE d.id = ?",
            (design,),
        ).fetchone()
        sku = self.free_sku(db, row["code"], row["number"], kind)
        db.execute("INSERT INTO listings (id, design_id, kind, sku) VALUES (?, ?, ?, ?)", (listing_id, design, kind, sku))
        self.log(db, design, listing_id, f"Created listing in {PROJECTS[kind]}")

    def import_model(self, stream, original, collection_id, kind, import_key, expected_number):
        original = basename(original)
        if Path(original).suffix.lower() != ".stl":
            raise CatalogError("Choose an STL file.")
        if kind not in (*PROJECTS, "both") or not re.fullmatch(r"[a-zA-Z0-9-]{16,80}", import_key):
            raise CatalogError("Choose Digital, Physical, or Both and start a new import.")
        with self.stage(stream) as (staged, size, sha):
            verify_stl(staged, size)
            signature = json.dumps([collection_id, kind, original, sha])
            with self.write() as db:
                existing = db.execute(
                    "SELECT entry_listing_id, import_signature FROM designs WHERE import_key = ?", (import_key,),
                ).fetchone()
                if existing:
                    if existing["import_signature"] != signature:
                        raise CatalogError("Start a new import to save different files or choices.", 409)
                    return existing["entry_listing_id"]
                return self.create_design(db, (staged, size, sha), original, collection_id, kind,
                                          import_key, signature, expected_number)

    def create_design(self, db, staged_file, original, collection_id, kind, import_key, signature,
                      expected_number=None):
        staged, size, sha = staged_file
        collection = self.item_collection(db, collection_id)
        number = collection["highest_number"] + 1
        if expected_number is not None and number != expected_number:
            raise CatalogError("The collection number changed. Review the updated filename and try again.", 409)
        name = f"{collection['name']} {number}"
        design_id, listing_id = new_id(), new_id()
        db.execute("UPDATE collections SET highest_number = ? WHERE id = ?", (number, collection_id))
        db.execute(
            """INSERT INTO designs
               (id, collection_id, number, name, model_id, import_key, import_signature, entry_listing_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (design_id, collection_id, number, name, "", import_key, signature, listing_id),
        )
        model_id = self.save_file(
            db, staged, size, sha, Path("projects") / "models" / f"{slug(name)}-{design_id}",
            safe_stem(name) + ".stl", original, design_id, None, "model",
        )
        db.execute("UPDATE designs SET model_id = ? WHERE id = ?", (model_id, design_id))
        self.add_listing(db, design_id, "physical" if kind == "both" else kind, listing_id)
        if kind == "both":
            self.add_listing(db, design_id, "digital", new_id())
        return listing_id

    def replace_model(self, listing_id, stream, original):
        """Swap in a new STL under the design's same name and path; the old file goes to the Trash."""
        original = basename(original)
        if Path(original).suffix.lower() != ".stl":
            raise CatalogError("Choose an STL file.")
        with self.stage(stream) as (staged, size, sha):
            verify_stl(staged, size)
            operation = self.staging / f"replace-{new_id()}"
            operation.mkdir()
            result = {"status": "unchanged"}
            try:
                with self.write() as db:
                    listing = self.listing(db, listing_id)
                    model = db.execute("SELECT * FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
                    if (model["size"], model["sha256"]) == (size, sha):
                        return result
                    canonical = self.path(model["storage_path"])
                    stamp = datetime.now().strftime("%Y-%m-%d %H-%M")
                    backup = operation / f"{canonical.stem} (replaced {stamp}){canonical.suffix}"
                    had_old = canonical.is_file()
                    if had_old:
                        os.link(canonical, backup)
                    draft = operation / "journal.tmp"
                    with draft.open("w") as record:
                        json.dump({"path": model["storage_path"], "backup": backup.name, "sha256": sha, "had_old": had_old}, record)
                        record.flush()
                        os.fsync(record.fileno())
                    os.replace(draft, operation / "journal.json")
                    db.execute(
                        """UPDATE files SET original_name = ?, size = ?, sha256 = ?, saved_at = CURRENT_TIMESTAMP
                           WHERE id = ?""", (original, size, sha, model["id"]),
                    )
                    self.log(db, listing["design_id"], None, f"Replaced the STL with {original}; the old file went to the Trash", model["id"])
                    incoming = operation / "incoming.stl"
                    os.link(staged, incoming)
                    os.replace(incoming, canonical)
                    result = {"status": "replaced"}
            finally:
                warning = self.finish_replace(operation)
            if warning:
                result["warning"] = warning
            return result

    def finish_replace(self, operation):
        """Complete or undo a replacement, judged by what the catalog committed. Safe to run again."""
        try:
            record = json.loads((operation / "journal.json").read_text())
            backup = operation / record["backup"]
        except (OSError, ValueError, KeyError, TypeError):
            # No complete journal means the swap never started: the catalog's file is untouched.
            shutil.rmtree(operation, ignore_errors=True)
            return None
        with self.read() as db:
            row = db.execute("SELECT sha256 FROM files WHERE storage_path = ?", (record["path"],)).fetchone()
        if not row or row["sha256"] != record["sha256"]:
            canonical = self.path(record["path"])
            if backup.exists():
                os.replace(backup, canonical)
            elif not record.get("had_old") and canonical.is_file() and fingerprint(canonical)[1] == record["sha256"]:
                canonical.unlink()
            shutil.rmtree(operation, ignore_errors=True)
            return None
        if backup.exists():
            try:
                (self.trash or move_to_trash)(backup)
            except (OSError, subprocess.SubprocessError):
                return (
                    "The new STL is saved. The old file could not go to the Trash yet; "
                    "the Library will try again the next time it starts."
                )
        shutil.rmtree(operation, ignore_errors=True)
        return None

    # Extra STL parts from a folder import (a disc, a riser…). They live in the model's folder under parts/,
    # so deleting or moving the design takes them along with the model.
    def import_part(self, listing_id, stream, original):
        original = basename(original)
        if Path(original).suffix.lower() != ".stl":
            raise CatalogError("Choose an STL file.")
        with self.stage(stream) as (staged, size, sha):
            verify_stl(staged, size)
            with self.write() as db:
                return self.save_part(db, (staged, size, sha), listing_id, original)

    def save_part(self, db, staged_file, listing_id, original):
        staged, size, sha = staged_file
        listing = self.listing(db, listing_id)
        for row in db.execute(
            "SELECT * FROM files WHERE design_id = ? AND role IN ('model', 'part') AND sha256 = ? AND size = ?",
            (listing["design_id"], sha, size),
        ).fetchall():
            path = self.path(row["storage_path"])
            if path.is_file() and fingerprint(path) == (size, sha):
                return {"status": "already present", "file": self.public_file(row)}
        model = db.execute("SELECT storage_path FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
        folder = Path(model["storage_path"]).parent / "parts"
        file_id = self.save_file(db, staged, size, sha, folder, safe_stem(Path(original).stem) + ".stl",
                                 original, listing["design_id"], None, "part")
        row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return {"status": "saved", "file": self.public_file(row)}

    # Making a part the main model swaps the two files: the part takes the model's name and path, the old
    # model becomes a part. The renames happen inside the write transaction after a journal in
    # staging/swap-<id>/ names them; finish_swap() keeps them if designs.model_id committed, else undoes them.
    def make_main(self, listing_id, file_id):
        # A replaced STL waiting for the Trash is judged by the hash at the model's path, so settle it first.
        for leftover in self.staging.glob("replace-*"):
            self.finish_replace(leftover)
        if any(self.staging.glob("replace-*")):
            raise CatalogError("An old STL is still waiting to go to the Trash. Restart the Library, then try again.", 409)
        operation = self.staging / f"swap-{new_id()}"
        operation.mkdir()
        try:
            with self.write() as db:
                listing = self.listing(db, listing_id)
                part = db.execute("SELECT * FROM files WHERE id = ? AND design_id = ? AND role = 'part'",
                                  (file_id, listing["design_id"])).fetchone()
                if not part:
                    raise CatalogError("Choose one of this design's other STL parts.", 404)
                model = db.execute("SELECT * FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
                for row in (model, part):
                    path = self.path(row["storage_path"])
                    if not path.is_file() or fingerprint(path) != (row["size"], row["sha256"]):
                        raise CatalogError(f"{path.name} is missing or changed on disk. Reveal it in Finder and check it.", 409)
                model_path = model["storage_path"]
                folder = Path(part["storage_path"]).parent
                stem = safe_stem(Path(model["original_name"]).stem)
                attempt = 1
                while True:
                    old_part = (folder / (stem if attempt == 1 else f"{stem}-{attempt}")).as_posix() + ".stl"
                    taken = db.execute("SELECT 1 FROM files WHERE storage_path = ? AND id <> ?", (old_part, part["id"])).fetchone()
                    if not taken and (old_part == part["storage_path"] or not self.path(old_part).exists()):
                        break
                    attempt += 1
                aside = (operation / "old-model.stl").relative_to(self.root).as_posix()
                db.execute("UPDATE files SET storage_path = ? WHERE id = ?", (f"swap:{model['id']}", model["id"]))
                db.execute("UPDATE files SET role = 'model', storage_path = ? WHERE id = ?", (model_path, part["id"]))
                db.execute("UPDATE files SET role = 'part', storage_path = ? WHERE id = ?", (old_part, model["id"]))
                db.execute("UPDATE designs SET model_id = ? WHERE id = ?", (part["id"], listing["design_id"]))
                self.log(db, listing["design_id"], None,
                         f"{part['original_name']} is now the main STL; {model['original_name']} moved to the other parts",
                         part["id"])
                renames = [[model_path, aside], [part["storage_path"], model_path], [aside, old_part]]
                draft = operation / "journal.tmp"
                with draft.open("w") as record:
                    json.dump({"design_id": listing["design_id"], "model_id": part["id"], "renames": renames}, record)
                    record.flush()
                    os.fsync(record.fileno())
                os.replace(draft, operation / "journal.json")
                for old, new in renames:
                    os.rename(self.path(old), self.path(new))
        finally:
            self.finish_swap(operation)
        return {"status": "swapped"}

    def finish_swap(self, operation):
        """Keep or undo a main-STL swap, judged by the design's committed model. Safe to run again."""
        try:
            record = json.loads((operation / "journal.json").read_text())
            design_id, model_id, renames = record["design_id"], record["model_id"], record["renames"]
        except (OSError, ValueError, KeyError, TypeError):
            shutil.rmtree(operation, ignore_errors=True)
            return
        with self.read() as db:
            row = db.execute("SELECT model_id FROM designs WHERE id = ?", (design_id,)).fetchone()
        if not row or row["model_id"] != model_id:
            for old, new in reversed(renames):
                source, destination = self.path(new), self.path(old)
                if source.exists() and not destination.exists():
                    os.rename(source, destination)
        shutil.rmtree(operation, ignore_errors=True)

    def save_info(self, listing_id, info):
        info = (info or "").replace("\r\n", "\n").strip()
        if len(info) > MAX_INFO:
            raise CatalogError("Keep the info under 100,000 characters.")
        with self.write() as db:
            listing = self.listing(db, listing_id)
            current = db.execute("SELECT info FROM designs WHERE id = ?", (listing["design_id"],)).fetchone()["info"]
            if current != info:
                db.execute("UPDATE designs SET info = ? WHERE id = ?", (info, listing["design_id"]))
                self.log(db, listing["design_id"], None, "Updated the info" if info else "Cleared the info")
        return {"info": info}

    @staticmethod
    def collection_attributes(db, collection_id):
        row = db.execute(
            """SELECT c.attributes, COALESCE(parent.attributes, '[]') AS inherited_attributes
               FROM collections AS c LEFT JOIN collections AS parent ON parent.id = c.parent_id WHERE c.id = ?""",
            (collection_id,),
        ).fetchone()
        return json.loads(row["inherited_attributes"]) + json.loads(row["attributes"])

    def listing_attribute(self, db, listing_id, attribute_id):
        listing = self.listing(db, listing_id)
        for attribute in self.collection_attributes(db, listing["collection_id"]):
            if attribute["id"] == attribute_id:
                return listing, attribute
        raise CatalogError("This attribute is no longer on the object's to-do list.", 404)

    def save_attribute_text(self, listing_id, attribute_id, value):
        value = value.replace("\r\n", "\n").strip()
        if len(value) > MAX_INFO:
            raise CatalogError("Keep the text to 100,000 characters or fewer.")
        with self.write() as db:
            listing, attribute = self.listing_attribute(db, listing_id, attribute_id)
            if attribute["type"] != "text":
                raise CatalogError("This attribute takes an attachment. Reopen its to-do and try again.")
            design_id = listing["design_id"]
            if value:
                change = db.execute(
                    """INSERT INTO attribute_values (design_id, attribute_id, type, value) VALUES (?, ?, 'text', ?)
                       ON CONFLICT (design_id, attribute_id, type) DO UPDATE SET value = excluded.value
                       WHERE attribute_values.value <> excluded.value""",
                    (design_id, attribute_id, value),
                )
            else:
                change = db.execute(
                    "DELETE FROM attribute_values WHERE design_id = ? AND attribute_id = ? AND type = 'text'",
                    (design_id, attribute_id),
                )
            if change.rowcount:
                self.log(db, design_id, None, f"{'Updated' if value else 'Cleared'} {attribute['name']}")

    def save_attribute_file(self, listing_id, attribute_id, stream, original):
        original = basename(original)
        with self.stage(stream) as (staged, size, sha):
            with self.write() as db:
                listing, attribute = self.listing_attribute(db, listing_id, attribute_id)
                kind = attribute["type"]
                if kind == "text":
                    raise CatalogError("This attribute takes text. Reopen its to-do and try again.")
                if kind == "image" and Path(original).suffix.lower() not in PHOTO_SUFFIXES:
                    raise CatalogError("Choose a supported image file.")
                design_id = listing["design_id"]
                current = db.execute(
                    """SELECT f.original_name, f.storage_path, f.size, f.sha256 FROM attribute_values AS v
                       JOIN files AS f ON f.id = v.file_id WHERE v.design_id = ? AND v.attribute_id = ? AND v.type = ?""",
                    (design_id, attribute_id, kind),
                ).fetchone()
                if current:
                    if current["original_name"] == original and current["size"] == size and current["sha256"] == sha:
                        path = self.path(current["storage_path"])
                        if path.is_file() and fingerprint(path) == (size, sha):
                            return
                    raise CatalogError("Remove the saved attachment before adding another.", 409)
                model = db.execute("SELECT storage_path FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
                folder = Path(model["storage_path"]).parent / "attributes" / attribute_id
                file_id = self.save_file(db, staged, size, sha, folder, safe_stem(original), original,
                                         design_id, None, "attribute")
                db.execute("INSERT INTO attribute_values (design_id, attribute_id, type, file_id) VALUES (?, ?, ?, ?)",
                           (design_id, attribute_id, kind, file_id))

    # Deleting. Rows go in one transaction; the files are first moved aside into staging/remove-<id>/ and
    # reach the Trash only after the commit. finish_removal() decides by whether the deleted row still
    # exists: it does -> the change rolled back, so the files go back; it doesn't -> they go to the Trash.
    REMOVABLE = {"files", "listings", "designs"}

    def remove(self, table, record_id, change):
        operation = self.staging / f"remove-{new_id()}"
        operation.mkdir()
        try:
            with self.write() as db:
                targets = change(db)
                moves = []
                for index, relative in enumerate(targets):
                    source = self.path(relative)
                    if source.exists():
                        moves.append([relative, f"{index}/{source.name}"])
                draft = operation / "journal.tmp"
                with draft.open("w") as record:
                    json.dump({"table": table, "id": record_id, "moves": moves}, record)
                    record.flush()
                    os.fsync(record.fileno())
                os.replace(draft, operation / "journal.json")
                for relative, moved in moves:
                    (operation / moved).parent.mkdir()
                    os.rename(self.path(relative), operation / moved)
        finally:
            warning = self.finish_removal(operation)
        return {"deleted": True, **({"warning": warning} if warning else {})}

    def finish_removal(self, operation):
        """Complete or undo a delete, judged by what the catalog committed. Safe to run again."""
        try:
            record = json.loads((operation / "journal.json").read_text())
            table, record_id, moves = record["table"], record["id"], record["moves"]
            if table not in self.REMOVABLE:
                raise ValueError(table)
        except (OSError, ValueError, KeyError, TypeError):
            shutil.rmtree(operation, ignore_errors=True)
            return None
        with self.read() as db:
            kept = db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (record_id,)).fetchone()
        if kept:
            for relative, moved in moves:
                if (operation / moved).exists():
                    destination = self.path(relative)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.rename(operation / moved, destination)
            shutil.rmtree(operation, ignore_errors=True)
            return None
        failed = False
        for _, moved in moves:
            if (operation / moved).exists():
                try:
                    (self.trash or move_to_trash)(operation / moved)
                except (OSError, subprocess.SubprocessError):
                    failed = True
        if failed:
            return "Deleted from the Library. Some files could not go to the Trash yet; the Library will try again the next time it starts."
        shutil.rmtree(operation, ignore_errors=True)
        return None

    def listing_folder(self, listing):
        return (Path("projects") / slug(PROJECTS[listing["kind"]]) / f"{slug(listing['name'])}-{listing['id']}").as_posix()

    def delete_photo(self, file_id):
        def change(db):
            row = db.execute("SELECT * FROM files WHERE id = ? AND role IN ('part', 'raw', 'ready', 'attribute')", (file_id,)).fetchone()
            if not row:
                raise CatalogError("This file is no longer in the Library.", 404)
            listing_id = None
            if row["listing_id"]:
                listing = self.listing(db, row["listing_id"])
                listing_id = listing["id"]
                if listing["cover_id"] == file_id:
                    db.execute("UPDATE listings SET cover_id = NULL WHERE id = ?", (listing_id,))
            db.execute("UPDATE activity SET file_id = NULL WHERE file_id = ?", (file_id,))
            db.execute("DELETE FROM files WHERE id = ?", (file_id,))
            self.log(db, row["design_id"], listing_id, f"Deleted {Path(row['storage_path']).name}; it went to the Trash")
            return [row["storage_path"]]
        return self.remove("files", file_id, change)

    def delete_listing(self, listing_id):
        """Delete one version (physical or digital). The design and its STL stay with the other version."""
        def change(db):
            listing = self.listing(db, listing_id)
            other = db.execute(
                "SELECT id FROM listings WHERE design_id = ? AND id <> ?", (listing["design_id"], listing_id),
            ).fetchone()
            if not other:
                raise CatalogError("This is the design's only listing. Delete the whole design instead.", 409)
            photos = [row["storage_path"] for row in db.execute(
                "SELECT storage_path FROM files WHERE listing_id = ?", (listing_id,),
            )]
            folder = self.listing_folder(listing)
            db.execute("UPDATE listings SET cover_id = NULL WHERE id = ?", (listing_id,))
            db.execute("UPDATE designs SET entry_listing_id = ? WHERE id = ? AND entry_listing_id = ?",
                       (other["id"], listing["design_id"], listing_id))
            db.execute("DELETE FROM activity WHERE listing_id = ?", (listing_id,))
            db.execute("UPDATE activity SET file_id = NULL WHERE file_id IN (SELECT id FROM files WHERE listing_id = ?)", (listing_id,))
            for table in ("variants", "site_updates", "files"):
                db.execute(f"DELETE FROM {table} WHERE listing_id = ?", (listing_id,))
            db.execute("DELETE FROM listings WHERE id = ?", (listing_id,))
            self.log(db, listing["design_id"], None,
                     f"Deleted the {listing['kind']} listing; its photos went to the Trash")
            return [folder, *[path for path in photos if not path.startswith(folder + "/")]]
        return self.remove("listings", listing_id, change)

    def delete_design(self, listing_id):
        """Delete the STL, both listings and all photos. The design's number is never given out again."""
        with self.read() as db:
            design_id = self.listing(db, listing_id)["design_id"]

        def change(db):
            listings = db.execute(
                """SELECT l.*, d.name FROM listings AS l JOIN designs AS d ON d.id = l.design_id
                   WHERE l.design_id = ?""", (design_id,),
            ).fetchall()
            if not listings:
                raise CatalogError("This design is no longer in the Library.", 404)
            files = [row["storage_path"] for row in db.execute(
                "SELECT storage_path FROM files WHERE design_id = ?", (design_id,),
            )]
            model = db.execute(
                "SELECT f.storage_path FROM designs AS d JOIN files AS f ON f.id = d.model_id WHERE d.id = ?", (design_id,),
            ).fetchone()
            folders = [self.listing_folder(listing) for listing in listings]
            model_folder = Path(model["storage_path"]).parent
            if model_folder.name.endswith(design_id):
                folders.append(model_folder.as_posix())
            db.execute("UPDATE listings SET cover_id = NULL WHERE design_id = ?", (design_id,))
            db.execute("DELETE FROM activity WHERE design_id = ?", (design_id,))
            for table in ("variants", "site_updates"):
                db.execute(f"DELETE FROM {table} WHERE listing_id IN (SELECT id FROM listings WHERE design_id = ?)", (design_id,))
            db.execute("DELETE FROM files WHERE design_id = ?", (design_id,))
            db.execute("DELETE FROM listings WHERE design_id = ?", (design_id,))
            db.execute("DELETE FROM designs WHERE id = ?", (design_id,))
            return [*folders, *[path for path in files if not any(path.startswith(folder + "/") for folder in folders)]]
        return self.remove("designs", design_id, change)

    # Moving a design to another collection. It takes the target's next number, so its name, STL filename,
    # folders and SKUs change; the old SKU stays in the aliases so orders that quote it are still found.
    # Rows change in one transaction; the folder renames happen inside it after a journal in
    # staging/move-<id>/ names them. finish_move() decides by the design's committed collection and number
    # (a number is never reused): they match the journal -> done; otherwise the renames are undone.
    def move_design(self, listing_id, collection_id):
        # A replaced STL still waiting for the Trash is tracked by its path, so settle it before the path changes.
        for leftover in self.staging.glob("replace-*"):
            self.finish_replace(leftover)
        if any(self.staging.glob("replace-*")):
            raise CatalogError("An old STL is still waiting to go to the Trash. Restart the Library, then move the design.", 409)
        operation = self.staging / f"move-{new_id()}"
        operation.mkdir()
        try:
            with self.write() as db:
                listing = self.listing(db, listing_id)
                design_id, old_name = listing["design_id"], listing["name"]
                if listing["collection_id"] == collection_id:
                    raise CatalogError(f"{old_name} is already in {listing['collection']}. Choose another collection.")
                target = self.item_collection(db, collection_id)
                number = target["highest_number"] + 1
                name = f"{target['name']} {number}"
                db.execute("UPDATE collections SET highest_number = ? WHERE id = ?", (number, collection_id))
                db.execute("UPDATE designs SET collection_id = ?, number = ?, name = ? WHERE id = ?",
                           (collection_id, number, name, design_id))

                renames = []

                def rename_folder(old, new):
                    """Point every file under `old` at `new`; the folder itself moves only if it exists."""
                    prefix = old + "/"
                    for row in db.execute("SELECT id, storage_path FROM files WHERE substr(storage_path, 1, ?) = ?",
                                          (len(prefix), prefix)).fetchall():
                        db.execute("UPDATE files SET storage_path = ? WHERE id = ?",
                                   (new + row["storage_path"][len(old):], row["id"]))
                    if self.path(old).exists():
                        renames.append([old, new])

                model = db.execute("SELECT * FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
                model_path = Path(model["storage_path"])
                model_folder = model_path.parent.as_posix()
                new_model_folder = (model_path.parent.parent / f"{slug(name)}-{design_id}").as_posix()
                stl_name = safe_stem(name) + model_path.suffix
                if model_path.name != stl_name:
                    db.execute("UPDATE files SET storage_path = ? WHERE id = ?",
                               ((model_path.parent / stl_name).as_posix(), model["id"]))
                    if self.path(model_path).exists():
                        renames.append([model_path.as_posix(), (model_path.parent / stl_name).as_posix()])
                if model_folder != new_model_folder and model_path.parent.name.endswith(design_id):
                    rename_folder(model_folder, new_model_folder)

                changes = []
                for row in db.execute("SELECT * FROM listings WHERE design_id = ? ORDER BY kind DESC", (design_id,)).fetchall():
                    old_folder = self.listing_folder({"kind": row["kind"], "name": old_name, "id": row["id"]})
                    new_folder = self.listing_folder({"kind": row["kind"], "name": name, "id": row["id"]})
                    if old_folder != new_folder:
                        rename_folder(old_folder, new_folder)
                    db.execute("UPDATE listings SET sku = '' WHERE id = ?", (row["id"],))
                    sku = self.free_sku(db, target["code"], number, row["kind"])
                    aliases = row["aliases"]
                    if row["sku"]:
                        kept = [part.strip() for part in re.split(r"[,\n]", aliases) if part.strip()]
                        if folded(row["sku"]) not in map(folded, kept):
                            aliases = ", ".join([*kept, row["sku"]])[:1000]
                    db.execute("UPDATE listings SET sku = ?, aliases = ? WHERE id = ?", (sku, aliases, row["id"]))
                    changes.append({"id": row["id"], "kind": row["kind"], "old_sku": row["sku"], "sku": sku,
                                    "etsy_url": row["etsy_url"], "site_url": row["site_url"]})
                    self.log(db, design_id, row["id"],
                             f"Moved from {listing['collection']} to {target['name']}: {old_name} is now {name}, "
                             f"SKU {row['sku'] or 'none'} is now {sku}")

                draft = operation / "journal.tmp"
                with draft.open("w") as record:
                    json.dump({"design_id": design_id, "collection_id": collection_id, "number": number,
                               "renames": renames}, record)
                    record.flush()
                    os.fsync(record.fileno())
                os.replace(draft, operation / "journal.json")
                for old, new in renames:
                    if self.path(new).exists():
                        raise CatalogError(f"Something is already saved at {new}. Move or remove it, then try again.", 409)
                    os.rename(self.path(old), self.path(new))
        finally:
            self.finish_move(operation)
        return {"name": name, "old_name": old_name, "collection": target["name"], "listings": changes}

    def finish_move(self, operation):
        """Complete or undo a move, judged by the design's committed name. Safe to run again."""
        try:
            record = json.loads((operation / "journal.json").read_text())
            design_id, renames = record["design_id"], record["renames"]
            moved_to = (record["collection_id"], record["number"])
        except (OSError, ValueError, KeyError, TypeError):
            shutil.rmtree(operation, ignore_errors=True)
            return
        with self.read() as db:
            row = db.execute("SELECT collection_id, number FROM designs WHERE id = ?", (design_id,)).fetchone()
        if not row or (row["collection_id"], row["number"]) != moved_to:
            for old, new in reversed(renames):
                source, destination = self.path(new), self.path(old)
                if source.exists() and not destination.exists():
                    os.rename(source, destination)
        shutil.rmtree(operation, ignore_errors=True)

    def listing(self, db, listing_id):
        row = db.execute(
            """SELECT l.*, d.name, d.number, d.collection_id, d.model_id, d.info, c.name AS collection
               FROM listings AS l JOIN designs AS d ON d.id = l.design_id
               JOIN collections AS c ON c.id = d.collection_id WHERE l.id = ?""", (listing_id,),
        ).fetchone()
        if not row:
            raise CatalogError("This listing could not be found.", 404)
        return row

    @staticmethod
    def public_file(row):
        item = dict(row)
        item["name"] = Path(item["storage_path"]).name
        return item

    def get_file(self, file_id):
        with self.read() as db:
            row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        if not row:
            raise CatalogError("This file is absent from the catalog.", 404)
        path = self.path(row["storage_path"])
        if not path.is_file():
            raise CatalogError("This library copy is missing from disk.", 404)
        return row, path

    def get_listing(self, listing_id):
        with self.read() as db:
            row = self.listing(db, listing_id)
            result = dict(row)
            result["model"] = self.public_file(db.execute("SELECT * FROM files WHERE id = ?", (row["model_id"],)).fetchone())
            other = db.execute(
                "SELECT id, kind, sku, etsy_url FROM listings WHERE design_id = ? AND id <> ?", (row["design_id"], listing_id),
            ).fetchone()
            result["counterpart"] = dict(other) if other else None
            result["photos"] = [
                self.public_file(photo) for photo in db.execute(
                    "SELECT * FROM files WHERE listing_id = ? ORDER BY rowid", (listing_id,),
                )
            ]
            result["parts"] = [
                self.public_file(part) for part in db.execute(
                    "SELECT * FROM files WHERE design_id = ? AND role = 'part' ORDER BY original_name, rowid", (row["design_id"],),
                )
            ]
            result["variants"] = self.variants(db, listing_id)
            result["tasks"] = self.tasks(db, row)
            result["activity"] = [dict(event) for event in db.execute(
                """SELECT message, happened_at FROM activity WHERE design_id = ?
                   AND (listing_id IS NULL OR listing_id = ?) ORDER BY id DESC LIMIT 100""",
                (row["design_id"], listing_id),
            )]
            return result

    @staticmethod
    def variants(db, listing_id):
        return [dict(row) for row in db.execute(
            "SELECT id, name, price_cents, stock FROM variants WHERE listing_id = ? ORDER BY position", (listing_id,),
        )]

    def tasks(self, db, listing):
        """To-dos are worked out from the listing, so saving what resolves one closes it."""
        current = self.site_snapshot(db, listing)
        shown, pending = self.site_state(db, listing["id"])
        site = {
            "id": "site", "title": "Add to site" if shown is None else "Update site",
            "done": current == shown, "prompt": "site", "pending": None,
        }
        if pending and not site["done"]:
            site["pending"] = {"id": pending["id"], "created_at": pending["created_at"],
                               "current": json.loads(pending["snapshot"]) == current}
        # Done once the listing has finished photos to show; a digital listing may use the physical one's.
        photos = {"id": "photos", "title": "Add photos", "done": bool(current["photos"]), "prompt": None}
        return [
            photos,
            {"id": "etsy", "title": "Create Etsy listing", "done": bool(listing["etsy_url"]), "prompt": "etsy"},
            site,
            *self.attribute_tasks(db, listing),
        ]

    def attribute_tasks(self, db, listing):
        attributes = self.collection_attributes(db, listing["collection_id"])
        if not attributes:
            return []
        values = {(row["attribute_id"], row["type"]): row for row in db.execute(
            """SELECT v.attribute_id, v.type, v.value, v.file_id, f.original_name FROM attribute_values AS v
               LEFT JOIN files AS f ON f.id = v.file_id WHERE v.design_id = ?""",
            (listing["design_id"],),
        )}
        tasks = []
        for attribute in attributes:
            value = values.get((attribute["id"], attribute["type"]))
            tasks.append({
                "id": "attribute-" + attribute["id"], "title": attribute["name"], "done": value is not None,
                "attribute": {
                    "id": attribute["id"], "type": attribute["type"],
                    "value": value["value"] if value else None,
                    "file": {"id": value["file_id"], "name": value["original_name"]} if value and value["file_id"] else None,
                },
            })
        return tasks

    def site_snapshot(self, db, listing):
        """What the shop website should show for this listing. Aliases and the STL stay private."""
        photos = db.execute(
            "SELECT id, sha256, storage_path FROM files WHERE listing_id = ? AND role = 'ready' ORDER BY rowid",
            (listing["id"],),
        ).fetchall()
        photos = sorted(photos, key=lambda row: row["id"] != listing["cover_id"])
        if not photos and listing["kind"] == "digital":
            # Like the Etsy prompt: a digital download is shown with photos of the printed piece.
            photos = db.execute(
                "SELECT f.id, f.sha256, f.storage_path FROM files AS f JOIN listings AS l ON l.id = f.listing_id "
                "WHERE l.design_id = ? AND l.kind = 'physical' AND f.role = 'ready' "
                "ORDER BY f.id = l.cover_id DESC, f.rowid", (listing["design_id"],),
            ).fetchall()
        return {
            "kind": listing["kind"],
            "title": listing["title"] or listing["name"],
            "sku": listing["sku"],
            "price_cents": listing["price_cents"],
            "stock": listing["stock"],
            "options": [[row["name"], row["price_cents"], row["stock"]] for row in self.variants(db, listing["id"])],
            "etsy_url": listing["etsy_url"],
            "site_url": listing["site_url"],
            "photos": [{"id": row["id"], "sha256": row["sha256"], "path": row["storage_path"]} for row in photos],
        }

    @staticmethod
    def site_state(db, listing_id):
        """(snapshot the site shows, newest prompt waiting for confirmation after it)."""
        confirmed = db.execute(
            "SELECT rowid, snapshot FROM site_updates WHERE listing_id = ? AND confirmed_at IS NOT NULL "
            "ORDER BY rowid DESC LIMIT 1", (listing_id,),
        ).fetchone()
        pending = db.execute(
            "SELECT id, snapshot, created_at FROM site_updates WHERE listing_id = ? AND confirmed_at IS NULL "
            "AND rowid > ? ORDER BY rowid DESC LIMIT 1", (listing_id, confirmed["rowid"] if confirmed else 0),
        ).fetchone()
        return (json.loads(confirmed["snapshot"]) if confirmed else None), pending

    def site_changes(self, old, new):
        """Short lines for the owner and fuller lines for the prompt, one pair per change."""
        changes = []

        def change(summary, *details):
            changes.append((summary, list(details) or [summary]))

        def shown(value, empty="not set"):
            return value if value not in (None, "") else empty

        if old["title"] != new["title"]:
            change(f"Title: “{old['title']}” → “{new['title']}”")
        if old["sku"] != new["sku"]:
            change(f"SKU: {shown(old['sku'])} → {shown(new['sku'])}")
        if old["price_cents"] != new["price_cents"]:
            change(f"Price: {shown(money(old['price_cents']))} → {shown(money(new['price_cents']))}")
        if old["stock"] != new["stock"]:
            change(f"Quantity: {shown(old['stock'])} → {shown(new['stock'])}")
        if old["options"] != new["options"]:
            if new["options"]:
                change("Options changed", "Options changed. Show exactly these, in this order:",
                       *[f"  - {self.option_line(option)}" for option in new["options"]])
            else:
                change("Options removed", "Remove all options; the item is sold without them now.")
        if old["etsy_url"] != new["etsy_url"]:
            change("Etsy link changed" if new["etsy_url"] else "Etsy link removed",
                   f"Etsy link (the page's buy button): {shown(old['etsy_url'])} → {shown(new['etsy_url'], 'none')}")
        if old["site_url"] != new["site_url"]:
            change(f"Site page link: {shown(old['site_url'])} → {shown(new['site_url'])}")
        before = {photo["sha256"]: photo for photo in old["photos"]}
        after = {photo["sha256"]: photo for photo in new["photos"]}
        added = [photo for key, photo in after.items() if key not in before]
        removed = [photo for key, photo in before.items() if key not in after]
        if added:
            change(f"{len(added)} new photo{'s' * (len(added) > 1)}", "Add these photos:",
                   *[f"  - {self.path(photo['path'])}" for photo in added])
        if removed:
            change(f"{len(removed)} photo{'s' * (len(removed) > 1)} removed", "Remove these photos from the page:",
                   *[f"  - {Path(photo['path']).name}" for photo in removed])
        first_old = old["photos"][0]["sha256"] if old["photos"] else None
        first_new = new["photos"][0]["sha256"] if new["photos"] else None
        if first_new and first_new != first_old:
            change("New main photo", f"Main photo is now: {self.path(new['photos'][0]['path'])}")
        return changes

    @staticmethod
    def option_line(option):
        name, price, stock = option
        details = [money(price) or "base price"]
        if stock is not None:
            details.append(f"quantity {stock}")
        return f"{name}: " + ", ".join(details)

    def site_prompt(self, listing_id, site_dir=None, build=None):
        """Make (or reuse) a pending site update and its prompt. The site's state moves only on confirm."""
        with self.write() as db:
            listing = self.listing(db, listing_id)
            current = self.site_snapshot(db, listing)
            shown, pending = self.site_state(db, listing_id)
            # The exporter reads the same database in WAL mode while this transaction excludes listing edits.
            generated = build() if build else None
            if current == shown:
                return generated if generated is not None else {"status": "up to date"}
            if pending and json.loads(pending["snapshot"]) == current:
                update_id = pending["id"]
            else:
                update_id = new_id()
                db.execute(
                    "INSERT INTO site_updates (id, listing_id, snapshot) VALUES (?, ?, ?)",
                    (update_id, listing_id, json.dumps(current, sort_keys=True)),
                )
                self.log(db, listing["design_id"], listing_id, "Made a site update prompt")
        if generated is not None:
            return {**generated, "update_id": update_id}
        site_dir = site_dir or os.environ.get("PROPAGENZA_SITE_DIR", "").strip()
        where = f"the local copy of our shop website at {site_dir}" if site_dir else "the local copy of our shop website"
        title = current["title"]
        lines = []
        if shown is None:
            changes = [("Not on the site yet", [])]
            lines += [
                f"Add “{title}” to our shop website.",
                f"Work in {where}. Check the page locally. Do not push or deploy; I will review it first.",
                "",
                "Type: " + ("Digital download (STL file)." if current["kind"] == "digital" else "Physical product, printed and shipped."),
                "Price: " + (f"{money(current['price_cents'])} USD" if current["price_cents"] is not None else "not set. Leave the price out and tell me."),
            ]
            if current["stock"] is not None:
                lines.append(f"Quantity: {current['stock']}")
            if current["sku"]:
                lines.append(f"SKU: {current['sku']}")
            if current["options"]:
                lines.append("Options:")
                lines += [f"  - {self.option_line(option)}" for option in current["options"]]
            lines.append(
                f"Buy button: link to the Etsy listing {current['etsy_url']}" if current["etsy_url"] else
                "Buy button: there is no Etsy listing yet. Leave the button out and tell me."
            )
            lines.append(
                f"Its page may already exist at {current['site_url']}. If it does, make that page match everything here."
                if current["site_url"] else
                "Make a new product page and tell me its address so I can save it in the Library."
            )
            if current["photos"]:
                lines.append("Photos, in order (the first is the main photo):")
                lines += [f"  {number}. {self.path(photo['path'])}" for number, photo in enumerate(current["photos"], 1)]
            else:
                lines.append("There are no finished photos yet. Stop and tell me before you publish a page without photos.")
        else:
            changes = self.site_changes(shown, current)
            page = current["site_url"] or shown["site_url"]
            lines += [
                f"Update “{title}” on our shop website.",
                f"Work in {where}. Check the page locally. Do not push or deploy; I will review it first.",
                f"Its page: {page}" if page else f"Find its product page (last published as “{shown['title']}”).",
                "",
                "Only these things changed since the last update. Leave everything else as it is:",
            ]
            for _, details in changes:
                lines += [details[0] if details[0].startswith("  ") else f"- {details[0]}", *details[1:]]
        lines += [
            "",
            "When you are done, list what you changed so I can mark this site update as done in the Propagenza Library.",
        ]
        return {"update_id": update_id, "text": "\n".join(lines), "changes": [summary for summary, _ in changes]}

    def confirm_site_update(self, update_id):
        """The owner checked the site: this prompt's snapshot is what the site shows now."""
        with self.write() as db:
            row = db.execute("SELECT rowid, * FROM site_updates WHERE id = ?", (update_id,)).fetchone()
            if not row:
                raise CatalogError("This site update could not be found. Make a new prompt.", 404)
            if row["confirmed_at"] is None:
                if db.execute(
                    "SELECT 1 FROM site_updates WHERE listing_id = ? AND confirmed_at IS NOT NULL AND rowid > ?",
                    (row["listing_id"], row["rowid"]),
                ).fetchone():
                    raise CatalogError("A newer site update is already marked done. Make a new prompt.", 409)
                db.execute("UPDATE site_updates SET confirmed_at = CURRENT_TIMESTAMP WHERE id = ?", (update_id,))
                db.execute(
                    "DELETE FROM site_updates WHERE listing_id = ? AND confirmed_at IS NULL AND rowid < ?",
                    (row["listing_id"], row["rowid"]),
                )
                listing = self.listing(db, row["listing_id"])
                self.log(db, listing["design_id"], listing["id"], "Marked the site update as done")
            listing = self.listing(db, row["listing_id"])
            current = self.site_snapshot(db, listing)
        return {"confirmed": True, "up_to_date": current == json.loads(row["snapshot"])}

    def save_sales(self, listing_id, price, stock, etsy_url, site_url, variants):
        price_cents, stock = parse_price(price), parse_stock(stock)
        etsy_url = parse_url(etsy_url, "Etsy listing link", ("etsy.com", "etsy.me"))
        site_url = parse_url(site_url, "site page link")
        if len(variants) > MAX_VARIANTS:
            raise CatalogError(f"Use up to {MAX_VARIANTS} options.")
        options, seen = [], set()
        for index, variant in enumerate(variants, 1):
            name = " ".join(str(variant.get("name") or "").split())
            if not name or len(name) > 100:
                raise CatalogError(f"Name option {index} (up to 100 characters), or remove it.")
            if folded(name) in seen:
                raise CatalogError(f"Give each option a different name. “{name}” is listed twice.")
            seen.add(folded(name))
            options.append((
                name, parse_price(variant.get("price"), f"price for {name}"),
                parse_stock(variant.get("stock"), f"stock for {name}"),
            ))
        with self.write() as db:
            listing = self.listing(db, listing_id)
            design = listing["design_id"]
            if price_cents != listing["price_cents"]:
                self.log(db, design, listing_id,
                         f"Set price to {money(price_cents)}" if price_cents is not None else "Cleared the price")
            if stock != listing["stock"]:
                self.log(db, design, listing_id, f"Set stock to {stock}" if stock is not None else "Cleared the stock")
            for field, value, label in (("etsy_url", etsy_url, "Etsy link"), ("site_url", site_url, "site page link")):
                if value != listing[field]:
                    self.log(db, design, listing_id, ("Saved the " if value else "Removed the ") + label)
            title = listing["title"]
            if etsy_url != listing["etsy_url"]:
                title = title_from_etsy(etsy_url)
                if title != listing["title"]:
                    self.log(db, design, listing_id, f"Title from the Etsy link: {title}" if title else "Cleared the title")
            current = [(row["name"], row["price_cents"], row["stock"]) for row in self.variants(db, listing_id)]
            if current != options:
                db.execute("DELETE FROM variants WHERE listing_id = ?", (listing_id,))
                db.executemany(
                    "INSERT INTO variants (id, listing_id, position, name, price_cents, stock) VALUES (?, ?, ?, ?, ?, ?)",
                    [(new_id(), listing_id, position, *option) for position, option in enumerate(options, 1)],
                )
                self.log(db, design, listing_id, f"Updated options ({len(options)})" if options else "Removed all options")
            db.execute(
                "UPDATE listings SET price_cents = ?, stock = ?, etsy_url = ?, site_url = ?, title = ? WHERE id = ?",
                (price_cents, stock, etsy_url, site_url, title, listing_id),
            )

    def etsy_prompt(self, listing_id):
        """Ready-to-copy instructions for Codex. Generating it changes nothing; saving the Etsy link closes the task."""
        with self.read() as db:
            listing = self.listing(db, listing_id)
            model = db.execute("SELECT storage_path FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
            ready = db.execute(
                "SELECT id, storage_path FROM files WHERE listing_id = ? AND role = 'ready' ORDER BY rowid",
                (listing_id,),
            ).fetchall()
            example = db.execute(
                "SELECT f.storage_path FROM files AS f JOIN listings AS l ON l.id = f.listing_id "
                "WHERE l.design_id = ? AND l.kind = 'physical' AND l.id <> ? AND f.role = 'ready' "
                "ORDER BY f.id = l.cover_id DESC, f.rowid",
                (listing["design_id"], listing_id),
            ).fetchall()
            options = self.variants(db, listing_id)
            parts = db.execute(
                "SELECT storage_path FROM files WHERE design_id = ? AND role = 'part' ORDER BY original_name, rowid",
                (listing["design_id"],),
            ).fetchall()
        ready = sorted(ready, key=lambda row: row["id"] != listing["cover_id"])
        title = listing["title"] or listing["name"]
        digital = listing["kind"] == "digital"

        def absolute(row):
            return str(self.path(row["storage_path"]))

        price = listing["price_cents"]
        lines = [
            f"Use the {ETSY_PROMPT_SKILL} skill (~/.codex/skills/{ETSY_PROMPT_SKILL}) "
            f"to prepare a draft Etsy listing for “{title}”.",
            "",
            f"Item: {title}" + (f" (Library name: {listing['name']})" if title != listing["name"] else ""),
            "Type: " + (
                "Digital download (instant download of the STL)." if digital else
                "Physical product, printed and shipped to the buyer. Skip the buyer ZIP and instant-download steps."
            ),
            "Price: " + (f"{money(price)} USD" if price is not None else "not set yet. Suggest one and mark it provisional."),
        ]
        if listing["stock"] is not None:
            lines.append(f"Quantity: {listing['stock']}")
        if listing["sku"]:
            lines.append(f"SKU: {listing['sku']}")
        if options:
            lines.append("Options (one Etsy variation, each with its own price and quantity):")
            for option in options:
                details = [money(option["price_cents"]) or "base price"]
                if option["stock"] is not None:
                    details.append(f"quantity {option['stock']}")
                lines.append(f"- {option['name']}: " + ", ".join(details))
        if listing["site_url"]:
            lines.append(f"Our site page for this item: {listing['site_url']}")
        lines += [
            "",
            "Files (use these exact paths; build the skill's pack from them if it needs one):",
            f"- STL: {absolute(model)}" + (
                " (make the buyer ZIP from this file" + (" and the other parts below)" if parts else ")") if digital else ""),
        ]
        if parts:
            lines.append("- Other STL parts of this design:")
            lines += [f"  - {absolute(row)}" for row in parts]
        if ready:
            lines.append("- Finished photos, in upload order (the first is the cover):")
            lines += [f"  {number}. {absolute(row)}" for number, row in enumerate(ready, 1)]
        if digital and example:
            lines.append("- Photos of a finished print (from the physical listing):")
            lines += [f"  - {absolute(row)}" for row in example]
        if not ready and not (digital and example):
            lines.append("- There are no finished photos in the Library yet. Stop and tell me before you upload anything.")
        lines += [
            "",
            "Upload everything and save the listing as a draft. Do not publish it.",
            "When the draft is saved, return the Etsy listing link so I can save it on this item in the Propagenza Library.",
        ]
        return {"text": "\n".join(lines)}

    def counterpart(self, listing_id):
        with self.write() as db:
            listing = self.listing(db, listing_id)
            kind = "digital" if listing["kind"] == "physical" else "physical"
            other = db.execute(
                "SELECT id FROM listings WHERE design_id = ? AND kind = ?",
                (listing["design_id"], kind),
            ).fetchone()
            if other:
                return other["id"]
            other_id = new_id()
            self.add_listing(db, listing["design_id"], kind, other_id)
            return other_id

    def save_aliases(self, listing_id, aliases):
        self.save_identity(listing_id, aliases)

    def save_identity(self, listing_id, aliases, sku=None):
        """Aliases and the SKU are hand-edited; the title comes from the Etsy link.
        The SKU starts generated; a new one replaces it and the old SKU joins the aliases so search still finds it.
        sku=None leaves the SKU as it is."""
        aliases = aliases.strip()
        if len(aliases) > 1000:
            raise CatalogError("Use up to 1,000 characters for aliases.")
        if sku is not None:
            sku = sku.strip()
            if not sku:
                raise CatalogError("Type a SKU, for example MOD-001-P.")
            if len(sku) > 32:
                raise CatalogError("Use up to 32 characters for the SKU (Etsy's limit).")
            if re.search(r"[\s,]", sku):
                raise CatalogError("Use a SKU without spaces or commas, for example MOD-001-P.")
        with self.write() as db:
            listing = self.listing(db, listing_id)
            if sku is not None and sku != listing["sku"]:
                for row in db.execute("SELECT sku FROM listings WHERE id <> ? AND sku <> ''", (listing_id,)):
                    if folded(row["sku"]) == folded(sku):
                        raise CatalogError(f"SKU {row['sku']} is already used by another listing. Choose a different one.", 409)
                if listing["sku"]:
                    kept = [part.strip() for part in re.split(r"[,\n]", aliases) if part.strip()]
                    if folded(listing["sku"]) not in map(folded, kept):
                        aliases = ", ".join([*kept, listing["sku"]])[:1000]
                db.execute("UPDATE listings SET sku = ? WHERE id = ?", (sku, listing_id))
                self.log(db, listing["design_id"], listing_id, f"SKU {listing['sku'] or 'none'} is now {sku}")
            if aliases != listing["aliases"]:
                self.log(db, listing["design_id"], listing_id, "Updated aliases")
                db.execute("UPDATE listings SET aliases = ? WHERE id = ?", (aliases, listing_id))

    def set_cover(self, listing_id, file_id):
        with self.write() as db:
            listing = self.listing(db, listing_id)
            if listing["kind"] != "physical":
                raise CatalogError("The digital preview follows the STL.")
            if file_id is not None and not db.execute(
                "SELECT 1 FROM files WHERE id = ? AND listing_id = ? AND role = 'ready'", (file_id, listing_id),
            ).fetchone():
                raise CatalogError("Choose one of this listing's finished photos.")
            if listing["cover_id"] != file_id:
                db.execute("UPDATE listings SET cover_id = ? WHERE id = ?", (file_id, listing_id))
                self.log(db, listing["design_id"], listing_id, "Selected cover" if file_id else "Removed cover", file_id)

    def import_photo(self, listing_id, role, stream, original, proposed):
        original = basename(original)
        suffix = Path(original).suffix.lower()
        if role not in ("raw", "ready") or suffix not in PHOTO_SUFFIXES:
            raise CatalogError("Choose a supported photo file.")
        if proposed and Path(proposed).suffix.casefold() != suffix:
            raise CatalogError(f"Keep the original {suffix} extension.")
        with self.stage(stream) as (staged, size, sha):
            with self.write() as db:
                return self.save_photo(db, (staged, size, sha), listing_id, role, original, proposed)

    def save_photo(self, db, staged_file, listing_id, role, original, proposed):
        staged, size, sha = staged_file
        suffix = Path(original).suffix.lower()
        listing = self.listing(db, listing_id)
        if role == "raw" and listing["kind"] != "physical":
            raise CatalogError("Raw photos belong to the physical listing. Add finished photos here instead.")
        matches = db.execute(
            """SELECT f.*, l.title, l.kind, d.name AS design_name FROM files AS f
               JOIN listings AS l ON l.id = f.listing_id JOIN designs AS d ON d.id = f.design_id
               WHERE f.sha256 = ? AND f.role IN ('raw', 'ready') AND f.size = ?""",
            (sha, size),
        )
        elsewhere = []
        for row in matches:
            path = self.path(row["storage_path"])
            if not path.is_file() or fingerprint(path) != (size, sha):
                continue
            if row["listing_id"] == listing_id and row["role"] == role:
                return {"status": "already present", "file": self.public_file(row)}
            elsewhere.append({
                "id": row["listing_id"], "title": row["title"] or row["design_name"],
                "kind": row["kind"], "role": row["role"], "name": path.name,
            })
        name = safe_stem(Path(basename(proposed or original)).stem) + Path(original).suffix
        first_ready = role == "ready" and listing["kind"] == "physical" and listing["cover_id"] is None and not db.execute(
            "SELECT 1 FROM files WHERE listing_id = ? AND role = 'ready'", (listing_id,),
        ).fetchone()
        folder = Path("projects") / slug(PROJECTS[listing["kind"]]) / f"{slug(listing['name'])}-{listing_id}" / "photos" / role
        file_id = self.save_file(db, staged, size, sha, folder, name, original, listing["design_id"], listing_id, role)
        if first_ready:
            db.execute("UPDATE listings SET cover_id = ? WHERE id = ?", (file_id, listing_id))
            self.log(db, listing["design_id"], listing_id, "Selected cover automatically", file_id)
        row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return {"status": "saved", "file": self.public_file(row), "matches": elsewhere}

    def search(self, query, kind, collection_id):
        with self.read() as db:
            rows = db.execute(
                """WITH RECURSIVE branch(id) AS (
                       SELECT id FROM collections WHERE id = :collection
                       UNION ALL SELECT c.id FROM collections AS c JOIN branch ON c.parent_id = branch.id
                   )
                   SELECT l.id, l.design_id, l.kind, l.title, l.sku, l.aliases, l.cover_id, other.id AS counterpart_id,
                          d.name, d.number, d.model_id, d.collection_id, f.sha256 AS model_sha, c.name AS collection, f.original_name
                   FROM listings AS l JOIN designs AS d ON d.id = l.design_id
                   JOIN collections AS c ON c.id = d.collection_id JOIN files AS f ON f.id = d.model_id
                   LEFT JOIN listings AS other ON other.design_id = l.design_id AND other.kind <> l.kind
                   WHERE (:kind = '' OR l.kind = :kind)
                   AND (:collection IS NULL OR d.collection_id IN branch)""",
                {"kind": kind, "collection": collection_id},
            ).fetchall()
        query = folded(query)
        results = []
        for row in rows:
            fields = [row["title"], row["name"], row["sku"], *re.split(r"[,\n]", row["aliases"]), row["original_name"]]
            fields = [folded(field) for field in fields if field]
            tokens = re.findall(r"[^\W\d_]+|\d+", query)
            field_tokens = set(re.findall(r"[^\W\d_]+|\d+", " ".join(fields)))
            if not query:
                rank = 0
            elif query in fields:
                rank = 0 if row["title"] and query == fields[0] else 1
            elif any(re.search(rf"(?<!\w){re.escape(query)}(?!\d)", value) for value in fields):
                rank = 2
            elif tokens and all(token in field_tokens for token in tokens):
                rank = 3
            else:
                continue
            results.append((rank, dict(row)))
        results.sort(key=lambda hit: (hit[0], folded(hit[1]["collection"]), hit[1]["number"], hit[1]["kind"]))
        return [row for _, row in results]
