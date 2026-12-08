"""Step 4b: generated SKUs, titles from the Etsy link, raw photos on physical listings only, the photo to-do,
deleting photos/listings/designs/collections, editing collections, and the v3 -> v4 migration."""

import json
import sqlite3
from pathlib import Path

import pytest

from app.catalog import SCHEMA_VERSION, Catalog, CatalogError, code_base, title_from_etsy
from conftest import photo_bytes

V3_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v3.sql"
V5_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v5.sql"
V7_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v7.sql"
V8_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v8.sql"


def task(catalog, listing_id, task_id):
    return next(item for item in catalog.get_listing(listing_id)["tasks"] if item["id"] == task_id)


def counterpart_of(catalog, listing_id):
    return catalog.get_listing(listing_id)["counterpart"]["id"]


# --- SKU ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, code", [
    ("Modern", "MOD"), ("S-shaped", "SSH"), ("3d Printed", "3PR"), ("Fun", "FUN"),
    ("Bud Vase Mini", "BVM"), ("Ab", "AB"), ("Ваза", "COL"),
])
def test_collection_code(name, code):
    assert code_base(name) == code


def test_skus_are_parent_letter_own_letter_number_and_kind(shop, catalog):
    printed = shop.collection("3d Printed", top=True)
    modern = shop.collection("Modern", parent_id=printed)
    first = shop.import_model(modern, kind="both")
    second = shop.import_model(modern, kind="physical")
    assert catalog.get_listing(first)["sku"] == "3M-001-P"
    assert catalog.get_listing(counterpart_of(catalog, first))["sku"] == "3M-001-D"
    assert catalog.get_listing(second)["sku"] == "3M-002-P"
    assert catalog.get_listing(catalog.counterpart(second))["sku"] == "3M-002-D"


def test_same_letters_get_a_number(shop, catalog):
    concrete = shop.collection("Concrete", top=True)
    modern = shop.collection("Modern", parent_id=concrete)
    mini = shop.collection("Mini", parent_id=concrete)
    codes = {row["id"]: row["code"] for row in catalog.collections()}
    assert (codes[concrete], codes[modern], codes[mini]) == ("CON", "CM", "CM2")


def test_code_follows_names_until_the_first_design_then_stays(shop, catalog):
    concrete = shop.collection("Concrete", top=True)
    printed = shop.collection("3d Printed", top=True)
    root = shop.collection("Root", parent_id=concrete)
    code = lambda: next(row["code"] for row in catalog.collections() if row["id"] == root)
    catalog.update_collection(root, "Bowls", concrete)
    assert code() == "CB"
    catalog.update_collection(root, "Bowls", printed)
    assert code() == "3B"
    listing = shop.import_model(root)
    catalog.delete_design(listing)
    # It had a design, so its code is frozen even though it is empty again.
    catalog.update_collection(root, "Bowls", concrete)
    assert code() == "3B"
    catalog.update_collection(printed, "Printed", None)
    assert code() == "3B"


# --- title from the Etsy link ----------------------------------------------------------

@pytest.mark.parametrize("url, title", [
    ("https://www.etsy.com/listing/4579093394/spiral-bud-vase-with-8-inch-glass-tube",
     "Spiral Bud Vase with 8 Inch Glass Tube"),
    ("https://www.etsy.com/listing/4627996928/spiral-vase-stl-for-a-30-mm-test-tube-3d?ref=shop",
     "Spiral Vase STL for a 30 mm Test Tube 3D"),
    ("https://www.etsy.com/uk/listing/12/the-vase", "The Vase"),
    ("https://etsy.me/3abcdef", ""),
    ("https://www.etsy.com/listing/12", ""),
    ("", ""),
])
def test_title_from_etsy(url, title):
    assert title_from_etsy(url) == title


def test_removing_the_etsy_link_clears_the_title(shop, catalog):
    listing = shop.import_model(shop.collection("Vases"))
    shop.title(listing, "Tall Vase")
    assert catalog.get_listing(listing)["title"] == "Tall Vase"
    catalog.save_sales(listing, "", "", "", "", [])
    assert catalog.get_listing(listing)["title"] == ""


def test_other_sales_edits_keep_the_title(shop, catalog):
    listing = shop.import_model(shop.collection("Vases"))
    shop.title(listing, "Tall Vase")
    catalog.save_sales(listing, "30", "", "https://www.etsy.com/listing/1/tall-vase", "", [])
    assert catalog.get_listing(listing)["title"] == "Tall Vase"


# --- photos ----------------------------------------------------------------------------

def test_raw_photos_are_for_physical_listings_only(shop, catalog):
    digital = shop.import_model(shop.collection("Vases"), kind="digital")
    with pytest.raises(CatalogError, match="Raw photos belong to the physical listing"):
        shop.photo(digital, role="raw")
    assert catalog.get_listing(digital)["photos"] == []
    assert list(catalog.staging.iterdir()) == []


def test_photo_task_closes_with_a_finished_photo(shop, catalog):
    physical = shop.import_model(shop.collection("Vases"), kind="both")
    digital = counterpart_of(catalog, physical)
    assert task(catalog, physical, "photos")["done"] is False
    shop.photo(physical, role="raw")
    assert task(catalog, physical, "photos")["done"] is False
    shop.photo(physical, role="ready")
    assert task(catalog, physical, "photos")["done"] is True
    # A digital download may be shown with the printed piece's photos.
    assert task(catalog, digital, "photos")["done"] is True


# --- deleting --------------------------------------------------------------------------

def test_delete_photo_sends_it_to_the_trash_and_clears_the_cover(shop, catalog, trash):
    listing = shop.import_model(shop.collection("Vases"))
    cover = shop.photo(listing, content=photo_bytes("cover"), original="cover.jpg")["file"]
    shop.photo(listing, content=photo_bytes("other"), original="other.jpg")
    assert catalog.get_listing(listing)["cover_id"] == cover["id"]

    assert catalog.delete_photo(cover["id"]) == {"deleted": True}

    item = catalog.get_listing(listing)
    assert item["cover_id"] is None
    assert [photo["original_name"] for photo in item["photos"]] == ["other.jpg"]
    assert not (catalog.root / cover["storage_path"]).exists()
    assert (trash / Path(cover["storage_path"]).name).read_bytes() == photo_bytes("cover")
    assert "went to the Trash" in item["activity"][0]["message"]
    assert list(catalog.staging.iterdir()) == []
    with pytest.raises(CatalogError):
        catalog.delete_photo(cover["id"])


def test_deleting_a_photo_shows_up_in_the_next_site_update(shop, catalog):
    listing = shop.import_model(shop.collection("Vases"))
    photo = shop.photo(listing)["file"]
    catalog.confirm_site_update(catalog.site_prompt(listing)["update_id"])
    catalog.delete_photo(photo["id"])
    assert catalog.site_prompt(listing)["changes"] == ["1 photo removed"]


def test_model_file_is_not_a_photo(shop, catalog):
    listing = shop.import_model(shop.collection("Vases"))
    with pytest.raises(CatalogError):
        catalog.delete_photo(catalog.get_listing(listing)["model"]["id"])


def test_delete_one_listing_keeps_the_design(shop, catalog, trash):
    physical = shop.import_model(shop.collection("Vases"), kind="both")
    digital = counterpart_of(catalog, physical)
    shop.photo(physical, role="raw")
    photo = shop.photo(physical)["file"]
    catalog.save_sales(physical, "24", "", "", "", [{"name": "Red", "price": "", "stock": ""}])
    catalog.site_prompt(physical)

    catalog.delete_listing(physical)

    with pytest.raises(CatalogError):
        catalog.get_listing(physical)
    item = catalog.get_listing(digital)
    assert item["counterpart"] is None
    assert "Deleted the physical listing; its photos went to the Trash" in [event["message"] for event in item["activity"]]
    assert not (catalog.root / photo["storage_path"]).exists()
    assert any(path.name.endswith(physical) for path in trash.iterdir())
    with catalog.read() as db:
        assert db.execute("SELECT entry_listing_id FROM designs").fetchone()[0] == digital
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    # The import that made it can be retried safely and lands on the remaining listing.
    assert [hit["id"] for hit in catalog.search("", "", None)] == [digital]


def test_the_only_listing_cannot_be_deleted_alone(shop, catalog):
    listing = shop.import_model(shop.collection("Vases"))
    with pytest.raises(CatalogError, match="Delete the whole design instead"):
        catalog.delete_listing(listing)
    assert catalog.get_listing(listing)["id"] == listing


def test_delete_design_removes_everything_and_keeps_its_number(shop, catalog, trash):
    vases = shop.collection("Vases")
    physical = shop.import_model(vases, kind="both")
    model = catalog.root / catalog.get_listing(physical)["model"]["storage_path"]
    photo = shop.photo(physical)["file"]
    shop.photo(counterpart_of(catalog, physical))

    catalog.delete_design(physical)

    assert catalog.search("", "", None) == []
    assert not model.exists() and not (catalog.root / photo["storage_path"]).exists()
    assert {path.name.rsplit("-", 1)[0] for path in trash.iterdir()} == {"vases-1"}
    assert len(list(trash.iterdir())) == 3  # the model folder and both listing folders
    with catalog.read() as db:
        for table in ("designs", "listings", "files", "activity", "variants", "site_updates"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert catalog.get_listing(shop.import_model(vases))["name"] == "Vases 2"


def test_a_failed_delete_puts_the_files_back(shop, catalog, monkeypatch):
    listing = shop.import_model(shop.collection("Vases"))
    photo = shop.photo(listing)["file"]
    path = catalog.root / photo["storage_path"]

    def broken_rename(source, target):
        raise OSError("disk went away")

    monkeypatch.setattr("app.catalog.os.rename", broken_rename)
    with pytest.raises(OSError):
        catalog.delete_photo(photo["id"])
    assert path.read_bytes() and catalog.get_listing(listing)["photos"][0]["id"] == photo["id"]
    assert list(catalog.staging.iterdir()) == []


def test_startup_finishes_or_undoes_an_interrupted_delete(shop, catalog, trash):
    listing = shop.import_model(shop.collection("Vases"))
    kept = shop.photo(listing, content=photo_bytes("kept"), original="kept.jpg")["file"]
    gone = shop.photo(listing, content=photo_bytes("gone"), original="gone.jpg")["file"]

    def interrupted(file):
        """What a crash leaves: the file moved aside, the journal written, the catalog in some state."""
        operation = catalog.staging / f"remove-{file['id']}"
        (operation / "0").mkdir(parents=True)
        name = Path(file["storage_path"]).name
        (catalog.root / file["storage_path"]).rename(operation / "0" / name)
        (operation / "journal.json").write_text(json.dumps(
            {"table": "files", "id": file["id"], "moves": [[file["storage_path"], f"0/{name}"]]}))

    interrupted(kept)  # The catalog never committed: the row is still there.
    interrupted(gone)
    with catalog.write() as db:  # This one did commit.
        db.execute("UPDATE activity SET file_id = NULL WHERE file_id = ?", (gone["id"],))
        db.execute("DELETE FROM files WHERE id = ?", (gone["id"],))
    catalog.initialize()

    assert (catalog.root / kept["storage_path"]).read_bytes() == photo_bytes("kept")
    assert (trash / Path(gone["storage_path"]).name).read_bytes() == photo_bytes("gone")
    assert list(catalog.staging.iterdir()) == []


def test_trash_failure_is_retried_at_startup(shop, catalog, monkeypatch, trash):
    listing = shop.import_model(shop.collection("Vases"))
    photo = shop.photo(listing)["file"]

    def refuse(path):
        raise OSError("Finder is busy")

    with monkeypatch.context() as patch:
        patch.setattr("app.catalog.move_to_trash", refuse)
        result = catalog.delete_photo(photo["id"])
    assert "will try again" in result["warning"]
    assert catalog.get_listing(listing)["photos"] == []
    assert len(list(catalog.staging.glob("remove-*"))) == 1
    catalog.initialize()
    assert list(catalog.staging.iterdir()) == []
    assert (trash / Path(photo["storage_path"]).name).exists()


# --- collections -----------------------------------------------------------------------

def test_move_a_collection_under_another_parent(shop, catalog):
    home = shop.collection("Home", top=True)
    vases = shop.collection("Vases")
    listing = shop.import_model(vases)
    catalog.update_collection(vases, "Vases", home)
    assert next(row for row in catalog.collections() if row["id"] == vases)["parent_id"] == home
    assert [hit["id"] for hit in catalog.search("", "", home)] == [listing]
    with pytest.raises(CatalogError, match="holds items"):
        catalog.update_collection(vases, "Vases", None)
    empty = shop.collection("Empty")
    catalog.update_collection(empty, "Empty", None)
    assert next(row for row in catalog.collections() if row["id"] == empty)["parent_id"] is None


def test_items_go_only_in_sub_collections(shop, catalog):
    top = shop.collection("Concrete", top=True)
    with pytest.raises(CatalogError, match="top-level collection"):
        shop.import_model(top, expected=1)
    assert catalog.search("", "", None) == []
    listing = shop.import_model(shop.collection("Root", parent_id=top))
    with pytest.raises(CatalogError, match="top-level collection"):
        catalog.move_design(listing, top)


@pytest.mark.parametrize("case, message", [
    ("self", "its own parent"), ("nested parent", "top-level collection"),
    ("has children", "sub-collections"), ("name taken", "already a collection"),
])
def test_collection_moves_that_are_refused(shop, catalog, case, message):
    home = shop.collection("Home", top=True)
    child = shop.collection("Vases", parent_id=home)
    other = shop.collection("Vases", top=True)
    target, parent = {
        "self": (home, home), "nested parent": (other, child),
        "has children": (home, other), "name taken": (other, home),
    }[case]
    name = next(row["name"] for row in catalog.collections() if row["id"] == target)
    with pytest.raises(CatalogError, match=message):
        catalog.update_collection(target, name, parent)


def test_rename_only_while_the_collection_has_no_designs(shop, catalog):
    empty = shop.collection("Typo Colection")
    parent = next(row["parent_id"] for row in catalog.collections() if row["id"] == empty)
    catalog.update_collection(empty, "Bowls", parent)
    assert next(row for row in catalog.collections() if row["id"] == empty)["name"] == "Bowls"
    shop.import_model(empty)
    with pytest.raises(CatalogError, match="keeps its name"):
        catalog.update_collection(empty, "Plates", parent)


def test_delete_only_empty_collections(shop, catalog):
    home = shop.collection("Home", top=True)
    shop.collection("Vases", parent_id=home)
    used = shop.collection("Used", parent_id=home)
    listing = shop.import_model(used)
    with pytest.raises(CatalogError, match="sub-collections"):
        catalog.delete_collection(home)
    with pytest.raises(CatalogError, match="designs"):
        catalog.delete_collection(used)
    catalog.delete_design(listing)
    catalog.delete_collection(used)
    spare = shop.collection("Spare", top=True)
    catalog.delete_collection(spare)
    assert sorted(row["name"] for row in catalog.collections()) == ["Home", "Vases"]


def test_collections_report_what_the_edit_dialog_allows(shop, catalog):
    home = shop.collection("Home", top=True)
    vases = shop.collection("Vases", parent_id=home)
    shop.import_model(vases)
    rows = {row["id"]: row for row in catalog.collections()}
    assert (rows[home]["designs"], rows[home]["children"], rows[home]["code"]) == (0, 1, "HOM")
    assert (rows[vases]["designs"], rows[vases]["children"], rows[vases]["code"]) == (1, 0, "HV")


# --- migration ---------------------------------------------------------------------------

def old_catalog(root):
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V3_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA journal_mode = WAL;
        INSERT INTO collections (id, name, name_key, highest_number) VALUES (1, 'Modern', 'modern', 1);
        INSERT INTO collections (id, name, name_key, highest_number, parent_id) VALUES (2, '3d Printed', '3d printed', 0, 1);
        INSERT INTO collections (id, name, name_key, highest_number) VALUES (3, '3d Printed', '3d printed', 0);
        INSERT INTO files (id, design_id, role, original_name, storage_path, size, sha256)
            VALUES ('f1', 'd1', 'model', 'v.stl', 'projects/models/v/Modern 1.stl', 1, 'x');
        INSERT INTO designs VALUES ('d1', 1, 1, 'Modern 1', 'f1', 'k', 's', 'l1');
        INSERT INTO listings (id, design_id, kind, title, aliases, etsy_url) VALUES
            ('l1', 'd1', 'physical', 'Spiral Bud Vase, Propagation Holder', 'spiral',
             'https://www.etsy.com/listing/45/spiral-bud-vase-with-8-inch-glass-tube');
        INSERT INTO listings (id, design_id, kind, etsy_url) VALUES
            ('l2', 'd1', 'digital', 'https://www.etsy.com/listing/46/spiral-vase-stl');
    """)
    db.close()


def test_v3_catalog_is_backed_up_and_migrated(tmp_path):
    root = tmp_path / "old"
    old_catalog(root)
    catalog = Catalog(root)
    catalog.initialize()
    with catalog.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        codes = dict(db.execute("SELECT id, code FROM collections").fetchall())
    # v6: the sub-collection gets the new two-letter code; top-level ones keep theirs.
    assert codes == {1: "MOD", 2: "M3", 3: "3PR2"}
    backup = sqlite3.connect(root / "catalog-before-v4.sqlite")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 3
    backup.close()
    physical, digital = catalog.get_listing("l1"), catalog.get_listing("l2")
    assert (physical["sku"], digital["sku"]) == ("MOD-001-P", "MOD-001-D")
    assert physical["title"] == "Spiral Bud Vase with 8 Inch Glass Tube"
    assert physical["aliases"] == "spiral, Spiral Bud Vase  Propagation Holder"
    assert digital["title"] == "Spiral Vase STL"
    assert [hit["id"] for hit in catalog.search("propagation holder", "", None)] == ["l1"]
    new = catalog.create_collection("Mono", None)
    assert new["code"] == "MON"
    catalog.initialize()


def test_a_failed_migration_leaves_the_v3_catalog_untouched(tmp_path, monkeypatch):
    root = tmp_path / "old"
    old_catalog(root)

    def half_done(self, db):
        db.execute("UPDATE collections SET code = 'XXX' WHERE id = 1")
        raise sqlite3.OperationalError("power cut")

    monkeypatch.setattr(Catalog, "fill_codes_and_titles", half_done)
    with pytest.raises(sqlite3.OperationalError):
        Catalog(root).initialize()
    db = sqlite3.connect(root / "catalog.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 3
    columns = [row[1] for row in db.execute("PRAGMA table_info(collections)")]
    assert "code" not in columns
    db.close()


def test_sku_can_be_edited_and_the_old_one_becomes_an_alias(shop, catalog):
    listing = shop.import_model(shop.collection("Modern"))
    catalog.save_identity(listing, "night vase", "VASE-NIGHT")
    saved = catalog.get_listing(listing)
    assert saved["sku"] == "VASE-NIGHT"
    assert saved["aliases"] == "night vase, SM-001-P"
    assert [hit["id"] for hit in catalog.search("SM-001-P", "", None)] == [listing]
    assert any("SKU SM-001-P is now VASE-NIGHT" in event["message"] for event in saved["activity"])
    # Saving again with the same SKU changes nothing and adds no alias.
    catalog.save_identity(listing, saved["aliases"], "VASE-NIGHT")
    assert catalog.get_listing(listing)["aliases"] == "night vase, SM-001-P"
    # Leaving the SKU out keeps it.
    catalog.save_aliases(listing, "other")
    assert catalog.get_listing(listing)["sku"] == "VASE-NIGHT"


@pytest.mark.parametrize("sku", ["", "   ", "HAS SPACE", "A,B", "X" * 33])
def test_bad_skus_are_refused(shop, catalog, sku):
    listing = shop.import_model(shop.collection("Modern"))
    with pytest.raises(CatalogError):
        catalog.save_identity(listing, "", sku)
    assert catalog.get_listing(listing)["sku"] == "SM-001-P"


def test_a_sku_used_elsewhere_is_refused_ignoring_case(shop, catalog):
    listing = shop.import_model(shop.collection("Modern"), kind="both")
    with pytest.raises(CatalogError) as error:
        catalog.save_identity(listing, "", "sm-001-d")
    assert error.value.status == 409
    assert catalog.get_listing(listing)["sku"] == "SM-001-P"


def test_an_edited_sku_reopens_the_site_update(shop, catalog):
    listing = shop.import_model(shop.collection("Modern"))
    prompt = catalog.site_prompt(listing)
    catalog.confirm_site_update(prompt["update_id"])
    catalog.save_identity(listing, "", "NEW-1")
    assert "SKU: SM-001-P → NEW-1" in catalog.site_prompt(listing)["text"]


# --- v5 -> v6: two-letter SKUs -----------------------------------------------------------

def v5_catalog(root):
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V5_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA journal_mode = WAL;
        INSERT INTO collections (id, name, name_key, highest_number, code) VALUES (1, '3d Printed', '3d printed', 0, '3PR');
        INSERT INTO collections (id, name, name_key, highest_number, code, parent_id) VALUES (2, 'Modern', 'modern', 3, 'MOD', 1);
        INSERT INTO collections (id, name, name_key, highest_number, code) VALUES (3, 'Loose', 'loose', 1, 'LOO');
        INSERT INTO files (id, design_id, role, original_name, storage_path, size, sha256) VALUES
            ('f1', 'd1', 'model', 'a.stl', 'projects/models/a/Modern 1.stl', 1, 'a'),
            ('f2', 'd2', 'model', 'b.stl', 'projects/models/b/Modern 2.stl', 1, 'b'),
            ('f3', 'd3', 'model', 'c.stl', 'projects/models/c/Modern 3.stl', 1, 'c'),
            ('f4', 'd4', 'model', 'd.stl', 'projects/models/d/Loose 1.stl', 1, 'd');
        INSERT INTO designs VALUES ('d1', 2, 1, 'Modern 1', 'f1', 'k1', 's', 'l1'), ('d2', 2, 2, 'Modern 2', 'f2', 'k2', 's', 'l3'),
                                   ('d3', 2, 3, 'Modern 3', 'f3', 'k3', 's', 'l4'), ('d4', 3, 1, 'Loose 1', 'f4', 'k4', 's', 'l5');
        INSERT INTO listings (id, design_id, kind, sku, aliases, etsy_url) VALUES
            ('l1', 'd1', 'physical', 'MOD-001-P', 'spiral', 'https://www.etsy.com/listing/1/spiral'),
            ('l2', 'd1', 'digital', 'MOD-001-D', '', ''),
            ('l3', 'd2', 'physical', 'MY-OWN', '', ''),
            ('l4', 'd3', 'physical', 'MOD-003-P-2', '', ''),
            ('l5', 'd4', 'physical', 'LOO-001-P', '', '');
    """)
    db.close()


def test_v5_catalog_moves_generated_skus_to_the_new_format(tmp_path):
    root = tmp_path / "old"
    v5_catalog(root)
    catalog = Catalog(root)
    catalog.initialize()
    codes = {row["id"]: row["code"] for row in catalog.collections()}
    assert codes == {1: "3PR", 2: "3M", 3: "LOO"}
    skus = {key: (catalog.get_listing(key)["sku"], catalog.get_listing(key)["aliases"]) for key in ("l1", "l2", "l3", "l4", "l5")}
    assert skus == {
        "l1": ("3M-001-P", "spiral, MOD-001-P"),
        "l2": ("3M-001-D", "MOD-001-D"),
        "l3": ("MY-OWN", ""),  # typed by hand: kept
        "l4": ("3M-003-P", "MOD-003-P-2"),
        "l5": ("LOO-001-P", ""),  # an item left in a top-level collection keeps its SKU
    }
    assert [hit["id"] for hit in catalog.search("MOD-001-P", "", None)] == ["l1"]
    assert "SKU MOD-001-P is now 3M-001-P" in catalog.get_listing("l1")["activity"][0]["message"]
    backup = sqlite3.connect(root / "catalog-before-v6.sqlite")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 5
    backup.close()


def test_a_failed_v6_migration_changes_nothing(tmp_path, monkeypatch):
    root = tmp_path / "old"
    v5_catalog(root)

    def fail(self, db, *args):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(Catalog, "log", fail)
    with pytest.raises(sqlite3.OperationalError):
        Catalog(root).initialize()
    db = sqlite3.connect(root / "catalog.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 5
    assert db.execute("SELECT code FROM collections WHERE id = 2").fetchone()[0] == "MOD"
    assert db.execute("SELECT sku FROM listings WHERE id = 'l1'").fetchone()[0] == "MOD-001-P"
    db.close()


def test_v7_collection_gets_empty_attributes(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.executescript(V7_SCHEMA.read_text())
        db.execute("INSERT INTO collections (id, name, name_key, code) VALUES (1, 'Vases', 'vases', 'VAS')")
    db.close()

    catalog = Catalog(root)
    catalog.initialize()
    row, = catalog.collections()
    assert (row["id"], row["name"], row["code"], row["attributes"]) == (1, "Vases", "VAS", [])
    with catalog.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    backup = sqlite3.connect(root / "catalog-before-v8.sqlite")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 7
    backup.close()


def test_v8_attributes_get_task_ids(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript(V8_SCHEMA.read_text())
    with db:
        db.execute("INSERT INTO collections (id, name, name_key, code, attributes) VALUES (1, 'Vases', 'vases', 'VAS', ?)",
                   (json.dumps([{"name": "Reference", "type": "image"}]),))
    db.close()

    catalog = Catalog(root)
    catalog.initialize()
    attribute, = catalog.collections()[0]["attributes"]
    assert (attribute["name"], attribute["type"]) == ("Reference", "image")
    assert attribute["id"]
    catalog.initialize()
    assert catalog.collections()[0]["attributes"] == [attribute]
    assert (root / "catalog-before-v9.sqlite").is_file()


def test_collections_count_physical_and_digital_listings(shop, catalog):
    vases = shop.collection("Vases")
    pots = shop.collection("Pots", next(c["parent_id"] for c in catalog.collections() if c["id"] == vases))
    shop.import_model(vases, kind="both")
    shop.import_model(vases, kind="physical")
    shop.import_model(pots, kind="digital")
    rows = {row["name"]: row for row in catalog.collections()}
    assert (rows["Vases"]["physical"], rows["Vases"]["digital"]) == (2, 1)
    assert (rows["Pots"]["physical"], rows["Pots"]["digital"]) == (0, 1)
    assert (rows["Shop"]["physical"], rows["Shop"]["digital"]) == (0, 0)
