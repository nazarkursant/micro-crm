"""Shared fixtures. Every test gets its own temporary library; local/ is never touched."""

import io
import os
import struct
from pathlib import Path
from uuid import uuid4

import pytest

from app.catalog import Catalog

REAL_LIBRARY = Path(__file__).resolve().parents[1] / "local"


def stl_bytes(label="model"):
    """A valid one-triangle binary STL; the label makes each file's content unique."""
    header = label.encode()[:80].ljust(80, b" ")
    triangle = struct.pack("<12fH", *([0.0] * 3), 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
    return header + struct.pack("<I", 1) + triangle


def photo_bytes(label="photo"):
    return b"\xff\xd8\xff\xe0" + label.encode() + b"\xff\xd9"


@pytest.fixture(autouse=True)
def trash(tmp_path, monkeypatch):
    """Stand-in for the macOS Trash: tests never touch the real one."""
    folder = tmp_path / "Trash"
    folder.mkdir()

    def move(path):
        os.replace(path, folder / Path(path).name)

    monkeypatch.setattr("app.catalog.move_to_trash", move)
    return folder


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "library"
    assert not root.resolve().is_relative_to(REAL_LIBRARY.resolve())
    return root


@pytest.fixture
def catalog(library):
    library.mkdir()
    catalog = Catalog(library)
    catalog.initialize()
    return catalog


class Shop:
    """Small helpers that call Catalog the way the UI does."""

    def __init__(self, catalog):
        self.catalog = catalog

    def collection(self, name="Vases", parent_id=None, top=False):
        """A collection for items: items live only in sub-collections, so without a parent it goes inside
        a shared top-level "Shop". top=True makes a top-level collection instead."""
        if parent_id is None and not top:
            parent_id = self.catalog.create_collection("Shop", None)["id"]
        return self.catalog.create_collection(name, parent_id)["id"]

    def next_number(self, collection_id):
        row = next(c for c in self.catalog.collections() if c["id"] == collection_id)
        return row["highest_number"] + 1

    def import_model(self, collection_id, kind="physical", content=None, original="model.stl", key=None, expected=None):
        content = stl_bytes(uuid4().hex) if content is None else content
        return self.catalog.import_model(
            io.BytesIO(content), original, collection_id, kind, key or str(uuid4()),
            self.next_number(collection_id) if expected is None else expected,
        )

    def title(self, listing_id, words):
        """Titles come from the Etsy link's words, so tests set one the same way the owner does."""
        link = "https://www.etsy.com/listing/1/" + "-".join(words.lower().split())
        self.catalog.save_sales(listing_id, "", "", link, "", [])

    def photo(self, listing_id, role="ready", content=None, original="photo.jpg", proposed=""):
        content = photo_bytes(uuid4().hex) if content is None else content
        return self.catalog.import_photo(listing_id, role, io.BytesIO(content), original, proposed)


@pytest.fixture
def shop(catalog):
    return Shop(catalog)
