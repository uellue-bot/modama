"""The search API (api.py) over HTTP, on the sample data tree."""

import pytest
from conftest import dsn_of
from fastapi.testclient import TestClient
from modama_search import api, indexer


@pytest.fixture
def client(conn, formats, sample, monkeypatch):
    indexer.index(conn, str(sample), formats)
    monkeypatch.setenv("MODAMA_SEARCH_DB", dsn_of(conn))
    return TestClient(api.app)


def test_search(client):
    found = client.get(
        "/search",
        params={
            "words": "RDM challenge",
            "person": "Ada Example",
            "order": "newest",
            "limit": 2,
        },
    ).json()
    assert found["total"] >= 3
    assert len(found["hits"]) == 2
    assert found["hits"][0]["path"].endswith("final-report.docx")


def test_search_by_type_prefix(client):
    found = client.get("/search", params={"type": ["image/"], "limit": 100}).json()
    assert found["hits"] and all(h["type"].startswith("image/") for h in found["hits"])


def test_aggregate(client):
    found = client.get(
        "/aggregate", params={"by": "year", "type": ["application/x-npy"]}
    ).json()
    assert {c["value"]: c["datasets"] for c in found["counts"]} == {2025: 16, 2024: 1, 2026: 1}


def test_dataset_and_facts(client):
    path = "/adhoc/rdm-challenge/ada-example/modama-gui/kickoff-v0.1.pptx"
    assert client.get("/dataset", params={"path": path}).json()["path"] == path
    assert client.get("/dataset", params={"path": "/no/such"}).status_code == 404
    facts = client.get("/facts").json()
    assert facts["datasets"] > 40 and facts["last_walk"]


@pytest.mark.parametrize(
    "url", ["/search?order=random", "/aggregate?by=shoe_size", "/search?limit=0"]
)
def test_bad_parameters(client, url):
    assert client.get(url).status_code == 422
