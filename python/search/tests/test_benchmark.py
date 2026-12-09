"""The test queries at the level of the tools, on the sample data tree (benchmark.py, queries.toml)."""

import pytest
from modama_search import benchmark, indexer


@pytest.fixture
def indexed(conn, formats, sample):
    indexer.index(conn, str(sample), formats)
    return conn


@pytest.mark.parametrize("q", benchmark.load(), ids=lambda q: q["id"])
def test_a_test_query(indexed, q):
    if q.get("filters", {}).get("format", "").startswith("em/"):
        pytest.importorskip("modama_formats_em")
    result = benchmark.score(indexed, q)
    assert result.score == 1.0, result.note
