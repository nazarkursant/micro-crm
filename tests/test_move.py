"""Moving a design to another collection, collection colours, and the v4 -> v5 migration."""

import json
import sqlite3
from pathlib import Path

import pytest

from app.catalog import COLLECTION_COLORS, SCHEMA_VERSION, Catalog, CatalogError
from conftest import photo_bytes

V4_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v4.sql"
RED, BLUE = COLLECTION_COLORS[2], COLLECTION_COLORS[5]


def counterpart_of(catalog, listing_id):
    return catalog.get_listing(listing_id)["counterpart"]["id"]


# --- moving ------------------------------------------------------------------------

def test_move_takes_the_next_number_renames_files_and_rewrites_skus(shop, catalog):
    top = shop.collection("Concrete", top=True)
    concrete = shop.collection("Modern", top)
    root = shop.collection("Root", top)
    shop.import_model(concrete)
    listing = shop.import_model(concrete, kind="both")  # Modern 2
    digital = counterpart_of(catalog, listing)
    photo = shop.photo(listing)["file"]
    old_photo = catalog.root / photo["storage_path"]
    old_model = catalog.root / catalog.get_listing(listing)["model"]["storage_path"]

    result = catalog.move_design(listing, root)

    assert result["name"] == "Root 1" and result["old_name"] == "Modern 2"
    assert [(item["old_sku"], item["sku"]) for item in result["listings"]] == [
        ("CM-002-P", "CR-001-P"), ("CM-002-D", "CR-001-D")]
    moved = catalog.get_listing(listing)
    assert (moved["name"], moved["number"], moved["collection_id"], moved["sku"]) == ("Root 1", 1, root, "CR-001-P")
    assert moved["aliases"] == "CM-002-P"
    assert catalog.get_listing(digital)["sku"] == "CR-001-D"
    model = catalog.root / moved["model"]["storage_path"]
    assert model.name == "Root 1.stl" and model.parent.name.startswith("root-1-") and model.is_file()
    assert not old_model.exists() and not old_model.parent.exists()
    new_photo = catalog.root / moved["photos"][0]["storage_path"]
    assert new_photo.read_bytes() and not old_photo.exists()
    assert f"root-1-{listing}" in moved["photos"][0]["storage_path"]
    assert moved["cover_id"] == photo["id"]
    collections = {row["id"]: row for row in catalog.collections()}
    assert collections[concrete]["highest_number"] == 2  # number 2 stays a gap
    assert collections[root]["highest_number"] == 1
    assert "Moved from Modern to Root" in moved["activity"][0]["message"]
    assert [hit["id"] for hit in catalog.search("CM-002-P", "", None)] == [listing]
    assert list(catalog.staging.iterdir()) == []
    # Photos added after the move land in the new folder.
    later = shop.photo(listing)["file"]
    assert f"root-1-{listing}" in later["storage_path"]


def test_next_import_after_a_move_continues_the_target_numbering(shop, catalog):
    a, b = shop.collection("Alpha"), shop.collection("Beta")
    shop.import_model(b)
    listing = shop.import_model(a)
    catalog.move_design(listing, b)
    assert catalog.get_listing(listing)["name"] == "Beta 2"
    assert catalog.get_listing(shop.import_model(b))["name"] == "Beta 3"
    assert catalog.get_listing(shop.import_model(a))["name"] == "Alpha 2"


def test_move_back_gets_a_fresh_number(shop, catalog):
    a, b = shop.collection("Alpha"), shop.collection("Beta")
    listing = shop.import_model(a)
    catalog.move_design(listing, b)
    catalog.move_design(listing, a)
    moved = catalog.get_listing(listing)
    assert (moved["name"], moved["sku"]) == ("Alpha 2", "SA-002-P")
    assert moved["aliases"] == "SA-001-P, SB-001-P"


def test_moving_into_the_same_collection_is_refused(shop, catalog):
    a = shop.collection("Alpha")
    listing = shop.import_model(a)
    with pytest.raises(CatalogError, match="already in Alpha"):
        catalog.move_design(listing, a)
    with pytest.raises(CatalogError):
        catalog.move_design(listing, 999)
    assert catalog.get_listing(listing)["sku"] == "SA-001-P"


def test_a_failed_move_puts_everything_back(shop, catalog, monkeypatch):
    a, b = shop.collection("Alpha"), shop.collection("Beta")
    listing = shop.import_model(a)
    photo = shop.photo(listing)["file"]
    before = catalog.get_listing(listing)
    real_rename, calls = __import__("os").rename, []

    def second_rename_fails(source, target):
        calls.append(source)
        if len(calls) == 2:
            raise OSError("disk went away")
        real_rename(source, target)

    monkeypatch.setattr("app.catalog.os.rename", second_rename_fails)
    with pytest.raises(OSError):
        catalog.move_design(listing, b)
    monkeypatch.undo()
    after = catalog.get_listing(listing)
    assert (after["name"], after["sku"], after["model"]["storage_path"]) == (
        before["name"], before["sku"], before["model"]["storage_path"])
    assert (catalog.root / after["model"]["storage_path"]).is_file()
    assert (catalog.root / photo["storage_path"]).is_file()
    assert next(c for c in catalog.collections() if c["id"] == b)["highest_number"] == 0
    assert list(catalog.staging.iterdir()) == []


def test_startup_undoes_a_move_that_never_committed(shop, catalog):
    a = shop.collection("Alpha")
    listing = shop.import_model(a)
    model = catalog.get_listing(listing)["model"]["storage_path"]
    folder = Path(model).parent.as_posix()
    moved = folder.replace("alpha-1-", "beta-1-")
    (catalog.root / folder).rename(catalog.root / moved)
    operation = catalog.staging / "move-test"
    operation.mkdir()
    (operation / "journal.json").write_text(json.dumps(
        {"design_id": catalog.get_listing(listing)["design_id"], "collection_id": 99, "number": 1,
         "renames": [[folder, moved]]}))
    catalog.initialize()
    assert (catalog.root / model).is_file()
    assert list(catalog.staging.iterdir()) == []


# --- colours -------------------------------------------------------------------------

def test_sub_collections_inherit_or_override_the_colour(shop, catalog):
    parent = catalog.create_collection("Concrete", None, RED)["id"]
    plain = shop.collection("Root", parent)
    own = catalog.create_collection("Tall", parent, BLUE)["id"]
    rows = {row["id"]: row for row in catalog.collections()}
    assert (rows[parent]["color"], rows[parent]["effective_color"]) == (RED, RED)
    assert (rows[plain]["color"], rows[plain]["effective_color"]) == ("", RED)
    assert (rows[own]["color"], rows[own]["effective_color"]) == (BLUE, BLUE)
    catalog.update_collection(parent, "Concrete", None, "")
    rows = {row["id"]: row for row in catalog.collections()}
    assert rows[plain]["effective_color"] == "" and rows[own]["effective_color"] == BLUE


def test_colour_is_kept_unless_given_and_must_be_a_preset(shop, catalog):
    collection = catalog.create_collection("Modern", None, BLUE.upper())["id"]
    assert catalog.update_collection(collection, "Modern", None)["color"] == BLUE
    with pytest.raises(CatalogError, match="colours"):
        catalog.update_collection(collection, "Modern", None, "#123456")
    with pytest.raises(CatalogError):
        catalog.create_collection("Other", None, "red")


def test_search_results_name_their_collection(shop, catalog):
    a = shop.collection("Alpha")
    shop.import_model(a)
    assert catalog.search("", "", None)[0]["collection_id"] == a


# --- migration -----------------------------------------------------------------------

def test_v4_catalog_gets_colours_and_keeps_its_codes(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V4_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA journal_mode = WAL;
        INSERT INTO collections (id, name, name_key, highest_number, code) VALUES (1, 'Modern', 'modern', 0, 'XYZ');
        INSERT INTO collections (id, name, name_key, highest_number, code, parent_id) VALUES (2, 'Sub', 'sub', 0, 'SUB', 1);
        INSERT INTO collections (id, name, name_key, highest_number, code, parent_id) VALUES (3, 'Kept', 'kept', 0, 'KEP', 1);
    """)
    db.close()
    catalog = Catalog(root)
    catalog.initialize()
    with catalog.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    rows = {row["id"]: row for row in catalog.collections()}
    assert (rows[1]["code"], rows[1]["color"], rows[2]["effective_color"]) == ("XYZ", "", "")
    # v6 gives sub-collections the two-letter codes (Modern/Sub → MS, Modern/Kept → MK).
    assert (rows[2]["code"], rows[3]["code"]) == ("MS", "MK")
    assert (root / "catalog-before-v5.sqlite").exists()
    catalog.update_collection(1, "Modern", None, RED)
    assert {row["id"]: row for row in catalog.collections()}[2]["effective_color"] == RED
