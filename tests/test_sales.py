"""Step 3: price, stock, options, store links, the Etsy to-do and its prompt, and the v1 -> v2 migration."""

import sqlite3
from pathlib import Path

import pytest

from app.catalog import SCHEMA_VERSION, Catalog, CatalogError, parse_price, parse_stock
from conftest import photo_bytes, stl_bytes

V1_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v1.sql"


def sales(catalog, listing_id, **values):
    fields = {"price": "", "stock": "", "etsy_url": "", "site_url": "", "variants": []}
    fields.update(values)
    catalog.save_sales(listing_id, fields["price"], fields["stock"], fields["etsy_url"], fields["site_url"], fields["variants"])
    return catalog.get_listing(listing_id)


@pytest.fixture
def physical(shop):
    return shop.import_model(shop.collection("Modern Vase"), kind="physical")


@pytest.fixture
def pair(shop, catalog):
    physical = shop.import_model(shop.collection("Vases"), kind="both", content=stl_bytes("pair"))
    return physical, catalog.get_listing(physical)["counterpart"]["id"]


# --- parsing ---------------------------------------------------------------

@pytest.mark.parametrize("typed, cents", [
    ("", None), ("  ", None), (None, None), ("24", 2400), ("24.5", 2450), ("$24.50", 2450),
    ("1,200.00", 120000), ("0", 0), ("0.99", 99), ("1000000", 100_000_000),
])
def test_price_parsing(typed, cents):
    assert parse_price(typed) == cents


@pytest.mark.parametrize("typed", ["-1", "24.999", "abc", "1e3x", "NaN", "Infinity", "1000000.01"])
def test_price_rejects_bad_values(typed):
    with pytest.raises(CatalogError):
        parse_price(typed)


@pytest.mark.parametrize("typed, count", [("", None), (" 7 ", 7), ("0", 0), ("1000000", 1_000_000)])
def test_stock_parsing(typed, count):
    assert parse_stock(typed) == count


@pytest.mark.parametrize("typed", ["-1", "2.5", "lots", "1000001"])
def test_stock_rejects_bad_values(typed):
    with pytest.raises(CatalogError):
        parse_stock(typed)


# --- saving ------------------------------------------------------------------

def test_new_listing_has_empty_sales_and_an_open_etsy_task(catalog, physical):
    item = catalog.get_listing(physical)
    assert (item["price_cents"], item["stock"], item["etsy_url"], item["site_url"]) == (None, None, "", "")
    assert item["variants"] == []
    tasks = {task["id"]: task for task in item["tasks"]}
    assert tasks["etsy"] == {"id": "etsy", "title": "Create Etsy listing", "done": False, "prompt": "etsy"}
    assert tasks["photos"] == {"id": "photos", "title": "Add photos", "done": False, "prompt": None}


def test_saving_the_etsy_link_closes_the_task_and_logs_it(catalog, physical):
    item = sales(catalog, physical, price="24", stock="3", etsy_url="https://www.etsy.com/listing/123/vase",
                 site_url="https://propagenza.example/vase")
    assert item["price_cents"] == 2400 and item["stock"] == 3
    assert next(task for task in item["tasks"] if task["id"] == "etsy")["done"] is True
    assert item["title"] == "Vase"
    messages = [event["message"] for event in item["activity"]]
    assert {"Set price to $24.00", "Set stock to 3", "Saved the Etsy link", "Saved the site page link",
            "Title from the Etsy link: Vase"} <= set(messages)


def test_saving_the_same_values_logs_nothing(catalog, physical):
    sales(catalog, physical, price="24", variants=[{"name": "Red", "price": "26", "stock": "1"}])
    before = len(catalog.get_listing(physical)["activity"])
    item = sales(catalog, physical, price="24.00", variants=[{"name": " Red ", "price": "26.00", "stock": "1"}])
    assert len(item["activity"]) == before


def test_clearing_fields_reopens_the_task(catalog, physical):
    sales(catalog, physical, price="5", stock="1", etsy_url="https://etsy.me/abc")
    item = sales(catalog, physical)
    assert (item["price_cents"], item["stock"], item["etsy_url"]) == (None, None, "")
    assert item["tasks"][0]["done"] is False
    assert "Removed the Etsy link" in [event["message"] for event in item["activity"]]


def test_options_keep_their_order_and_replace_the_old_list(catalog, physical):
    sales(catalog, physical, variants=[{"name": "Small", "price": "10"}, {"name": "Large", "price": "20", "stock": "2"}])
    item = sales(catalog, physical, variants=[
        {"name": "Large", "price": "21", "stock": "2"}, {"name": "Small", "price": "", "stock": ""},
        {"name": "Medium", "price": "15", "stock": "0"},
    ])
    assert [(v["name"], v["price_cents"], v["stock"]) for v in item["variants"]] == [
        ("Large", 2100, 2), ("Small", None, None), ("Medium", 1500, 0),
    ]
    assert sales(catalog, physical)["variants"] == []


@pytest.mark.parametrize("variants, fragment", [
    ([{"name": ""}], "Name option 1"),
    ([{"name": "Red"}, {"name": "red"}], "listed twice"),
    ([{"name": "Red", "price": "x"}], "price for Red"),
    ([{"name": "Red", "stock": "-2"}], "stock for Red"),
    ([{"name": f"Option {n}"} for n in range(51)], "up to 50"),
])
def test_bad_options_are_rejected_and_nothing_is_saved(catalog, physical, variants, fragment):
    with pytest.raises(CatalogError, match=fragment):
        sales(catalog, physical, price="9", variants=variants)
    assert catalog.get_listing(physical)["price_cents"] is None


@pytest.mark.parametrize("field, value", [
    ("etsy_url", "https://example.com/listing/1"),
    ("etsy_url", "https://notetsy.com/listing/1"),
    ("etsy_url", "etsy.com/listing/1"),
    ("site_url", "javascript:alert(1)"),
    ("site_url", "ftp://example.com/x"),
    ("site_url", "https://" + "a" * 2000 + ".com"),
])
def test_bad_links_are_rejected(catalog, physical, field, value):
    with pytest.raises(CatalogError):
        sales(catalog, physical, **{field: value})


@pytest.mark.parametrize("value", [
    "https://www.etsy.com/listing/1/x", "https://etsy.com/your/shops/me/listing-editor/edit/1", "https://etsy.me/3abc",
])
def test_etsy_links_from_etsy_hosts_are_accepted(catalog, physical, value):
    assert sales(catalog, physical, etsy_url=value)["etsy_url"] == value


def test_each_listing_of_a_pair_keeps_its_own_sales(catalog, pair):
    physical, digital = pair
    sales(catalog, physical, price="30", etsy_url="https://www.etsy.com/listing/1/a")
    item = catalog.get_listing(digital)
    assert item["price_cents"] is None and item["tasks"][0]["done"] is False


def test_unknown_listing_is_404(catalog, physical):
    with pytest.raises(CatalogError) as error:
        sales(catalog, "missing")
    assert error.value.status == 404


# --- prompt ------------------------------------------------------------------

def test_physical_prompt_lists_cover_first_and_exact_paths(shop, catalog, physical):
    first = shop.photo(physical, content=photo_bytes("a"), original="a.jpg")["file"]
    second = shop.photo(physical, content=photo_bytes("b"), original="b.jpg")["file"]
    shop.photo(physical, role="raw", content=photo_bytes("raw"), original="raw.jpg")
    catalog.set_cover(physical, second["id"])
    sales(catalog, physical, price="24", stock="4", variants=[{"name": "Red", "price": "26", "stock": "1"}],
          etsy_url="https://www.etsy.com/listing/7/ribbed-vase")

    text = catalog.etsy_prompt(physical)["text"]
    root = str(catalog.root)
    assert "etsy-stl-listings" in text and "“Ribbed Vase”" in text
    assert "Physical product" in text and "Price: $24.00 USD" in text and "Quantity: 4" in text and "SKU: SM-001-P" in text
    assert "- Red: $26.00, quantity 1" in text
    lines = text.splitlines()
    photo_lines = [line for line in lines if line.strip().startswith(("1.", "2."))]
    assert photo_lines[0].endswith(second["storage_path"]) and photo_lines[1].endswith(first["storage_path"])
    assert all(root in line for line in photo_lines)
    assert "raw.jpg" not in text
    assert "Do not publish" in text and "return the Etsy listing link" in text


def test_digital_prompt_uses_print_photos_from_the_physical_listing(shop, catalog, pair):
    physical, digital = pair
    shop.photo(physical, content=photo_bytes("print"), original="print.jpg")
    text = catalog.etsy_prompt(digital)["text"]
    assert "Digital download" in text and "buyer ZIP" in text
    assert "Photos of a finished print" in text and "print.jpg" in text
    assert "not set yet" in text
    assert "no finished photos" not in text


def test_prompt_without_photos_says_to_stop(catalog, physical):
    assert "no finished photos in the Library yet" in catalog.etsy_prompt(physical)["text"]


def test_generating_a_prompt_changes_nothing(catalog, physical):
    before = catalog.get_listing(physical)
    catalog.etsy_prompt(physical)
    assert catalog.get_listing(physical) == before


# --- migration ---------------------------------------------------------------

def make_v1_library(root):
    """A v1 catalog with one design and listing, written with the committed v1 schema."""
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V1_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA journal_mode = WAL;
        INSERT INTO collections (id, name, name_key, highest_number) VALUES (1, 'Vases', 'vases', 1);
        INSERT INTO files (id, design_id, role, original_name, storage_path, size, sha256)
            VALUES ('f1', 'd1', 'model', 'v.stl', 'projects/models/v/Vases 1.stl', 1, 'x');
        INSERT INTO designs VALUES ('d1', 1, 1, 'Vases 1', 'f1', 'k', 's', 'l1');
        INSERT INTO listings (id, design_id, kind, title) VALUES ('l1', 'd1', 'physical', 'Old Vase');
    """)
    db.close()


def test_v1_catalog_is_backed_up_and_migrated(tmp_path):
    root = tmp_path / "old"
    make_v1_library(root)
    catalog = Catalog(root)
    catalog.initialize()

    with catalog.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        row = dict(db.execute("SELECT * FROM listings WHERE id = 'l1'").fetchone())
    assert row["title"] == "Old Vase" and row["price_cents"] is None and row["etsy_url"] == ""

    backup = sqlite3.connect(root / "catalog-before-v2.sqlite")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 1
    assert backup.execute("SELECT title FROM listings").fetchone()[0] == "Old Vase"
    backup.close()

    catalog.save_sales("l1", "12", "", "", "", [{"name": "Blue", "price": "", "stock": "2"}])
    catalog.initialize()  # a second start leaves a migrated catalog alone
    with catalog.read() as db:
        assert db.execute("SELECT name FROM variants").fetchone()[0] == "Blue"


def test_failed_migration_leaves_the_catalog_on_v1(tmp_path, monkeypatch):
    root = tmp_path / "old"
    make_v1_library(root)
    monkeypatch.setattr("app.catalog.MIGRATE_1_TO_2", "ALTER TABLE listings ADD COLUMN price_cents INTEGER;\nTHIS IS NOT SQL;")
    with pytest.raises(sqlite3.Error):
        Catalog(root).initialize()
    db = sqlite3.connect(root / "catalog.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "price_cents" not in [column[1] for column in db.execute("PRAGMA table_info(listings)")]
    db.close()


def test_newer_catalog_is_refused(tmp_path):
    root = tmp_path / "future"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    db.close()
    with pytest.raises(RuntimeError, match="newer version"):
        Catalog(root).initialize()
