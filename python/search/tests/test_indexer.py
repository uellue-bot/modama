"""Bringing the index up to date (indexer.py)."""

import os

from modama_search import indexer, query


def test_a_tree_is_indexed(conn, formats, tmp_path):
    (tmp_path / "a.txt").write_text("alpha beta\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.md").write_text("# Gamma\n")
    done = indexer.index(conn, str(tmp_path), formats)
    assert done.datasets == done.written == 2
    rows = conn.execute(
        "SELECT path, folder, type FROM datasets ORDER BY path"
    ).fetchall()
    assert rows == [
        ("/a.txt", "/", "text/plain"),
        ("/sub/b.md", "/sub", "text/markdown"),
    ]
    record = query.dataset(conn, "/sub/b.md")
    assert record["schema"] == "modama-formats-record/1"


def test_an_unchanged_tree_writes_nothing_and_extracts_nothing(conn, formats, tmp_path):
    (tmp_path / "a.md").write_text("# One\n")
    first = indexer.index(conn, str(tmp_path), formats)
    assert first.extracted == 1 and first.written == 1
    again = indexer.index(conn, str(tmp_path), formats)
    assert again.written == 0 and again.extracted == 0 and again.reused == 1


def test_a_changed_file_is_extracted_and_written_again(conn, formats, tmp_path):
    f = tmp_path / "a.md"
    f.write_text("# One\n")
    indexer.index(conn, str(tmp_path), formats)
    f.write_text("# Two, longer\n")
    os.utime(f, (1_800_000_000, 1_800_000_000))
    again = indexer.index(conn, str(tmp_path), formats)
    assert again.written == 1 and again.extracted == 1
    assert "Two" in query.dataset(conn, "/a.md")["text"]


def test_a_removed_file_leaves_the_index(conn, formats, tmp_path):
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    indexer.index(conn, str(tmp_path), formats)
    (tmp_path / "b.txt").unlink()
    again = indexer.index(conn, str(tmp_path), formats)
    assert again.removed == 1
    assert [p for (p,) in conn.execute("SELECT path FROM datasets")] == ["/a.txt"]


def test_every_walk_is_recorded(conn, formats, tmp_path):
    (tmp_path / "a.txt").write_text("a")
    indexer.index(conn, str(tmp_path), formats)
    (datasets, written, error) = conn.execute(
        "SELECT datasets, written, error FROM walks"
    ).fetchone()
    assert (datasets, written, error) == (1, 1, None)
    assert query.facts(conn)["last_walk"] is not None


def test_the_body_holds_the_words_of_the_path_and_the_tags():
    rec = {
        "path": "/adhoc/rdm-challenge/ada-example/kickoffV2.pptx",
        "type_name": "PowerPoint 2007 presentation",
        "description": "Kickoff",
        "owner": {"uid": 1, "name": "someone"},
        "metadata": {"core.creator": "Ada Example", "Size": [1, 2]},
        "tika": {"metadata": {"dc:title": "From Tika"}, "text": "slide text"},
    }
    text = indexer.body(rec)
    for word in (
        "adhoc",
        "rdm",
        "challenge",
        "ada",
        "example",
        "kickoff",
        "V2",
        "pptx",
        "PowerPoint",
        "Ada Example",
        "From Tika",
        "slide text",
    ):
        assert word in text
