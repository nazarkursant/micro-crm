"""HTTP layer: the request guard and the JSON error contract, against a temporary library."""

import shutil

import pytest
from fastapi.testclient import TestClient

from app.server import SITE_EXPORTER, create_app
from conftest import photo_bytes, stl_bytes

PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
LIBRARY = {"X-Propagenza-Request": "library"}


@pytest.fixture
def client(library):
    with TestClient(create_app(library, PORT), base_url=BASE) as client:
        yield client


def new_collection(client, name="Vases", top=False):
    """Items live only in sub-collections, so by default this makes one inside a top-level "Shop"."""
    parent = None
    if not top:
        shop = client.post("/api/collections", json={"name": "Shop"}, headers=LIBRARY)
        assert shop.status_code == 200, shop.text
        parent = shop.json()["id"]
    response = client.post("/api/collections", json={"name": name, "parent_id": parent}, headers=LIBRARY)
    assert response.status_code == 200, response.text
    return response.json()["id"]


def upload_model(client, collection_id, key="a" * 32, expected=1, content=None, kind="both"):
    return client.post(
        "/api/import", headers=LIBRARY,
        data={"collection_id": collection_id, "kind": kind, "import_key": key, "expected_number": expected},
        files={"file": ("vase.stl", content or stl_bytes(key), "model/stl")},
    )


def test_health_and_reads_need_no_header(client):
    assert client.get("/api/health").json()["app"] == "propagenza-library"
    assert client.get("/api/collections").json() == []


def test_site_preview_remembers_and_changes_folder(client, library, tmp_path, monkeypatch):
    first = tmp_path / "First site"
    second = tmp_path / "Second site"
    for folder in (first, second):
        folder.mkdir()
        (folder / "index.html").write_text(folder.name, encoding="utf-8")

    choices = iter([str(first), "", str(tmp_path), str(second)])
    monkeypatch.setattr("app.site_preview.choose_folder", lambda start: next(choices))
    settings = "/api/site-preview"
    picker = settings + "/folder"

    assert client.get(settings).json() == {"path": None, "available": False}
    assert client.get("/site-preview").status_code == 404
    assert client.post(picker).status_code == 403
    assert client.post(picker, headers=LIBRARY).json()["path"] == str(first)
    assert (library / "site-preview.json").is_file()
    assert client.post(picker, headers=LIBRARY).json()["cancelled"] is True
    assert client.post(picker, headers=LIBRARY).status_code == 400
    assert client.get(settings).json() == {"path": str(first), "available": True}
    assert client.post(picker, headers=LIBRARY).json()["path"] == str(second)

    restarted = TestClient(create_app(library, PORT), base_url=BASE)
    assert restarted.get(settings).json() == {"path": str(second), "available": True}
    (second / "index.html").unlink()
    assert restarted.get(settings).json() == {"path": str(second), "available": False}


def test_change_without_request_header_is_403(client):
    response = client.post("/api/collections", json={"name": "Vases"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Send changes from the local Library."}
    assert client.get("/api/collections").json() == []


@pytest.mark.parametrize("header", ["", "yes", "Library"])
def test_wrong_request_header_value_is_403(client, header):
    response = client.post("/api/collections", json={"name": "Vases"}, headers={"X-Propagenza-Request": header})
    assert response.status_code == 403


def test_put_without_header_is_403(client):
    response = client.put("/api/listings/x/identity", json={"aliases": ""})
    assert response.status_code == 403


@pytest.mark.parametrize("origin, status", [
    (BASE, 200), (f"http://localhost:{PORT}", 200), ("http://evil.example", 403), ("null", 403),
    (f"http://127.0.0.1:{PORT + 1}", 403),
])
def test_origin_must_be_the_library(client, origin, status):
    response = client.post("/api/collections", json={"name": "Vases"}, headers={**LIBRARY, "Origin": origin})
    assert response.status_code == status


@pytest.mark.parametrize("host", ["evil.example", f"127.0.0.1:{PORT + 1}", "127.0.0.1"])
def test_foreign_host_is_403_even_for_reads(client, host):
    response = client.get("/api/collections", headers={"Host": host})
    assert response.status_code == 403
    assert response.json() == {"detail": "Use the local Library address."}


def test_oversized_upload_is_refused_up_front(client):
    response = client.post("/api/import", headers={**LIBRARY, "Content-Length": str(600 * 1024 * 1024)}, content=b"")
    assert response.status_code == 413


def test_import_photo_and_cover_over_http(client):
    collection = new_collection(client)
    response = upload_model(client, collection)
    assert response.status_code == 200, response.text
    listing = client.get(f"/api/listings/{response.json()['id']}").json()
    assert listing["kind"] == "physical" and listing["counterpart"]["kind"] == "digital"

    photo = client.post(
        f"/api/listings/{listing['id']}/photos", headers=LIBRARY,
        data={"role": "ready", "name": ""}, files={"file": ("p.jpg", photo_bytes("p"), "image/jpeg")},
    ).json()
    assert photo["status"] == "saved"
    cover = client.put(f"/api/listings/{listing['id']}/cover", json={"file_id": photo["file"]["id"]}, headers=LIBRARY)
    assert cover.status_code == 200

    content = client.get(f"/api/files/{photo['file']['id']}/content")
    assert content.content == photo_bytes("p")
    assert content.headers["content-type"] == "image/jpeg"
    assert content.headers["cache-control"] == "no-store"


def test_catalog_errors_become_json_detail(client):
    collection = new_collection(client)
    assert upload_model(client, collection).status_code == 200

    mismatch = upload_model(client, collection, key="b" * 32, expected=1)
    assert mismatch.status_code == 409
    assert "collection number changed" in mismatch.json()["detail"]

    retry = upload_model(client, collection, key="a" * 32, expected=1)
    assert retry.status_code == 200

    missing = client.get("/api/listings/nope")
    assert missing.status_code == 404 and "detail" in missing.json()


def test_unknown_file_action_is_404(client):
    collection = new_collection(client)
    listing = client.get(f"/api/listings/{upload_model(client, collection).json()['id']}").json()
    response = client.post(f"/api/files/{listing['model']['id']}/delete", headers=LIBRARY)
    assert response.status_code == 404


def test_second_server_cannot_open_the_same_library(client, library):
    with pytest.raises(RuntimeError, match="already open"):
        with TestClient(create_app(library, PORT + 1), base_url=f"http://127.0.0.1:{PORT + 1}"):
            pass


def test_replace_model_over_http(client, trash):
    collection = new_collection(client)
    listing_id = upload_model(client, collection).json()["id"]
    url = f"/api/listings/{listing_id}/model"
    new = {"file": ("vase_v2.stl", stl_bytes("v2"), "model/stl")}

    assert client.post(url, files=new).status_code == 403
    response = client.post(url, files=new, headers=LIBRARY)
    assert response.json() == {"status": "replaced"}
    model = client.get(f"/api/listings/{listing_id}").json()["model"]
    assert client.get(f"/api/files/{model['id']}/content").content == stl_bytes("v2")
    assert len(list(trash.iterdir())) == 1

    bad = client.post(url, files={"file": ("x.stl", b"nope", "model/stl")}, headers=LIBRARY)
    assert bad.status_code == 400 and "STL" in bad.json()["detail"]


def test_sales_round_trip_and_etsy_prompt(client):
    listing = upload_model(client, new_collection(client), kind="physical").json()["id"]
    body = {"price": "24.00", "stock": "3", "etsy_url": "https://www.etsy.com/listing/9/v", "site_url": "",
            "variants": [{"name": "Red", "price": "26", "stock": "1"}]}
    assert client.put(f"/api/listings/{listing}/sales", json=body).status_code == 403
    response = client.put(f"/api/listings/{listing}/sales", json=body, headers=LIBRARY)
    assert response.status_code == 200, response.text
    item = client.get(f"/api/listings/{listing}").json()
    assert item["price_cents"] == 2400 and item["variants"][0]["name"] == "Red"
    assert next(task for task in item["tasks"] if task["id"] == "etsy")["done"] and item["title"] == "V"
    prompt = client.get(f"/api/listings/{listing}/prompt/etsy").json()["text"]
    assert "etsy-stl-listings" in prompt and "$24.00" in prompt


def test_bad_sales_value_is_a_plain_400(client):
    listing = upload_model(client, new_collection(client), kind="physical").json()["id"]
    response = client.put(f"/api/listings/{listing}/sales", json={"price": "cheap"}, headers=LIBRARY)
    assert response.status_code == 400
    assert response.json()["detail"] == "Enter the price in dollars, such as 24.00."


def test_site_prompt_and_confirm_round_trip(client):
    listing = upload_model(client, new_collection(client), kind="physical").json()["id"]
    url = f"/api/listings/{listing}/prompt/site"
    assert client.post(url).status_code == 403
    result = client.post(url, headers=LIBRARY).json()
    assert result["changes"] == ["Not on the site yet"] and result["text"].startswith("Add “Vases 1”")
    confirm = f"/api/site-updates/{result['update_id']}/confirm"
    assert client.post(confirm).status_code == 403
    assert client.post(confirm, headers=LIBRARY).json() == {"confirmed": True, "up_to_date": True}
    assert client.post(url, headers=LIBRARY).json() == {"status": "up to date"}
    missing = client.post("/api/site-updates/nope/confirm", headers=LIBRARY)
    assert missing.status_code == 404 and "Make a new prompt" in missing.json()["detail"]


@pytest.mark.skipif(not SITE_EXPORTER.is_file(), reason="Requires the sibling Propagenza website checkout")
def test_build_site_page_writes_only_selected_listing_and_prepares_links(client, tmp_path, monkeypatch):
    site = tmp_path / "Website source"
    scripts = site / "scripts"
    scripts.mkdir(parents=True)
    for name in ("catalog.json", "shop-page.html", "build.mjs"):
        shutil.copyfile(SITE_EXPORTER.with_name(name), scripts / name)
    (site / "index.html").write_text("Site home")
    collection = site / "shop" / "digital" / "shop" / "vases" / "index.html"
    collection.parent.mkdir(parents=True)
    collection.write_text("Existing collection links")
    sitemap = site / "shop" / "sitemap.xml"
    sitemap.write_text("Existing sitemap")

    physical_id = upload_model(client, new_collection(client)).json()["id"]
    physical = client.get(f"/api/listings/{physical_id}").json()
    digital_id = physical["counterpart"]["id"]
    product_url = f"/shop/{physical['counterpart']['sku'].lower()}/"
    photos_url = f"/api/listings/{physical_id}/photos"
    for role in ("raw", "ready"):
        photo = client.post(photos_url, headers=LIBRARY, data={"role": role},
                            files={"file": (f"{role}.jpg", photo_bytes(role), "image/jpeg")})
        assert photo.status_code == 200, photo.text

    endpoint = f"/api/listings/{digital_id}/build-site-page"
    assert client.post(endpoint).status_code == 403
    assert client.post(endpoint, headers=LIBRARY).status_code == 400
    monkeypatch.setattr("app.site_preview.choose_folder", lambda start: str(site))
    assert client.post("/api/site-preview/folder", headers=LIBRARY).status_code == 200
    response = client.post(endpoint, headers=LIBRARY)
    assert response.status_code == 200, response.text
    result = response.json()
    target = site / product_url.strip("/") / "index.html"
    assert result["file"] == str(target)
    assert "Digital Downloads" in result["text"] and str(collection) in result["text"]
    assert "Prepared product card" in result["text"] and product_url in result["text"]
    assert "STL download" in target.read_text()
    assert "See the finished piece" not in target.read_text()
    assert [file.read_bytes() for file in (site / "shop" / "images").iterdir()] == [photo_bytes("ready")]
    assert collection.read_text() == "Existing collection links" and sitemap.read_text() == "Existing sitemap"
    assert not (site / "shop" / physical["sku"].lower()).exists()
    monkeypatch.setattr("app.site_preview.SitePreview.url", lambda self: "http://127.0.0.1:8766/")
    preview = client.get(result["preview_url"], follow_redirects=False)
    assert preview.status_code == 307 and preview.headers["location"].endswith(product_url)

    assert client.post(endpoint, headers=LIBRARY).json()["update_id"] == result["update_id"]
    assert client.post(f"/api/site-updates/{result['update_id']}/confirm", headers=LIBRARY).json()["up_to_date"]
    target.write_text("An existing hand-authored page")
    assert client.post(endpoint, headers=LIBRARY).status_code == 502
    assert target.read_text() == "An existing hand-authored page"


def test_delete_routes_need_the_library_header(client):
    collection = new_collection(client)
    physical = upload_model(client, collection).json()["id"]
    item = client.get(f"/api/listings/{physical}").json()
    digital = item["counterpart"]["id"]
    photo = client.post(
        f"/api/listings/{physical}/photos", headers=LIBRARY, data={"role": "ready"},
        files={"file": ("p.jpg", b"\xff\xd8photo\xff\xd9", "image/jpeg")},
    ).json()["file"]
    for path in (f"/api/files/{photo['id']}", f"/api/listings/{digital}", f"/api/listings/{physical}/design",
                 f"/api/collections/{collection}"):
        assert client.delete(path).status_code == 403, path
    assert client.delete(f"/api/files/{photo['id']}", headers=LIBRARY).json() == {"deleted": True}
    assert client.delete(f"/api/listings/{digital}", headers=LIBRARY).json() == {"deleted": True}
    only = client.delete(f"/api/listings/{physical}", headers=LIBRARY)
    assert only.status_code == 409 and "whole design" in only.json()["detail"]
    busy = client.delete(f"/api/collections/{collection}", headers=LIBRARY)
    assert busy.status_code == 409
    assert client.delete(f"/api/listings/{physical}/design", headers=LIBRARY).json() == {"deleted": True}
    assert client.delete(f"/api/collections/{collection}", headers=LIBRARY).json() == {"deleted": True}
    assert [row["name"] for row in client.get("/api/collections").json()] == ["Shop"]


def test_edit_collection_route(client):
    home = new_collection(client, "Home", top=True)
    typo = new_collection(client, "Vasse")
    response = client.put(f"/api/collections/{typo}", json={"name": "Vases", "parent_id": home}, headers=LIBRARY)
    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["parent_id"], response.json()["code"]) == ("Vases", home, "HV")
    refused = client.put(f"/api/collections/{home}", json={"name": "Home", "parent_id": home}, headers=LIBRARY)
    assert refused.status_code == 400 and "own parent" in refused.json()["detail"]
    top = client.post("/api/import", data={"collection_id": home, "kind": "physical", "import_key": "b" * 32,
                                           "expected_number": 1},
                      files={"file": ("m.stl", stl_bytes("top"), "application/octet-stream")}, headers=LIBRARY)
    assert top.status_code == 400 and "sub-collection" in top.json()["detail"]


def test_edit_collection_attributes(client):
    collection = new_collection(client, top=True)
    other = new_collection(client, "Other", top=True)
    path = f"/api/collections/{collection}"
    attributes = [
        {"name": "Instructions", "type": "file"},
        {"name": "Reference", "type": "image"},
        {"name": "Notes", "type": "text"},
    ]
    saved = client.put(path, json={"name": "Vases", "attributes": attributes}, headers=LIBRARY)
    assert saved.status_code == 200, saved.text
    saved_attributes = saved.json()["attributes"]
    assert [{"name": attr["name"], "type": attr["type"]} for attr in saved_attributes] == attributes
    assert len({attr["id"] for attr in saved_attributes}) == 3
    for bad in (
        [{"name": "   ", "type": "text"}],
        [{"name": "Notes", "type": "number"}],
        [attributes[2], {"name": " notes ", "type": "file"}],
    ):
        rejected = client.put(path, json={"name": "Changed", "attributes": bad}, headers=LIBRARY)
        assert rejected.status_code == 400, rejected.text
    rows = {row["id"]: row for row in client.get("/api/collections").json()}
    assert (rows[collection]["name"], rows[collection]["attributes"]) == ("Vases", saved_attributes)
    assert rows[other]["attributes"] == []

    renamed = client.put(path, json={"name": "Modern"}, headers=LIBRARY)
    assert renamed.json()["attributes"] == saved_attributes
    cleared = client.put(path, json={"name": "Modern", "attributes": []}, headers=LIBRARY)
    assert cleared.json()["attributes"] == []


def test_attributes_are_object_todos(client):
    collection = new_collection(client)
    other = new_collection(client, "Other")
    parent = next(row["parent_id"] for row in client.get("/api/collections").json() if row["id"] == collection)
    first = upload_model(client, collection).json()["id"]
    first_detail = client.get(f"/api/listings/{first}").json()
    counterpart = first_detail["counterpart"]["id"]
    assert all("attribute" not in task for task in first_detail["tasks"])

    def attributes(listing_id):
        return {task["title"]: task for task in client.get(f"/api/listings/{listing_id}").json()["tasks"] if "attribute" in task}

    parent_payload = {"name": "Shop", "attributes": [{"name": "Notes", "type": "text"}]}
    parent_result = client.put(f"/api/collections/{parent}", json=parent_payload, headers=LIBRARY)
    assert parent_result.status_code == 200, parent_result.text
    payload = {"name": "Vases", "parent_id": parent,
               "attributes": [{"name": "Instructions", "type": "file"}, {"name": "Reference", "type": "image"}]}
    result = client.put(f"/api/collections/{collection}", json=payload, headers=LIBRARY)
    assert result.status_code == 200, result.text
    later = upload_model(client, collection, key="b" * 32, expected=2).json()["id"]
    outside = upload_model(client, other, key="c" * 32).json()["id"]
    for listing in (first, counterpart, later):
        tasks = attributes(listing)
        assert list(tasks) == ["Notes", "Instructions", "Reference"]
        assert all(not task["done"] for task in tasks.values())
    assert set(attributes(outside)) == {"Notes"}

    def path(title):
        return f"/api/listings/{first}/attributes/{tasks[title]['attribute']['id']}"

    note = client.put(path("Notes"), json={"value": "  Print upright.  "}, headers=LIBRARY)
    assert note.status_code == 200, note.text
    assert attributes(counterpart)["Notes"]["attribute"]["value"] == "Print upright."
    assert attributes(counterpart)["Notes"]["done"]
    assert not attributes(later)["Notes"]["done"]
    fake_image = client.post(path("Reference"), files={"file": ("notes.txt", b"notes")}, headers=LIBRARY)
    assert fake_image.status_code == 400
    reference = client.post(path("Reference"), files={"file": ("ref.jpg", photo_bytes())}, headers=LIBRARY)
    assert reference.status_code == 200, reference.text
    instruction_file = {"file": ("instructions.txt", b"Print upright")}
    for _ in range(2):
        uploaded = client.post(path("Instructions"), files=instruction_file, headers=LIBRARY)
        assert uploaded.status_code == 200, uploaded.text
    attached = attributes(counterpart)["Instructions"]
    assert attached["done"]
    file_id = attached["attribute"]["file"]["id"]
    downloaded = client.get(f"/api/files/{file_id}/content")
    assert downloaded.content == b"Print upright"
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert client.get(f"/api/listings/{first}").json()["photos"] == []

    payload["attributes"] = result.json()["attributes"]
    payload["attributes"][0]["name"] = "Print instructions"
    renamed = client.put(f"/api/collections/{collection}", json=payload, headers=LIBRARY)
    assert renamed.status_code == 200, renamed.text
    assert attributes(first)["Print instructions"]["done"]
    assert client.delete(f"/api/files/{file_id}", headers=LIBRARY).status_code == 200
    assert not attributes(first)["Print instructions"]["done"]

    moved = client.post(f"/api/listings/{first}/move", json={"collection_id": other}, headers=LIBRARY)
    assert moved.status_code == 200, moved.text
    assert set(attributes(first)) == {"Notes"}
    assert attributes(first)["Notes"]["done"]
    moved_back = client.post(f"/api/listings/{first}/move", json={"collection_id": collection}, headers=LIBRARY)
    assert moved_back.status_code == 200, moved_back.text
    assert attributes(first)["Reference"]["done"]
    assert client.delete(f"/api/listings/{first}/design", headers=LIBRARY).status_code == 200


def test_move_and_collection_colour_over_http(client):
    colors = client.get("/api/collection-colors").json()
    source, target = new_collection(client, "Concrete"), new_collection(client, "Root")
    listing = upload_model(client, source).json()["id"]
    shop = next(row["parent_id"] for row in client.get("/api/collections").json() if row["id"] == source)
    edit = client.put(f"/api/collections/{source}", json={"name": "Concrete", "parent_id": shop, "color": colors[0]},
                      headers=LIBRARY)
    assert edit.status_code == 200 and edit.json()["color"] == colors[0]
    bad = client.put(f"/api/collections/{source}", json={"name": "Concrete", "parent_id": shop, "color": "#000001"}, headers=LIBRARY)
    assert bad.status_code == 400 and "colour" in bad.json()["detail"]
    moved = client.post(f"/api/listings/{listing}/move", json={"collection_id": target}, headers=LIBRARY)
    assert moved.status_code == 200, moved.text
    assert moved.json()["name"] == "Root 1"
    again = client.post(f"/api/listings/{listing}/move", json={"collection_id": target}, headers=LIBRARY)
    assert again.status_code == 400 and "already in Root" in again.json()["detail"]


def test_page_and_scripts_are_revalidated_so_updates_load(client):
    """An updated library.js must reach the browser: a cached old copy once dropped SKU edits."""
    for path in ("/", "/static/library.js", "/static/model-viewer.js", "/static/library.css"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-cache", path
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_review_moves_the_whole_submission_into_the_collection(client, library):
    folder = library / "review" / "Willow planter"
    folder.mkdir()
    (folder / "main.stl").write_bytes(stl_bytes("pot"))
    (folder / "drain.stl").write_bytes(stl_bytes("drain"))
    (folder / "cover.jpg").write_bytes(photo_bytes("willow"))
    (folder / "README.md").write_text("Print at 100% scale.")
    (folder / "source").mkdir()
    (folder / "source" / "generator.py").write_text("# Forma source")
    (folder.parent / ".DS_Store").touch()
    collection_id = new_collection(client)
    [entry] = client.get("/api/review").json()["entries"]
    assert entry["name"] == folder.name
    assert entry["main"] == "main.stl"
    download = client.get("/api/review/file", params={"name": entry["name"], "file": "source/generator.py"})
    assert download.content == b"# Forma source"
    assert download.headers["content-disposition"].startswith("attachment")

    payload = {"name": entry["name"], "version": entry["version"], "collection_id": collection_id, "kind": "both"}
    response = client.post("/api/review/move", json=payload, headers=LIBRARY)
    assert response.status_code == 200, response.text
    item = client.get("/api/listings/" + response.json()["id"]).json()
    assert item["model"]["original_name"] == "main.stl"
    assert [part["original_name"] for part in item["parts"]] == ["drain.stl"]
    assert [photo["original_name"] for photo in item["photos"]] == ["cover.jpg"]
    assert item["info"] == "Print at 100% scale."
    assert item["counterpart"]["kind"] == "digital"
    assert item["has_review_source"]
    originals = (library / item["model"]["storage_path"]).parent / "review-source"
    assert (originals / "source" / "generator.py").read_text() == "# Forma source"
    assert not folder.exists()
    assert client.get("/api/review").json()["entries"] == []
    assert client.post("/api/review/move", json=payload, headers=LIBRARY).status_code == 404
    assert len(client.get("/api/listings").json()) == 2


def test_review_rejects_changed_files_and_unsafe_paths_without_importing(client, library, tmp_path):
    folder = library / "review" / "Vase"
    folder.mkdir()
    model = folder / "piece.stl"
    model.write_bytes(stl_bytes())
    outside = tmp_path / "private.stl"
    outside.write_bytes(stl_bytes("private"))
    (folder / "link.stl").symlink_to(outside)
    for name, file in [("Vase", "link.stl"), ("Vase", "../private.stl"), ("../staging", "private.stl")]:
        assert client.get("/api/review/file", params={"name": name, "file": file}).status_code == 404

    collection_id = new_collection(client)
    [entry] = client.get("/api/review").json()["entries"]
    payload = {"name": entry["name"], "version": entry["version"], "collection_id": collection_id, "kind": "digital"}
    assert entry["unsupported"]
    assert client.post("/api/review/move", json=payload, headers=LIBRARY).status_code == 400
    (folder / "link.stl").unlink()
    model.write_bytes(b"invalid STL")
    assert client.post("/api/review/move", json=payload, headers=LIBRARY).status_code == 409
    payload["version"] = client.get("/api/review").json()["entries"][0]["version"]
    assert client.post("/api/review/move", json=payload, headers=LIBRARY).status_code == 400
    assert model.read_bytes() == b"invalid STL"
    assert client.get("/api/listings").json() == []


def test_review_recovers_a_move_that_did_not_commit(client, library, monkeypatch):
    from contextlib import contextmanager

    from app.catalog import Catalog

    model = library / "review" / "test.stl"
    model.write_bytes(stl_bytes())
    collection_id = new_collection(client)
    [entry] = client.get("/api/review").json()["entries"]
    write = Catalog.write

    @contextmanager
    def interrupted_write(catalog):
        with write(catalog) as db:
            yield db
            assert not model.exists()
            raise OSError("commit interrupted")

    monkeypatch.setattr(Catalog, "write", interrupted_write)
    response = client.post("/api/review/move", headers=LIBRARY, json={
        "name": entry["name"], "version": entry["version"], "collection_id": collection_id, "kind": "physical",
    })
    assert response.status_code == 409
    assert model.read_bytes() == stl_bytes()
    assert not list((library / "staging").rglob("*.json"))
    assert client.get("/api/listings").json() == []
