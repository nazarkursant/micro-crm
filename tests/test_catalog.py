"""Business rules in app/catalog.py, run against a temporary library."""

import os
from uuid import uuid4

import pytest

from app.catalog import Catalog, CatalogError
from conftest import photo_bytes, stl_bytes


def rows(catalog, sql, *args):
    with catalog.read() as db:
        return [dict(row) for row in db.execute(sql, args)]


def library_files(catalog):
    return sorted(
        path.relative_to(catalog.root).as_posix()
        for path in (catalog.root / "projects").rglob("*") if path.is_file()
    ) if (catalog.root / "projects").exists() else []


def assert_staging_empty(catalog):
    assert list(catalog.staging.iterdir()) == []


# --- STL import and collection numbering -------------------------------------------------------


def test_import_numbers_designs_and_names_the_file(shop, catalog):
    vases = shop.collection("Modern Vase")
    first = catalog.get_listing(shop.import_model(vases, original="draft_final.stl"))
    second = catalog.get_listing(shop.import_model(vases))

    assert (first["name"], first["number"]) == ("Modern Vase 1", 1)
    assert (second["name"], second["number"]) == ("Modern Vase 2", 2)
    assert first["model"]["name"] == "Modern Vase 1.stl"
    assert first["model"]["original_name"] == "draft_final.stl"
    assert first["model"]["storage_path"].startswith("projects/models/modern-vase-1-")
    assert (catalog.root / first["model"]["storage_path"]).read_bytes()[84:] == stl_bytes()[84:]
    assert catalog.collections()[0]["next_filename"] == "Modern Vase 3.stl"
    assert_staging_empty(catalog)


def test_numbering_is_per_collection(shop, catalog):
    vases, bowls = shop.collection("Vases"), shop.collection("Bowls")
    shop.import_model(vases)
    shop.import_model(vases)
    assert catalog.get_listing(shop.import_model(bowls))["name"] == "Bowls 1"


def test_expected_number_mismatch_is_409_and_saves_nothing(shop, catalog):
    vases = shop.collection()
    shop.import_model(vases)
    before = library_files(catalog)

    with pytest.raises(CatalogError) as error:
        shop.import_model(vases, expected=1)

    assert error.value.status == 409
    assert catalog.collections()[0]["highest_number"] == 1
    assert len(rows(catalog, "SELECT * FROM designs")) == 1
    assert library_files(catalog) == before
    assert_staging_empty(catalog)


def test_retry_with_same_import_key_returns_the_same_listing(shop, catalog):
    vases = shop.collection()
    key, content = str(uuid4()), stl_bytes("retry")
    first = shop.import_model(vases, content=content, key=key, expected=1)
    # The client retries with the number it previewed; the collection has moved on to 2 by now.
    again = shop.import_model(vases, content=content, key=key, expected=1)

    assert again == first
    assert catalog.collections()[0]["highest_number"] == 1
    assert len(rows(catalog, "SELECT * FROM files")) == 1
    assert len(library_files(catalog)) == 1
    assert_staging_empty(catalog)


@pytest.mark.parametrize("change", ["content", "kind", "original"])
def test_same_import_key_with_different_inputs_is_409(shop, catalog, change):
    vases = shop.collection()
    key = str(uuid4())
    shop.import_model(vases, content=stl_bytes("a"), key=key, kind="physical", original="a.stl")
    retry = {"content": stl_bytes("a"), "kind": "physical", "original": "a.stl"}
    retry[change] = {"content": stl_bytes("b"), "kind": "digital", "original": "b.stl"}[change]

    with pytest.raises(CatalogError) as error:
        shop.import_model(vases, key=key, expected=1, **retry)
    assert error.value.status == 409
    assert len(rows(catalog, "SELECT * FROM designs")) == 1


@pytest.mark.parametrize("original, content", [
    ("model.obj", stl_bytes()),
    ("model.stl", b"not an stl at all"),
    ("model.stl", stl_bytes()[:-10]),
])
def test_import_rejects_files_that_are_not_stl(shop, catalog, original, content):
    vases = shop.collection()
    with pytest.raises(CatalogError):
        shop.import_model(vases, original=original, content=content)
    assert catalog.collections()[0]["highest_number"] == 0
    assert library_files(catalog) == []
    assert_staging_empty(catalog)


def test_ascii_stl_is_accepted(shop, catalog):
    ascii_stl = b"solid t\n facet normal 0 0 1\n outer loop\n vertex 0 0 0\n vertex 1 0 0\n vertex 0 1 0\n endloop\n endfacet\nendsolid t\n"
    listing = shop.import_model(shop.collection(), content=ascii_stl)
    assert catalog.get_listing(listing)["model"]["size"] == len(ascii_stl)


def test_import_rejects_bad_kind_and_import_key(shop):
    vases = shop.collection()
    with pytest.raises(CatalogError):
        shop.import_model(vases, kind="poster")
    with pytest.raises(CatalogError):
        shop.import_model(vases, key="short")


# --- Physical / Digital / Both ------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["physical", "digital"])
def test_single_kind_import_creates_one_listing(shop, catalog, kind):
    listing = catalog.get_listing(shop.import_model(shop.collection(), kind=kind))
    assert listing["kind"] == kind
    assert listing["counterpart"] is None


def test_both_creates_a_linked_physical_and_digital_pair(shop, catalog):
    entry = catalog.get_listing(shop.import_model(shop.collection(), kind="both"))

    assert entry["kind"] == "physical"
    assert entry["counterpart"]["kind"] == "digital"
    digital = catalog.get_listing(entry["counterpart"]["id"])
    assert digital["counterpart"]["id"] == entry["id"]
    assert digital["design_id"] == entry["design_id"]
    assert digital["model"]["id"] == entry["model"]["id"]
    assert len(rows(catalog, "SELECT * FROM files")) == 1

    hits = catalog.search("", "", None)
    assert {(hit["kind"], hit["counterpart_id"]) for hit in hits} == {
        ("physical", digital["id"]), ("digital", entry["id"]),
    }


def test_counterpart_creates_the_missing_listing_once(shop, catalog):
    digital_id = shop.import_model(shop.collection(), kind="digital")

    physical_id = catalog.counterpart(digital_id)
    assert catalog.counterpart(digital_id) == physical_id
    assert catalog.counterpart(physical_id) == digital_id

    physical = catalog.get_listing(physical_id)
    assert physical["kind"] == "physical"
    assert physical["counterpart"] == {"id": digital_id, "kind": "digital"}
    assert len(rows(catalog, "SELECT * FROM listings")) == 2


def test_counterpart_of_unknown_listing_is_404(catalog):
    with pytest.raises(CatalogError) as error:
        catalog.counterpart("missing")
    assert error.value.status == 404


# --- Photos -------------------------------------------------------------------------------------


@pytest.fixture
def listing_id(shop):
    return shop.import_model(shop.collection("Modern Vase"), kind="physical")


def test_photo_is_saved_under_the_listing(shop, catalog, listing_id):
    result = shop.photo(listing_id, role="raw", content=photo_bytes("x"), original="IMG_0001.JPG")

    assert result["status"] == "saved"
    assert result["matches"] == []
    path = result["file"]["storage_path"]
    assert path == f"projects/physical-objects/modern-vase-1-{listing_id}/photos/raw/IMG_0001.JPG"
    assert (catalog.root / path).read_bytes() == photo_bytes("x")
    assert [photo["id"] for photo in catalog.get_listing(listing_id)["photos"]] == [result["file"]["id"]]
    assert_staging_empty(catalog)


def test_photo_uses_the_proposed_name_and_keeps_the_extension(shop, listing_id):
    result = shop.photo(listing_id, original="IMG_0001.jpg", proposed="Modern Vase 1 front.jpg")
    assert result["file"]["name"] == "Modern Vase 1 front.jpg"

    with pytest.raises(CatalogError):
        shop.photo(listing_id, original="IMG_0002.jpg", proposed="front.png")


def test_unsupported_photo_or_role_is_rejected(shop, listing_id):
    with pytest.raises(CatalogError):
        shop.photo(listing_id, original="notes.txt")
    with pytest.raises(CatalogError):
        shop.photo(listing_id, role="model")


def test_same_photo_twice_is_already_present(shop, catalog, listing_id):
    first = shop.photo(listing_id, content=photo_bytes("same"))
    again = shop.photo(listing_id, content=photo_bytes("same"))

    assert again["status"] == "already present"
    assert again["file"]["id"] == first["file"]["id"]
    assert len(catalog.get_listing(listing_id)["photos"]) == 1
    assert_staging_empty(catalog)


def test_renamed_duplicate_in_same_listing_is_already_present(shop, listing_id):
    first = shop.photo(listing_id, content=photo_bytes("same"), original="a.jpg")
    again = shop.photo(listing_id, content=photo_bytes("same"), original="copy of a.jpg", proposed="other.jpg")
    assert again["status"] == "already present"
    assert again["file"]["name"] == first["file"]["name"] == "a.jpg"


def test_same_name_different_content_gets_distinct_paths(shop, catalog, listing_id):
    first = shop.photo(listing_id, content=photo_bytes("one"), original="photo.jpg")
    second = shop.photo(listing_id, content=photo_bytes("two"), original="photo.jpg")
    third = shop.photo(listing_id, content=photo_bytes("three"), original="photo.jpg")

    assert [r["status"] for r in (first, second, third)] == ["saved"] * 3
    assert [r["file"]["name"] for r in (first, second, third)] == ["photo.jpg", "photo-2.jpg", "photo-3.jpg"]
    for result, label in zip((first, second, third), ("one", "two", "three")):
        assert (catalog.root / result["file"]["storage_path"]).read_bytes() == photo_bytes(label)


def test_existing_file_on_disk_without_a_row_is_never_overwritten(shop, catalog, listing_id):
    first = shop.photo(listing_id, content=photo_bytes("one"), original="photo.jpg")
    stray = catalog.root / first["file"]["storage_path"].replace("photo.jpg", "photo-2.jpg")
    stray.write_bytes(b"owner's own file")

    second = shop.photo(listing_id, content=photo_bytes("two"), original="photo.jpg")
    assert second["file"]["name"] == "photo-3.jpg"
    assert stray.read_bytes() == b"owner's own file"


def test_renamed_duplicate_elsewhere_is_saved_and_reported(shop, catalog, listing_id):
    other_id = shop.import_model(shop.collection("Bowls"), kind="physical")
    catalog.save_identity(other_id, "Ribbed bowl", "", "")
    shop.photo(other_id, role="ready", content=photo_bytes("shared"), original="bowl.jpg")

    result = shop.photo(listing_id, role="ready", content=photo_bytes("shared"), original="renamed.jpg")

    assert result["status"] == "saved"
    assert result["matches"] == [{
        "id": other_id, "title": "Ribbed bowl", "kind": "physical", "role": "ready", "name": "bowl.jpg",
    }]


def test_same_listing_other_role_is_saved_and_reported(shop, listing_id):
    shop.photo(listing_id, role="raw", content=photo_bytes("shared"), original="raw.jpg")
    result = shop.photo(listing_id, role="ready", content=photo_bytes("shared"), original="ready.jpg")
    assert result["status"] == "saved"
    assert [(m["id"], m["role"], m["name"]) for m in result["matches"]] == [(listing_id, "raw", "raw.jpg")]


def test_duplicate_check_rehashes_the_file_on_disk(shop, catalog, listing_id):
    first = shop.photo(listing_id, content=photo_bytes("orig"))
    (catalog.root / first["file"]["storage_path"]).write_bytes(b"edited in place")

    again = shop.photo(listing_id, content=photo_bytes("orig"))
    assert again["status"] == "saved"
    assert again["file"]["id"] != first["file"]["id"]


def test_photo_on_unknown_listing_is_404_and_leaves_nothing(shop, catalog):
    with pytest.raises(CatalogError) as error:
        shop.photo("missing")
    assert error.value.status == 404
    assert_staging_empty(catalog)


def test_reconcile_removes_an_orphaned_link_after_a_crash(catalog):
    """A copy linked into place whose catalog row never committed is removed on startup."""
    staged = catalog.staging / "abc.part"
    staged.write_bytes(b"data")
    destination = catalog.root / "projects" / "orphan.jpg"
    destination.parent.mkdir(parents=True)
    os.link(staged, destination)
    staged.with_suffix(".json").write_text('"projects/orphan.jpg"')

    Catalog(catalog.root).initialize()
    assert not destination.exists()
    assert_staging_empty(catalog)


# --- Cover --------------------------------------------------------------------------------------


def test_cover_accepts_a_ready_photo_of_a_physical_listing(shop, catalog, listing_id):
    ready = shop.photo(listing_id, role="ready")["file"]["id"]
    catalog.set_cover(listing_id, ready)
    assert catalog.get_listing(listing_id)["cover_id"] == ready

    catalog.set_cover(listing_id, None)
    assert catalog.get_listing(listing_id)["cover_id"] is None


def test_cover_rejects_raw_photos(shop, catalog, listing_id):
    raw = shop.photo(listing_id, role="raw")["file"]["id"]
    with pytest.raises(CatalogError):
        catalog.set_cover(listing_id, raw)
    assert catalog.get_listing(listing_id)["cover_id"] is None


def test_cover_rejects_another_listings_photo(shop, catalog, listing_id):
    other_id = shop.import_model(shop.collection("Bowls"), kind="physical")
    foreign = shop.photo(other_id, role="ready")["file"]["id"]
    with pytest.raises(CatalogError):
        catalog.set_cover(listing_id, foreign)


def test_digital_listing_takes_no_cover(shop, catalog):
    digital_id = shop.import_model(shop.collection(), kind="digital")
    ready = shop.photo(digital_id, role="ready")["file"]["id"]
    with pytest.raises(CatalogError):
        catalog.set_cover(digital_id, ready)
    assert catalog.get_listing(digital_id)["cover_id"] is None


def test_cover_change_is_logged(shop, catalog, listing_id):
    ready = shop.photo(listing_id, role="ready")["file"]["id"]
    catalog.set_cover(listing_id, ready)
    catalog.set_cover(listing_id, ready)
    messages = [event["message"] for event in catalog.get_listing(listing_id)["activity"]]
    assert messages.count("Selected cover") == 1


# --- Search -------------------------------------------------------------------------------------


@pytest.fixture
def vases(shop, catalog):
    """Modern Vase 1..31, physical, with plain original filenames."""
    collection = shop.collection("Modern Vase")
    ids = {}
    for number in range(1, 32):
        listing = shop.import_model(collection, original=f"upload-{chr(96 + number % 26 + 1)}.stl")
        ids[number] = listing
    return ids


def names(hits):
    return [hit["name"] for hit in hits]


def test_search_number_is_not_a_prefix(catalog, vases):
    assert names(catalog.search("modern vase 3", "", None)) == ["Modern Vase 3"]
    assert names(catalog.search("Modern Vase 31", "", None)) == ["Modern Vase 31"]
    assert names(catalog.search("vase 3", "", None)) == ["Modern Vase 3"]


def test_search_tokens_in_any_order(catalog, vases):
    assert names(catalog.search("3 vase", "", None)) == ["Modern Vase 3"]


def test_search_is_case_and_space_insensitive(catalog, vases):
    assert names(catalog.search("  MODERN   vase 12 ", "", None)) == ["Modern Vase 12"]


def test_search_ranks_exact_title_then_exact_field_then_phrase_then_tokens(shop, catalog):
    collection = shop.collection("Lamp")
    phrase, tokens, field, title = (shop.import_model(collection) for _ in range(4))
    catalog.save_identity(title, "Moon lamp", "", "")
    catalog.save_identity(field, "", "", "night light, moon lamp")
    catalog.save_identity(phrase, "Big moon lamp shade", "", "")
    catalog.save_identity(tokens, "Lamp shaped like the moon", "", "")
    shop.import_model(collection)  # Lamp 5 has no "moon" and must not appear.

    assert [hit["id"] for hit in catalog.search("moon lamp", "", None)] == [title, field, phrase, tokens]


def test_search_covers_sku_aliases_and_original_filename(shop, catalog):
    listing = shop.import_model(shop.collection("Pots"), original="spiral_planter_v2.stl")
    catalog.save_identity(listing, "", "PG-0042", "succulent pot\nmini planter")
    for query in ("pg-0042", "succulent pot", "mini planter", "spiral_planter_v2.stl", "spiral planter"):
        assert [hit["id"] for hit in catalog.search(query, "", None)] == [listing], query


def test_search_filters_by_kind_and_collection_branch(shop, catalog):
    home = shop.collection("Home")
    vases = shop.collection("Vases", parent_id=home)
    toys = shop.collection("Toys")
    nested = shop.import_model(vases, kind="both")
    toy = shop.import_model(toys, kind="digital")

    assert {hit["kind"] for hit in catalog.search("", "digital", None)} == {"digital"}
    assert len(catalog.search("", "physical", None)) == 1
    assert [hit["name"] for hit in catalog.search("", "", home)] == ["Vases 1", "Vases 1"]
    assert [hit["id"] for hit in catalog.search("", "", toys)] == [toy]
    assert nested in [hit["id"] for hit in catalog.search("", "physical", vases)]


def test_nested_collection_parent_must_be_top_level(shop, catalog):
    home = shop.collection("Home")
    vases = shop.collection("Vases", parent_id=home)
    with pytest.raises(CatalogError):
        shop.collection("Tall", parent_id=vases)
    assert shop.collection("home") == home


def test_reconcile_keeps_a_committed_copy_and_clears_leftovers(shop, catalog, listing_id):
    saved = shop.photo(listing_id, content=photo_bytes("kept"))["file"]["storage_path"]
    # Simulate a crash after commit but before the staging cleanup.
    staged = catalog.staging / "def.part"
    os.link(catalog.root / saved, staged)
    staged.with_suffix(".json").write_text(f'"{saved}"')
    (catalog.staging / "lonely.json").write_text('"projects/x.jpg"')

    Catalog(catalog.root).initialize()
    assert (catalog.root / saved).read_bytes() == photo_bytes("kept")
    assert_staging_empty(catalog)


def test_journal_pointing_outside_the_library_is_ignored(catalog, tmp_path):
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"keep me")
    staged = catalog.staging / "ghi.part"
    os.link(outside, staged)
    staged.with_suffix(".json").write_text(f'"{outside}"')

    Catalog(catalog.root).initialize()
    assert outside.read_bytes() == b"keep me"
    assert_staging_empty(catalog)


def test_names_differing_only_in_case_get_distinct_paths(shop, catalog, listing_id):
    """macOS volumes are usually case-insensitive: Photo.jpg and photo.jpg are the same file."""
    first = shop.photo(listing_id, content=photo_bytes("upper"), original="Photo.jpg")
    second = shop.photo(listing_id, content=photo_bytes("lower"), original="photo.jpg")
    assert first["file"]["storage_path"].casefold() != second["file"]["storage_path"].casefold()
    assert (catalog.root / first["file"]["storage_path"]).read_bytes() == photo_bytes("upper")
    assert (catalog.root / second["file"]["storage_path"]).read_bytes() == photo_bytes("lower")


def test_concurrent_imports_for_the_same_number_save_exactly_one(shop, catalog):
    import threading

    collection = shop.collection()
    results = []

    def attempt():
        try:
            results.append(shop.import_model(collection, expected=1))
        except CatalogError as error:
            results.append(error.status)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results, key=str).count(409) == 3
    assert catalog.collections()[0]["highest_number"] == 1
    assert len(library_files(catalog)) == 1
    assert_staging_empty(catalog)
