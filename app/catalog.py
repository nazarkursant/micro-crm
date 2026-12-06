"""Catalog operations and verified copies for one local library."""

import hashlib
import json
import os
import re
import sqlite3
import struct
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

CHUNK_SIZE = 1024 * 1024
PHOTO_SUFFIXES = {
    ".avif", ".bmp", ".dng", ".gif", ".heic", ".heif", ".jpeg",
    ".jpg", ".png", ".tif", ".tiff", ".webp",
}
PROJECTS = {"physical": "Physical objects", "digital": "Digital downloads"}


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


class Catalog:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.staging = self.root / "staging"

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
            if version not in (0, 1):
                raise RuntimeError("This catalog needs a newer version of the Library.")
            db.execute("PRAGMA journal_mode = WAL")
            if not version:
                schema = Path(__file__).with_name("schema.sql").read_text()
                db.executescript("BEGIN IMMEDIATE;\n" + schema + "\nCOMMIT;")
            for staged in self.staging.glob("*.part"):
                self.reconcile(db, staged)
            for journal in self.staging.glob("*.json"):
                if not journal.with_suffix(".part").exists():
                    journal.unlink()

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
            rows = db.execute("SELECT id, name, parent_id, highest_number FROM collections ORDER BY name_key")
            return [
                {**dict(row), "next_filename": safe_stem(f"{row['name']} {row['highest_number'] + 1}") + ".stl"}
                for row in rows
            ]

    def collection(self, db, collection_id):
        row = db.execute("SELECT * FROM collections WHERE id = ?", (collection_id,)).fetchone()
        if not row:
            raise CatalogError("Choose an existing collection.", 404)
        return row

    def create_collection(self, name, parent_id):
        name = " ".join(name.split())
        if not name or len(name.encode()) > 100:
            raise CatalogError("Enter a collection name up to 100 bytes.")
        with self.write() as db:
            if parent_id is not None:
                parent = self.collection(db, parent_id)
                if parent["parent_id"] is not None:
                    raise CatalogError("Choose a top-level collection as the parent.")
            db.execute(
                "INSERT OR IGNORE INTO collections (name, name_key, parent_id) VALUES (?, ?, ?)",
                (name, folded(name), parent_id),
            )
            return dict(db.execute(
                "SELECT id, name, parent_id, highest_number FROM collections WHERE name_key = ? AND parent_id IS ?",
                (folded(name), parent_id),
            ).fetchone())

    def add_listing(self, db, design, kind, listing_id):
        db.execute("INSERT INTO listings (id, design_id, kind) VALUES (?, ?, ?)", (listing_id, design, kind))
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
                collection = self.collection(db, collection_id)
                number = collection["highest_number"] + 1
                if number != expected_number:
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

    def listing(self, db, listing_id):
        row = db.execute(
            """SELECT l.*, d.name, d.number, d.collection_id, d.model_id, c.name AS collection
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
                "SELECT id, kind FROM listings WHERE design_id = ? AND id <> ?", (row["design_id"], listing_id),
            ).fetchone()
            result["counterpart"] = dict(other) if other else None
            result["photos"] = [
                self.public_file(photo) for photo in db.execute(
                    "SELECT * FROM files WHERE listing_id = ? ORDER BY rowid", (listing_id,),
                )
            ]
            result["activity"] = [dict(event) for event in db.execute(
                """SELECT message, happened_at FROM activity WHERE design_id = ?
                   AND (listing_id IS NULL OR listing_id = ?) ORDER BY id DESC LIMIT 100""",
                (row["design_id"], listing_id),
            )]
            return result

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

    def save_identity(self, listing_id, title, sku, aliases):
        values = (title.strip(), sku.strip(), aliases.strip())
        if any(len(value) > limit for value, limit in zip(values, (200, 100, 1000))):
            raise CatalogError("Use up to 200 characters for the title, 100 for the SKU, and 1,000 for aliases.")
        with self.write() as db:
            listing = self.listing(db, listing_id)
            for field, value in zip(("title", "sku", "aliases"), values):
                if value != listing[field]:
                    self.log(db, listing["design_id"], listing_id, f"Updated {field}")
            db.execute("UPDATE listings SET title = ?, sku = ?, aliases = ? WHERE id = ?", (*values, listing_id))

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
                listing = self.listing(db, listing_id)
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
                folder = Path("projects") / slug(PROJECTS[listing["kind"]]) / f"{slug(listing['name'])}-{listing_id}" / "photos" / role
                file_id = self.save_file(db, staged, size, sha, folder, name, original, listing["design_id"], listing_id, role)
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
                          d.name, d.number, d.model_id, c.name AS collection, f.original_name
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
