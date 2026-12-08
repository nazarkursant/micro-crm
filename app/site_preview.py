"""Local settings, macOS folder selection, and static website previews."""

import json
import mimetypes
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock, Thread
from urllib.parse import unquote, urlsplit

from .catalog import CatalogError


SITE_FILES = frozenset({
    ".avif", ".css", ".gif", ".htm", ".html", ".ico", ".jpeg", ".jpg", ".js", ".json", ".mjs",
    ".mp3", ".mp4", ".ogg", ".otf", ".png", ".svg", ".ttf", ".wasm", ".webm", ".webp", ".woff", ".woff2", ".xml",
})


def choose_folder(start):
    script = '''on run argv
        set startFolder to POSIX file (item 1 of argv) as alias
        try
            set siteFolder to choose folder with prompt "Choose the website folder to preview" default location startFolder
            return POSIX path of siteFolder
        on error number -128
            return ""
        end try
    end run'''
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script, str(start)], check=True, capture_output=True, text=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise CatalogError("macOS could not open the folder picker. Try choosing the folder again.", 502) from error
    return result.stdout.removesuffix("\n")


def site_file(folder, parts):
    path = folder.joinpath(*parts)
    if path.is_dir():
        path = path / "index.html"
    elif not path.suffix and not path.exists():
        path = path.with_suffix(".html")
    path = path.resolve()
    if path.is_relative_to(folder) and not any(part.startswith(".") for part in path.relative_to(folder).parts):
        if path.suffix.lower() in SITE_FILES and path.is_file():
            return path


class PreviewHandler(BaseHTTPRequestHandler):
    def serve_file(self, send_body):
        port = self.server.server_port
        if self.headers.get("Host") != f"127.0.0.1:{port}":
            self.send_error(403)
            return

        try:
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                self.send_error(404)
                return
            parts = [part for part in unquote(url.path).split("/") if part]
            folder = self.server.preview.available_folder()
            path = None if not folder or any(part.startswith(".") for part in parts) else site_file(folder, parts)
            if path is None:
                self.send_error(404)
                return
            if not url.path.endswith("/") and folder.joinpath(*parts).is_dir():
                self.send_response(307)
                self.send_header("Location", url._replace(path=url.path + "/").geturl())
                self.end_headers()
                return
            source = path.open("rb")
        except (OSError, ValueError, RuntimeError):
            self.send_error(404)
            return

        with source:
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if send_body:
                shutil.copyfileobj(source, self.wfile)

    def do_GET(self):
        self.serve_file(send_body=True)

    def do_HEAD(self):
        self.serve_file(send_body=False)

    def log_message(self, format, *args):
        pass


class SitePreview:
    def __init__(self, library, start_folder):
        self.settings = library / "site-preview.json"
        self.start_folder = start_folder
        self.server = None
        self.lock = Lock()

    def saved_folder(self):
        try:
            path = json.loads(self.settings.read_text(encoding="utf-8")).get("path")
        except (OSError, ValueError, AttributeError):
            return None
        if isinstance(path, str) and Path(path).is_absolute():
            return Path(path)

    @staticmethod
    def has_home_page(folder):
        try:
            return bool(folder and folder.is_dir() and site_file(folder, ()))
        except (OSError, ValueError, RuntimeError):
            return False

    def available_folder(self):
        folder = self.saved_folder()
        return folder if self.has_home_page(folder) else None

    def status(self):
        folder = self.saved_folder()
        return {"path": str(folder) if folder else None, "available": self.has_home_page(folder)}

    def select(self):
        previous = self.saved_folder()
        start = previous if previous and previous.is_dir() else self.start_folder
        picked = choose_folder(start)
        if not picked:
            return {**self.status(), "cancelled": True}

        try:
            folder = Path(picked).resolve()
        except (OSError, ValueError, RuntimeError) as error:
            raise CatalogError("Could not read the chosen folder. Choose the folder containing index.html.") from error
        if not self.has_home_page(folder):
            raise CatalogError("Choose the folder containing the site's index.html file.")

        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.settings.parent, delete=False) as handle:
                temporary = Path(handle.name)
                json.dump({"path": str(folder)}, handle)
            temporary.replace(self.settings)
        except OSError as error:
            raise CatalogError("Could not save the website folder in the local library.", 500) from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return {"path": str(folder), "available": True, "cancelled": False}

    def url(self):
        if not self.available_folder():
            raise CatalogError("Choose a website folder in the Library first.", 404)
        # A separate loopback origin keeps site scripts outside the Library's origin.
        with self.lock:
            if self.server is None:
                try:
                    server = ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler)
                except OSError as error:
                    raise CatalogError("Could not start the local site preview. Try again.", 502) from error
                server.preview = self
                Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
                self.server = server
            return f"http://127.0.0.1:{self.server.server_port}/"

    def close(self):
        with self.lock:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
                self.server = None
