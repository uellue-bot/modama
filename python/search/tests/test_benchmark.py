"""The test queries at the level of the tools, on the sample data tree (benchmark.py, queries.toml)."""

import pytest
from modama_search import benchmark, indexer


@pytest.fixture
def indexed(conn, formats, sample):
    indexer.index(conn, str(sample), formats)
    return conn


@pytest.mark.parametrize("q", benchmark.load(), ids=lambda q: q["id"])
def test_a_test_query(indexed, q, request):
    if q.get("filters", {}).get("format", "").startswith("em/"):
        pytest.importorskip("modama_formats_em")
    if "miss" in q:
        # Strict: a query that starts to find its targets fails, so that its `miss` is removed
        request.applymarker(pytest.mark.xfail(reason=q["miss"], strict=True))
    result = benchmark.score(indexed, q)
    assert result.score == 1.0, result.note


WORDING = [q for q in benchmark.load() if "own_words" in q]


@pytest.mark.parametrize("q", WORDING, ids=lambda q: q["id"])
def test_the_data_s_own_words_find_the_targets(indexed, q):
    own = {**q, "filters": {**q["filters"], "words": q["own_words"]}}
    result = benchmark.score(indexed, own)
    assert result.score == 1.0, result.note
