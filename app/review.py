"""The on-disk design inbox and its handoff to the catalog."""

import hashlib
import json
import os
import stat
from contextlib import ExitStack
from pathlib import Path
from threading import Lock

from .catalog import MAX_INFO, PHOTO_SUFFIXES, PROJECTS, CatalogError, new_id, verify_stl

TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
SOURCE_DIR = "review-source"


class Review:
    def __init__(self, catalog):
        self.catalog = catalog
        self.folder = catalog.root / "review"
        self.journals = catalog.staging / "review-moves"
        self.lock = Lock()

    def initialize(self):
        self.inbox()
        for journal in self.journals.glob("*.json"):
            self.finish_move(journal)
        for draft in self.journals.glob("*.tmp"):
            draft.unlink()

    def originals(self, model):
        return self.catalog.path(Path(model["storage_path"]).parent / SOURCE_DIR)

    def inbox(self):
        if self.folder.is_symlink():
            raise CatalogError("Use a regular folder for the Review inbox.", 409)
        self.folder.mkdir(exist_ok=True)
        return self.folder

    def source(self, name):
        if not name or name.startswith(".") or Path(name).name != name:
            raise CatalogError("Choose a design in the Review inbox.", 404)
        path = self.inbox() / name
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise CatalogError("This design has left the Review inbox. Refresh the page.", 404)
        return path

    def describe(self, source):
        is_folder = source.is_dir()
        files = []
        snapshot = []
        unsupported = False
        paths = source.rglob("*") if is_folder else (source,)
        for path in sorted(paths, key=lambda item: (str(item).casefold(), str(item))):
            info = path.lstat()
            relative = path.relative_to(source).as_posix() if is_folder else path.name
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                unsupported = True
                continue
            if stat.S_ISREG(info.st_mode):
                snapshot.append((relative, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
                if not any(part.startswith(".") for part in Path(relative).parts):
                    files.append(relative)

        models = [file for file in files if Path(file).suffix.lower() == ".stl"]
        main = next((file for file in models if file.lower() == "main.stl"), models[0] if models else None)
        version = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
        return {
            "name": source.name, "path": str(source), "folder": is_folder, "files": files,
            "main": main, "version": version, "unsupported": unsupported,
        }

    def entries(self):
        entries = []
        for source in sorted(self.inbox().iterdir(), key=lambda path: (path.name.casefold(), path.name)):
            try:
                entries.append(self.describe(self.source(source.name)))
            except (CatalogError, FileNotFoundError):
                continue
        return {"path": str(self.folder), "entries": entries}

    def file(self, name, relative):
        source = self.source(name)
        if not source.is_dir():
            if relative == source.name:
                return source
        else:
            path = source
            parts = Path(relative).parts
            if parts and all(not part.startswith((".", "/")) for part in parts):
                for part in parts:
                    path /= part
                    if path.is_symlink():
                        break
                else:
                    if path.is_file():
                        return path
        raise CatalogError("This review file is unavailable.", 404)

    def move(self, name, version, collection_id, kind):
        if kind not in (*PROJECTS, "both"):
            raise CatalogError("Choose Digital, Physical, or Both.")
        with self.lock:
            try:
                return self.move_submission(self.source(name), version, collection_id, kind)
            except FileNotFoundError as error:
                raise CatalogError("The submission changed. Refresh Review and try again.", 409) from error
            except OSError as error:
                raise CatalogError("The submission could not be moved. Check the files in Finder and try again.", 409) from error

    def move_submission(self, source, version, collection_id, kind):
        entry = self.describe(source)
        if entry["version"] != version:
            raise CatalogError("The submission changed. Refresh Review and try again.", 409)
        if entry["unsupported"]:
            raise CatalogError("Replace any links or special files with regular files before moving this design.")
        main = entry["main"]
        if not main:
            raise CatalogError("Add an STL export before moving this design to a collection.")

        key = "review-" + new_id()
        self.journals.mkdir(exist_ok=True)
        journal = self.journals / f"{key}.json"
        draft = journal.with_suffix(".tmp")
        notes = []
        with ExitStack() as staged_files:
            try:
                prepared = {}
                for relative in entry["files"]:
                    suffix = Path(relative).suffix.lower()
                    path = self.file(source.name, relative)
                    if suffix in TEXT_SUFFIXES:
                        with path.open(encoding="utf-8", errors="replace") as text:
                            value = text.read(MAX_INFO).strip()
                        if value:
                            notes.append((relative, value))
                    elif suffix in PHOTO_SUFFIXES or suffix == ".stl":
                        with path.open("rb") as stream:
                            staged = staged_files.enter_context(self.catalog.stage(stream))
                        if suffix == ".stl":
                            verify_stl(staged[0], staged[1])
                        prepared[relative] = staged
                with self.catalog.write() as db:
                    listing_id = self.catalog.create_design(
                        db, prepared.pop(main), Path(main).name, collection_id, kind, key, "review",
                    )
                    for relative, staged in prepared.items():
                        filename = Path(relative).name
                        if Path(filename).suffix.lower() == ".stl":
                            self.catalog.save_part(db, staged, listing_id, filename)
                        else:
                            self.catalog.save_photo(db, staged, listing_id, "ready", filename, "")
                    listing = self.catalog.listing(db, listing_id)
                    info = "\n\n".join(
                        f"## {relative}\n\n{value}" if len(notes) > 1 else value
                        for relative, value in notes
                    ).replace("\r\n", "\n").strip()[:MAX_INFO]
                    db.execute("UPDATE designs SET info = ? WHERE id = ?", (info, listing["design_id"]))
                    self.catalog.log(db, listing["design_id"], None, f"Moved from Review: {source.name}")

                    model = db.execute("SELECT storage_path FROM files WHERE id = ?", (listing["model_id"],)).fetchone()
                    archive = self.originals(model)
                    destination = archive if entry["folder"] else archive / source.name
                    current = self.describe(source)
                    if current["version"] != version or current["unsupported"]:
                        raise CatalogError("The submission changed. Refresh Review and try again.", 409)
                    record = {
                        "key": key, "source": source.name,
                        "destination": destination.relative_to(self.catalog.root).as_posix(),
                    }
                    with draft.open("x") as stream:
                        json.dump(record, stream)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(draft, journal)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(destination)
            finally:
                draft.unlink(missing_ok=True)
                if journal.exists():
                    self.finish_move(journal)
        return {"id": listing_id, "name": listing["name"]}

    def finish_move(self, journal):
        record = json.loads(journal.read_text())
        with self.catalog.read() as db:
            saved = db.execute("SELECT 1 FROM designs WHERE import_key = ?", (record["key"],)).fetchone()
        if not saved:
            destination = self.catalog.path(record["destination"])
            source = self.inbox() / record["source"]
            if destination.exists():
                if source.exists():
                    # A designer can reuse the same name while an interrupted move is being recovered.
                    source = source.with_name(f"{record['key'][:15]}-{source.name}")
                destination.rename(source)
        journal.unlink()
