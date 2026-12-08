"""Step 4: the Update site prompt, its change log since the last confirmed update, and the v2 -> v3 migration."""

import sqlite3
from pathlib import Path

import pytest

from app.catalog import SCHEMA_VERSION, Catalog, CatalogError
from conftest import stl_bytes

V2_SCHEMA = Path(__file__).with_name("fixtures") / "schema-v2.sql"


def sales(catalog, listing_id, **values):
    fields = {"price": "", "stock": "", "etsy_url": "", "site_url": "", "variants": []}
    fields.update(values)
    catalog.save_sales(listing_id, fields["price"], fields["stock"], fields["etsy_url"], fields["site_url"], fields["variants"])


def site_task(catalog, listing_id):
    return next(task for task in catalog.get_listing(listing_id)["tasks"] if task["id"] == "site")


@pytest.fixture
def physical(shop, catalog):
    listing = shop.import_model(shop.collection("Modern Vase"), kind="physical")
    sales(catalog, listing, price="24", stock="3", etsy_url="https://www.etsy.com/listing/1/modern-vase-3",
          site_url="https://propagenza.example/vase-3")
    return listing


# --- first handoff -------------------------------------------------------------

def test_new_listing_has_an_open_add_to_site_task(catalog, physical):
    task = site_task(catalog, physical)
    assert (task["title"], task["done"], task["prompt"], task["pending"]) == ("Add to site", False, "site", None)


def test_first_prompt_adds_the_whole_item(shop, catalog, physical):
    cover = shop.photo(physical)["file"]
    result = catalog.site_prompt(physical)
    text = result["text"]
    assert result["changes"] == ["Not on the site yet"]
    assert text.startswith("Add “Modern Vase 3” to our shop website.")
    assert "Price: $24.00 USD" in text and "Quantity: 3" in text and "SKU: SM-001-P" in text
    assert "https://www.etsy.com/listing/1/modern-vase-3" in text and "https://propagenza.example/vase-3" in text
    assert f"1. {catalog.root / cover['storage_path']}" in text
    assert "Do not push or deploy" in text


def test_site_dir_is_named_when_set(catalog, physical, monkeypatch):
    monkeypatch.setenv("PROPAGENZA_SITE_DIR", "/Users/me/Propagenza/site")
    assert "local copy of our shop website at /Users/me/Propagenza/site" in catalog.site_prompt(physical)["text"]


def test_prompt_is_pending_until_confirmed(catalog, physical):
    update = catalog.site_prompt(physical)["update_id"]
    task = site_task(catalog, physical)
    assert task["done"] is False and task["pending"]["id"] == update and task["pending"]["current"] is True
    assert catalog.confirm_site_update(update) == {"confirmed": True, "up_to_date": True}
    task = site_task(catalog, physical)
    assert (task["title"], task["done"], task["pending"]) == ("Update site", True, None)
    assert catalog.site_prompt(physical) == {"status": "up to date"}


def test_repeated_prompts_reuse_one_pending_update(catalog, physical):
    first = catalog.site_prompt(physical)["update_id"]
    assert catalog.site_prompt(physical)["update_id"] == first
    messages = [event["message"] for event in catalog.get_listing(physical)["activity"]]
    assert messages.count("Made a site update prompt") == 1


# --- later handoffs ----------------------------------------------------------------

def confirmed(catalog, listing_id):
    catalog.confirm_site_update(catalog.site_prompt(listing_id)["update_id"])


def test_after_a_confirmed_update_only_the_price_change_is_asked_for(catalog, physical):
    confirmed(catalog, physical)
    sales(catalog, physical, price="28", stock="3", etsy_url="https://www.etsy.com/listing/1/modern-vase-3",
          site_url="https://propagenza.example/vase-3")
    task = site_task(catalog, physical)
    assert (task["title"], task["done"]) == ("Update site", False)
    result = catalog.site_prompt(physical)
    assert result["changes"] == ["Price: $24.00 → $28.00"]
    text = result["text"]
    assert text.startswith("Update “Modern Vase 3” on our shop website.")
    assert "Its page: https://propagenza.example/vase-3" in text
    assert "- Price: $24.00 → $28.00" in text
    assert "Quantity" not in text and "Etsy" not in text and "SKU" not in text


def test_photo_and_cover_changes_are_listed_with_paths(shop, catalog, physical):
    first = shop.photo(physical)["file"]
    confirmed(catalog, physical)
    second = shop.photo(physical)["file"]
    catalog.set_cover(physical, second["id"])
    result = catalog.site_prompt(physical)
    assert result["changes"] == ["1 new photo", "New main photo"]
    path = str(catalog.root / second["storage_path"])
    assert f"  - {path}" in result["text"] and f"Main photo is now: {path}" in result["text"]
    assert first["name"] not in result["text"]


def test_title_options_and_links_are_listed(catalog, physical):
    confirmed(catalog, physical)
    catalog.save_aliases(physical, "secret alias")
    sales(catalog, physical, price="24", stock="3", etsy_url="https://www.etsy.com/listing/2/modern-vase-three",
          site_url="https://propagenza.example/vase-3", variants=[{"name": "Red", "price": "26", "stock": "1"}])
    result = catalog.site_prompt(physical)
    assert result["changes"] == ["Title: “Modern Vase 3” → “Modern Vase Three”", "Options changed", "Etsy link changed"]
    assert "  - Red: $26.00, quantity 1" in result["text"]
    assert "secret alias" not in result["text"]


def test_aliases_and_a_new_stl_do_not_reopen_the_task(catalog, physical):
    confirmed(catalog, physical)
    catalog.save_aliases(physical, "vase three")
    import io
    catalog.replace_model(physical, io.BytesIO(stl_bytes("new")), "new.stl")
    assert site_task(catalog, physical)["done"] is True


def test_reverting_a_change_closes_the_task(catalog, physical):
    confirmed(catalog, physical)
    sales(catalog, physical, price="30")
    assert site_task(catalog, physical)["done"] is False
    sales(catalog, physical, price="24", stock="3", etsy_url="https://www.etsy.com/listing/1/modern-vase-3",
          site_url="https://propagenza.example/vase-3")
    assert site_task(catalog, physical)["done"] is True


def test_edits_after_the_prompt_stay_pending(catalog, physical):
    update = catalog.site_prompt(physical)["update_id"]
    sales(catalog, physical, price="30", stock="3", etsy_url="https://www.etsy.com/listing/1/modern-vase-3",
          site_url="https://propagenza.example/vase-3")
    assert site_task(catalog, physical)["pending"]["current"] is False
    assert catalog.confirm_site_update(update) == {"confirmed": True, "up_to_date": False}
    task = site_task(catalog, physical)
    assert (task["title"], task["done"], task["pending"]) == ("Update site", False, None)
    assert catalog.site_prompt(physical)["changes"] == ["Price: $24.00 → $30.00"]


def test_an_older_prompt_cannot_be_confirmed_over_a_newer_one(catalog, physical):
    old = catalog.site_prompt(physical)["update_id"]
    sales(catalog, physical, price="30")
    new = catalog.site_prompt(physical)["update_id"]
    assert new != old
    catalog.confirm_site_update(new)
    with pytest.raises(CatalogError) as error:
        catalog.confirm_site_update(old)
    assert error.value.status == 404  # superseded prompts are removed when a newer one is confirmed


def test_confirming_twice_is_harmless(catalog, physical):
    update = catalog.site_prompt(physical)["update_id"]
    catalog.confirm_site_update(update)
    catalog.confirm_site_update(update)
    messages = [event["message"] for event in catalog.get_listing(physical)["activity"]]
    assert messages.count("Marked the site update as done") == 1


def test_unknown_update_is_404(catalog):
    with pytest.raises(CatalogError) as error:
        catalog.confirm_site_update("missing")
    assert error.value.status == 404


def test_digital_listing_uses_print_photos_and_follows_them(shop, catalog):
    physical = shop.import_model(shop.collection("Vases"), kind="both", content=stl_bytes("pair"))
    digital = catalog.get_listing(physical)["counterpart"]["id"]
    photo = shop.photo(physical)["file"]
    result = catalog.site_prompt(digital)
    assert "Digital download" in result["text"] and str(catalog.root / photo["storage_path"]) in result["text"]
    catalog.confirm_site_update(result["update_id"])
    shop.photo(physical)
    assert site_task(catalog, digital)["done"] is False
    assert catalog.site_prompt(digital)["changes"] == ["1 new photo"]


def test_each_listing_has_its_own_site_state(shop, catalog):
    physical = shop.import_model(shop.collection("Vases"), kind="both", content=stl_bytes("own"))
    digital = catalog.get_listing(physical)["counterpart"]["id"]
    confirmed(catalog, physical)
    assert site_task(catalog, physical)["done"] is True
    assert site_task(catalog, digital)["title"] == "Add to site"


# --- migration ---------------------------------------------------------------------

def test_v2_catalog_is_backed_up_and_migrated(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(root / "catalog.sqlite")
    db.executescript("BEGIN;\n" + V2_SCHEMA.read_text() + "\nCOMMIT;")
    db.executescript("""
        PRAGMA journal_mode = WAL;
        INSERT INTO collections (id, name, name_key, highest_number) VALUES (1, 'Vases', 'vases', 1);
        INSERT INTO files (id, design_id, role, original_name, storage_path, size, sha256)
            VALUES ('f1', 'd1', 'model', 'v.stl', 'projects/models/v/Vases 1.stl', 1, 'x');
        INSERT INTO designs VALUES ('d1', 1, 1, 'Vases 1', 'f1', 'k', 's', 'l1');
        INSERT INTO listings (id, design_id, kind, title, price_cents) VALUES ('l1', 'd1', 'physical', 'Old Vase', 1200);
    """)
    db.close()
    catalog = Catalog(root)
    catalog.initialize()
    with catalog.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    backup = sqlite3.connect(root / "catalog-before-v3.sqlite")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 2
    backup.close()
    result = catalog.site_prompt("l1")
    assert "Price: $12.00 USD" in result["text"]
    catalog.initialize()
    assert site_task(catalog, "l1")["pending"]["id"] == result["update_id"]
