"""Loopback HTTP interface and macOS file actions."""

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .catalog import COLLECTION_COLORS, Catalog, CatalogError, PROJECTS
from .review import Review
from .site_export import build_site_listing
from .site_preview import SitePreview

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
SITE_EXPORTER = ROOT.parent / "propagenza" / "scripts" / "refresh-catalog.py"
MEDIA_TYPES = {
    ".avif": "image/avif", ".bmp": "image/bmp", ".dng": "image/x-adobe-dng",
    ".gif": "image/gif", ".heic": "image/heic", ".heif": "image/heif",
    ".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".png": "image/png",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".webp": "image/webp",
    ".stl": "model/stl",
}


class NewCollection(BaseModel):
    name: str
    parent_id: Optional[int] = None
    color: Optional[str] = None


class CollectionAttribute(BaseModel):
    name: str
    type: str
    id: Optional[str] = None


class EditCollection(NewCollection):
    attributes: Optional[list[CollectionAttribute]] = None


class Move(BaseModel):
    collection_id: int


class ReviewMove(Move):
    name: str
    version: str
    kind: str


class Identity(BaseModel):
    aliases: str
    sku: Optional[str] = None


class Cover(BaseModel):
    file_id: Optional[str]


class MainModel(BaseModel):
    file_id: str


class Info(BaseModel):
    info: str = ""


class AttributeText(BaseModel):
    value: str


class Variant(BaseModel):
    name: str = ""
    price: str = ""
    stock: str = ""


class Sales(BaseModel):
    price: str = ""
    stock: str = ""
    etsy_url: str = ""
    site_url: str = ""
    variants: list[Variant] = []


def library_id(root):
    return hashlib.sha256(os.fsencode(root)).hexdigest()


def show_in_finder(path, reveal=False):
    args = ["/usr/bin/open", "-R"] if reveal else ["/usr/bin/open"]
    try:
        subprocess.run([*args, str(path)], check=True, capture_output=True, timeout=10)
    except (subprocess.SubprocessError, OSError) as error:
        raise CatalogError("Finder could not show this location. Check that it is available on this Mac.", 502) from error
    return {"opened": True}


def create_app(library_root, port):
    catalog = Catalog(library_root)
    review = Review(catalog)
    preview = SitePreview(catalog.root, ROOT.parent)
    address = f"127.0.0.1:{port}"
    localhost = f"localhost:{port}"

    @asynccontextmanager
    async def lifespan(app):
        catalog.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (catalog.root / ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("This library is already open in another server.") from error
            catalog.initialize()
            review.initialize()
            try:
                yield
            finally:
                preview.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect_local_service(request, call_next):
        if request.headers.get("host") not in (address, localhost):
            return JSONResponse({"detail": "Use the local Library address."}, 403)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if (
                request.headers.get("x-propagenza-request") != "library"
                or origin not in (None, f"http://{address}", f"http://{localhost}")
            ):
                return JSONResponse({"detail": "Send changes from the local Library."}, 403)
            if int(request.headers.get("content-length") or 0) > 513 * 1024 * 1024:
                return JSONResponse({"detail": "Each file must be 512 MB or smaller."}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif "Cache-Control" not in response.headers:
            # The page and its scripts are revalidated on every load, so an updated Library never runs old code.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(CatalogError)
    async def catalog_error(request, error):
        return JSONResponse({"detail": str(error)}, error.status)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    def health():
        return {"app": "propagenza-library", "library": library_id(catalog.root)}

    @app.get("/api/site-preview")
    def site_preview_settings():
        return preview.status()

    @app.post("/api/site-preview/folder")
    def select_site_folder():
        return preview.select()

    @app.get("/site-preview")
    @app.get("/site-preview/{page:path}")
    def open_site_preview(page: str = ""):
        return RedirectResponse(preview.url() + quote(page), headers={"Cache-Control": "no-store"})

    @app.get("/api/review")
    def review_entries():
        return review.entries()

    @app.get("/api/review/file")
    def review_file(name: str, file: str, preview: bool = False):
        path = review.file(name, file)
        media_type = MEDIA_TYPES.get(path.suffix.lower())
        if preview and media_type:
            return FileResponse(path, media_type=media_type)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name)

    @app.post("/api/review/finder")
    def open_review_folder(name: Optional[str] = None):
        path = review.source(name) if name is not None else review.inbox()
        return show_in_finder(path, reveal=name is not None)

    @app.post("/api/review/move")
    def review_move(body: ReviewMove):
        return review.move(body.name, body.version, body.collection_id, body.kind)

    @app.get("/api/collections")
    def collections():
        return catalog.collections()

    @app.post("/api/collections")
    def add_collection(body: NewCollection):
        return catalog.create_collection(body.name, body.parent_id, body.color or "")

    @app.put("/api/collections/{collection_id}")
    def edit_collection(collection_id: int, body: EditCollection):
        return catalog.update_collection(collection_id, **body.model_dump())

    @app.delete("/api/collections/{collection_id}")
    def delete_collection(collection_id: int):
        catalog.delete_collection(collection_id)
        return {"deleted": True}

    @app.get("/api/listings")
    def listings(q: str = "", kind: str = "", collection_id: Optional[int] = None):
        if kind and kind not in PROJECTS:
            raise CatalogError("Choose a valid project.")
        return catalog.search(q, kind, collection_id)

    @app.get("/api/listings/{listing_id}")
    def listing(listing_id: str):
        item = catalog.get_listing(listing_id)
        item["has_review_source"] = review.originals(item["model"]).is_dir()
        return item

    @app.post("/api/listings/{listing_id}/review-source")
    def open_review_source(listing_id: str):
        item = catalog.get_listing(listing_id)
        path = review.originals(item["model"])
        if not path.is_dir():
            raise CatalogError("There is no review submission saved with this design.", 404)
        return show_in_finder(path)

    @app.post("/api/import")
    def import_model(
        file: UploadFile = File(...), collection_id: int = Form(...), kind: str = Form(...),
        import_key: str = Form(...), expected_number: int = Form(...),
    ):
        listing_id = catalog.import_model(
            file.file, file.filename or "", collection_id, kind, import_key, expected_number,
        )
        return {"id": listing_id}

    @app.post("/api/listings/{listing_id}/counterpart")
    def counterpart(listing_id: str):
        return {"id": catalog.counterpart(listing_id)}

    @app.post("/api/listings/{listing_id}/model")
    def replace_model(listing_id: str, file: UploadFile = File(...)):
        return catalog.replace_model(listing_id, file.file, file.filename or "")

    @app.post("/api/listings/{listing_id}/move")
    def move_design(listing_id: str, body: Move):
        return catalog.move_design(listing_id, body.collection_id)

    @app.get("/api/collection-colors")
    def collection_colors():
        return list(COLLECTION_COLORS)

    @app.put("/api/listings/{listing_id}/identity")
    def update_identity(listing_id: str, body: Identity):
        catalog.save_identity(listing_id, body.aliases, body.sku)
        return {"saved": True}

    @app.put("/api/listings/{listing_id}/sales")
    def update_sales(listing_id: str, body: Sales):
        catalog.save_sales(
            listing_id, body.price, body.stock, body.etsy_url, body.site_url,
            [variant.model_dump() for variant in body.variants],
        )
        return {"saved": True}

    @app.delete("/api/listings/{listing_id}")
    def delete_listing(listing_id: str):
        return catalog.delete_listing(listing_id)

    @app.delete("/api/listings/{listing_id}/design")
    def delete_design(listing_id: str):
        return catalog.delete_design(listing_id)

    @app.delete("/api/files/{file_id}")
    def delete_photo(file_id: str):
        return catalog.delete_photo(file_id)

    @app.get("/api/listings/{listing_id}/prompt/etsy")
    def etsy_prompt(listing_id: str):
        return catalog.etsy_prompt(listing_id)

    @app.post("/api/listings/{listing_id}/prompt/site")
    def site_prompt(listing_id: str):
        return catalog.site_prompt(listing_id, site_dir=preview.available_folder())

    @app.post("/api/listings/{listing_id}/build-site-page")
    def build_site_page(listing_id: str):
        folder = preview.available_folder()
        return catalog.site_prompt(listing_id, build=lambda: build_site_listing(catalog.root, folder, SITE_EXPORTER, listing_id))

    @app.post("/api/site-updates/{update_id}/confirm")
    def confirm_site_update(update_id: str):
        return catalog.confirm_site_update(update_id)

    @app.put("/api/listings/{listing_id}/cover")
    def set_cover(listing_id: str, body: Cover):
        catalog.set_cover(listing_id, body.file_id)
        return {"saved": True}

    @app.post("/api/listings/{listing_id}/photos")
    def add_photo(listing_id: str, role: str = Form(...), file: UploadFile = File(...), name: str = Form("")):
        return catalog.import_photo(listing_id, role, file.file, file.filename or "", name)

    @app.post("/api/listings/{listing_id}/parts")
    def add_part(listing_id: str, file: UploadFile = File(...)):
        return catalog.import_part(listing_id, file.file, file.filename or "")

    @app.put("/api/listings/{listing_id}/main-model")
    def make_main(listing_id: str, body: MainModel):
        return catalog.make_main(listing_id, body.file_id)

    @app.put("/api/listings/{listing_id}/info")
    def save_info(listing_id: str, body: Info):
        return catalog.save_info(listing_id, body.info)

    @app.put("/api/listings/{listing_id}/attributes/{attribute_id}")
    def save_attribute_text(listing_id: str, attribute_id: str, body: AttributeText):
        catalog.save_attribute_text(listing_id, attribute_id, body.value)
        return {"saved": True}

    @app.post("/api/listings/{listing_id}/attributes/{attribute_id}")
    def save_attribute_file(listing_id: str, attribute_id: str, file: UploadFile = File(...)):
        catalog.save_attribute_file(listing_id, attribute_id, file.file, file.filename or "")
        return {"saved": True}

    @app.get("/api/files/{file_id}/content")
    def content(file_id: str):
        row, path = catalog.get_file(file_id)
        if row["role"] == "attribute":
            return FileResponse(path, media_type="application/octet-stream", filename=row["original_name"])
        return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"))

    @app.get("/api/files/{file_id}/path")
    def file_path(file_id: str):
        _, path = catalog.get_file(file_id)
        return {"path": str(path)}

    @app.post("/api/files/{file_id}/{action}")
    def file_action(file_id: str, action: str):
        row, path = catalog.get_file(file_id)
        args = ["/usr/bin/open"]
        if action == "reveal":
            args.append("-R")
        elif action == "slicer" and row["role"] in ("model", "part"):
            slicer = os.environ.get("PROPAGENZA_SLICER")
            if slicer:
                args.extend(("-a", slicer))
        elif action != "open":
            raise CatalogError("This file action is unavailable.", 404)
        try:
            subprocess.run([*args, str(path)], check=True, capture_output=True, text=True, timeout=10)
        except (subprocess.SubprocessError, OSError) as error:
            raise CatalogError(
                "macOS could not hand off this file. Check the default app in Finder or use Reveal in Finder.", 502,
            ) from error
        return {"opened": True}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


class LibraryServer(uvicorn.Server):
    def __init__(self, config, url, launch_browser):
        super().__init__(config)
        self.url = url
        self.launch_browser = launch_browser

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started and self.launch_browser:
            subprocess.Popen(["/usr/bin/open", self.url])


def main():
    parser = argparse.ArgumentParser(description="Start the Propagenza Library on this Mac.")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--library", type=Path, default=ROOT / "local")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")
    url = f"http://127.0.0.1:{args.port}"
    try:
        with urlopen(f"{url}/api/health", timeout=0.4) as response:
            previous = json.load(response)
    except (URLError, ValueError, OSError):
        previous = None
    if previous == {"app": "propagenza-library", "library": library_id(args.library.resolve())}:
        print(f"Library is already running at {url}")
        if not args.no_browser:
            subprocess.run(["/usr/bin/open", url], check=True)
        return
    app = create_app(args.library, args.port)
    config = uvicorn.Config(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
    server = LibraryServer(config, url, not args.no_browser)
    try:
        server.run()
    except KeyboardInterrupt:
        return
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
