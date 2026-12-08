"""Folder imports: extra STL parts, choosing the main STL, design info, and the v6 -> v7 migration."""

import io
import json
import sqlite3
from pathlib import Path

import pytest

from app.catalog import SCHEMA_VERSION, Catalog, CatalogError
from conftest import photo_bytes, stl_bytes

V6_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v6.sql"


def add_part(catalog, listing, content, name):
    return catalog.import_part(listing, io.BytesIO(content), name)


def test_parts_are_saved_beside_the_model_and_deduplicated(shop, catalog):
    listing = shop.import_model(shop.collection(), original="frame.stl")
    disc = stl_bytes("disc")
    saved = add_part(catalog, listing, disc, "part2-disc.stl")
    assert saved["status"] == "saved"
    model = catalog.get_listing(listing)["model"]
    assert saved["file"]["storage_path"] == str(Path(model["storage_path"]).parent / "parts" / "part2-disc.stl")
    assert (catalog.root / saved["file"]["storage_path"]).read_bytes() == disc
    assert add_part(catalog, listing, disc, "copy.stl")["status"] == "already present"
    model_bytes = (catalog.root / model["storage_path"]).read_bytes()
    assert add_part(catalog, listing, model_bytes, "frame-again.stl")["status"] == "already present"
    item = catalog.get_listing(listing)
    assert [part["original_name"] for part in item["parts"]] == ["part2-disc.stl"]
    assert item["photos"] == []


def test_a_part_must_be_an_stl(shop, catalog):
    listing = shop.import_model(shop.collection())
    with pytest.raises(CatalogError, match="STL"):
        add_part(catalog, listing, b"not an stl at all", "notes.stl")
    with pytest.raises(CatalogError, match="STL"):
        add_part(catalog, listing, stl_bytes(), "part.obj")


def test_make_main_swaps_the_model_and_the_part(shop, catalog):
    listing = shop.import_model(shop.collection(), original="part1-frame.stl")
    before = catalog.get_listing(listing)
    frame = (catalog.root / before["model"]["storage_path"]).read_bytes()
    riser = stl_bytes("riser")
    part = add_part(catalog, listing, riser, "part3-riser.stl")["file"]

    catalog.make_main(listing, part["id"])

    after = catalog.get_listing(listing)
    assert after["model"]["id"] == part["id"]
    assert after["model"]["storage_path"] == before["model"]["storage_path"]
    assert after["model"]["original_name"] == "part3-riser.stl"
    assert (catalog.root / after["model"]["storage_path"]).read_bytes() == riser
    [old] = after["parts"]
    assert old["id"] == before["model"]["id"] and old["name"] == "part1-frame.stl"
    assert (catalog.root / old["storage_path"]).read_bytes() == frame
    assert not (catalog.root / part["storage_path"]).exists()
    assert not list(catalog.staging.glob("swap-*"))
    assert "main STL" in after["activity"][0]["message"]


def test_make_main_refuses_a_file_from_elsewhere(shop, catalog):
    vases = shop.collection()
    listing = shop.import_model(vases)
    other = shop.import_model(vases)
    part = add_part(catalog, other, stl_bytes("x"), "x.stl")["file"]
    photo = shop.photo(listing)["file"]
    for file_id in (part["id"], photo["id"]):
        with pytest.raises(CatalogError):
            catalog.make_main(listing, file_id)


def test_an_interrupted_swap_is_undone_at_startup(shop, catalog, library):
    listing = shop.import_model(shop.collection(), original="frame.stl")
    model = catalog.get_listing(listing)["model"]
    part = add_part(catalog, listing, stl_bytes("disc"), "disc.stl")["file"]
    # The crash came after the files moved but before the commit: the journal is there, the rows are not.
    operation = catalog.staging / "swap-crashed"
    operation.mkdir()
    aside = (operation / "old-model.stl").relative_to(catalog.root).as_posix()
    renames = [[model["storage_path"], aside], [part["storage_path"], model["storage_path"]],
               [aside, str(Path(part["storage_path"]).parent / "frame.stl")]]
    (operation / "journal.json").write_text(json.dumps(
        {"design_id": catalog.get_listing(listing)["design_id"], "model_id": part["id"], "renames": renames}))
    for old, new in renames:
        (catalog.root / old).rename(catalog.root / new)

    Catalog(library).initialize()

    assert (catalog.root / model["storage_path"]).read_bytes() != stl_bytes("disc")
    assert (catalog.root / part["storage_path"]).read_bytes() == stl_bytes("disc")
    assert not operation.exists()


def test_parts_follow_a_move_and_leave_with_the_design(shop, catalog, trash):
    top = shop.collection("Concrete", top=True)
    listing = shop.import_model(shop.collection("Modern", top))
    part = add_part(catalog, listing, stl_bytes("disc"), "disc.stl")["file"]
    catalog.move_design(listing, shop.collection("Root", top))
    [moved] = catalog.get_listing(listing)["parts"]
    assert moved["id"] == part["id"] and "root-1-" in moved["storage_path"]
    assert (catalog.root / moved["storage_path"]).is_file()

    catalog.delete_design(listing)
    assert not (catalog.root / moved["storage_path"]).exists()


def test_a_part_can_be_deleted_alone(shop, catalog, trash):
    listing = shop.import_model(shop.collection())
    part = add_part(catalog, listing, stl_bytes("disc"), "disc.stl")["file"]
    catalog.delete_photo(part["id"])
    assert catalog.get_listing(listing)["parts"] == []
    assert (trash / "disc.stl").is_file()


def test_info_is_saved_on_the_design(shop, catalog):
    listing = shop.import_model(shop.collection(), kind="both")
    digital = catalog.get_listing(listing)["counterpart"]["id"]
    assert catalog.get_listing(listing)["info"] == ""
    catalog.save_info(listing, "  # Bauhaus frame\r\nPrint on its back.  ")
    assert catalog.get_listing(digital)["info"] == "# Bauhaus frame\nPrint on its back."
    with pytest.raises(CatalogError, match="100,000"):
        catalog.save_info(listing, "x" * 100_001)


def test_etsy_prompt_lists_the_parts(shop, catalog):
    listing = shop.import_model(shop.collection(), kind="digital")
    part = add_part(catalog, listing, stl_bytes("disc"), "disc.stl")["file"]
    text = catalog.etsy_prompt(listing)["text"]
    assert "Other STL parts" in text and str(catalog.root / part["storage_path"]) in text
    assert "and the other parts below" in text


def test_v6_catalog_is_backed_up_and_migrated(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V6_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA foreign_keys = ON;
        BEGIN;
        INSERT INTO collections (id, parent_id, name, name_key, highest_number, code) VALUES (1, NULL, 'Shop', 'shop', 0, 'SHO');
        INSERT INTO collections (id, parent_id, name, name_key, highest_number, code) VALUES (2, 1, 'Vases', 'vases', 1, 'SV');
        INSERT INTO designs VALUES ('d1', 2, 1, 'Vases 1', 'f1', 'key-0000000000000001', '[]', 'l1');
        INSERT INTO listings (id, design_id, kind, sku) VALUES ('l1', 'd1', 'physical', 'SV-001-P');
        INSERT INTO files (id, design_id, listing_id, role, original_name, storage_path, size, sha256)
            VALUES ('f1', 'd1', NULL, 'model', 'a.stl', 'projects/models/a.stl', 1, 'x'),
                   ('f2', 'd1', 'l1', 'ready', 'b.jpg', 'projects/b.jpg', 1, 'y');
        UPDATE listings SET cover_id = 'f2' WHERE id = 'l1';
        INSERT INTO activity (design_id, listing_id, file_id, message) VALUES ('d1', 'l1', 'f2', 'Added b.jpg');
        COMMIT;
    """)
    db.close()

    Catalog(root).initialize()

    assert (root / "catalog-before-v7.sqlite").is_file()
    db = sqlite3.connect(root / "catalog.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("SELECT info FROM designs").fetchone() == ("",)
    assert db.execute("SELECT id, role FROM files ORDER BY id").fetchall() == [("f1", "model"), ("f2", "ready")]
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("""INSERT INTO files (id, design_id, role, original_name, storage_path, size, sha256)
                  VALUES ('f3', 'd1', 'part', 'c.stl', 'projects/models/parts/c.stl', 1, 'z')""")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM files WHERE id = 'f2'")  # still the cover: the links survived the rebuild
    index_names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"files_by_listing", "files_by_content"} <= index_names
    db.close()


def test_make_main_waits_for_a_replaced_stl_to_reach_the_trash(shop, catalog):
    listing = shop.import_model(shop.collection())
    part = add_part(catalog, listing, stl_bytes("disc"), "disc.stl")["file"]
    stuck = catalog.staging / "replace-stuck"
    stuck.mkdir()
    (stuck / "journal.json").write_text(json.dumps({
        "path": catalog.get_listing(listing)["model"]["storage_path"], "backup": "old.stl",
        "sha256": catalog.get_listing(listing)["model"]["sha256"], "had_old": True}))
    (stuck / "old.stl").write_bytes(stl_bytes("old"))
    catalog.trash = lambda path: (_ for _ in ()).throw(OSError("Trash unavailable"))
    with pytest.raises(CatalogError, match="waiting to go to the Trash"):
        catalog.make_main(listing, part["id"])
    assert catalog.get_listing(listing)["parts"][0]["id"] == part["id"]


def test_migration_keeps_photo_order(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V6_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        BEGIN;
        INSERT INTO collections (id, parent_id, name, name_key, highest_number, code) VALUES (1, NULL, 'Shop', 'shop', 0, 'SHO');
        INSERT INTO collections (id, parent_id, name, name_key, highest_number, code) VALUES (2, 1, 'Vases', 'vases', 1, 'SV');
        INSERT INTO designs VALUES ('d1', 2, 1, 'Vases 1', 'm', 'key-0000000000000001', '[]', 'l1');
        INSERT INTO listings (id, design_id, kind, sku) VALUES ('l1', 'd1', 'physical', 'SV-001-P');
        INSERT INTO files (id, design_id, listing_id, role, original_name, storage_path, size, sha256)
            VALUES ('m', 'd1', NULL, 'model', 'a.stl', 'a.stl', 1, 'x'), ('zz', 'd1', 'l1', 'ready', '1.jpg', '1.jpg', 1, 'y'),
                   ('aa', 'd1', 'l1', 'ready', '2.jpg', '2.jpg', 1, 'z');
        COMMIT;
    """)
    db.close()
    Catalog(root).initialize()
    db = sqlite3.connect(root / "catalog.sqlite")
    assert [r[0] for r in db.execute("SELECT id FROM files WHERE role = 'ready' ORDER BY rowid")] == ["zz", "aa"]
    db.close()
