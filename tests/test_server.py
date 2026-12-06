"""HTTP layer: the request guard and the JSON error contract, against a temporary library."""

import pytest
from fastapi.testclient import TestClient

from app.server import create_app
from conftest import photo_bytes, stl_bytes

PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
LIBRARY = {"X-Propagenza-Request": "library"}


@pytest.fixture
def client(library):
    with TestClient(create_app(library, PORT), base_url=BASE) as client:
        yield client


def new_collection(client, name="Vases"):
    response = client.post("/api/collections", json={"name": name}, headers=LIBRARY)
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
    response = client.put("/api/listings/x/identity", json={"title": "", "sku": "", "aliases": ""})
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
