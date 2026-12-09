"""Bring the index up to date with the data tree: walk, extract what changed, write what changed.

A walk recognises every dataset again (modama-formats); extraction reuses what the index
holds for a dataset whose files and extractor are unchanged (its stamp and the
installation's extractor identity), so a walk over an unchanged tree reads no file's
content. Only rows that differ are written; datasets that are gone are deleted.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources

import psycopg
from modama_formats import extraction, identity, records, selection
from modama_formats.formats import Extracted, Extraction, Format
from modama_formats.walk import walk
from psycopg.types.json import Jsonb

log = logging.getLogger("modama_search")

MAX_BODY = 200_000  # characters of a dataset's text searched by words
MAX_VALUE = 2_000  # characters of one metadata value in that text


def create(conn: psycopg.Connection) -> None:
    """Create the tables if they do not exist."""
    conn.execute(resources.files(__package__).joinpath("schema.sql").read_text())
    conn.commit()


def _flatten(value, out: list[str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            out.append(str(k))
            _flatten(v, out)
    elif isinstance(value, list | tuple):
        for v in value[:50]:
            _flatten(v, out)
    elif value is not None and value != "":
        out.append(str(value)[:MAX_VALUE])


def words_of_path(path: str) -> str:
    """A path as words: separators and camel case split, so that `ada-example/kickoffV2.pptx` finds "ada" and "kickoff"."""
    spaced = re.sub(r"[/_\-.]+", " ", path)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", spaced)


def body(rec: dict) -> str:
    """The text a dataset is found by: its path, names, description, tags, text, and what Tika said."""
    parts = [
        words_of_path(rec["path"]),
        rec.get("type_name", ""),
        rec.get("format_name", ""),
    ]
    parts.append(rec.get("description", ""))
    parts.extend(rec.get("subjects", []))
    parts.append(rec["owner"]["name"])
    found: list[str] = []
    _flatten(rec.get("metadata", {}), found)
    tika = rec.get("tika", {})
    _flatten(tika.get("metadata", {}), found)
    parts.extend(found)
    parts.append(rec.get("text", ""))
    parts.append(tika.get("text", ""))
    return "\n".join(p for p in parts if p)[:MAX_BODY]


def _extraction_json(x: Extraction | None) -> dict | None:
    if x is None:
        return None
    out = {
        "extractor": x.extractor,
        "identity": x.identity,
        "stamp": x.stamp,
        "error": x.error,
        "seconds": x.seconds,
    }
    if x.extracted is not None:
        out["summary"] = list(x.extracted.summary)
        out["subjects"] = list(x.extracted.subjects)
        out["values"] = x.extracted.values
    return out


def _extraction_from(data: dict) -> Extraction:
    extracted = None
    if "summary" in data:
        extracted = Extracted(data["summary"], data["subjects"], data["values"])
    return Extraction(
        data["extractor"],
        data["identity"],
        data["stamp"],
        extracted,
        data["error"],
        data["seconds"],
    )


def stored_extractions(conn: psycopg.Connection):
    """The `stored` callable of modama_formats.extraction.extract: what the index holds, by anchor."""

    def stored(anchors: list[str]) -> dict[str, Extraction]:
        rows = conn.execute(
            "SELECT path, extraction FROM datasets WHERE path = ANY(%s) AND extraction IS NOT NULL",
            (anchors,),
        ).fetchall()
        return {path: _extraction_from(data) for path, data in rows}

    return stored


def row(rec: dict, stamp: str, x: Extraction | None) -> tuple:
    return (
        rec["path"],
        rec["folder"],
        rec["type"],
        rec.get("format"),
        rec["owner"]["uid"],
        rec["owner"]["name"],
        datetime.strptime(rec["modified"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC),
        rec.get("size"),
        rec.get("files"),
        stamp,
        Jsonb(rec),
        Jsonb(_extraction_json(x)) if x is not None else None,
        body(rec),
    )


UPSERT = """
INSERT INTO datasets (path, folder, type, format, owner_uid, owner_name, modified, size,
                      files, stamp, record, extraction, body)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (path) DO UPDATE SET
    folder = EXCLUDED.folder, type = EXCLUDED.type, format = EXCLUDED.format,
    owner_uid = EXCLUDED.owner_uid, owner_name = EXCLUDED.owner_name,
    modified = EXCLUDED.modified, size = EXCLUDED.size, files = EXCLUDED.files,
    stamp = EXCLUDED.stamp, record = EXCLUDED.record, extraction = EXCLUDED.extraction,
    body = EXCLUDED.body, indexed = now()
WHERE datasets.record IS DISTINCT FROM EXCLUDED.record
   OR datasets.extraction IS DISTINCT FROM EXCLUDED.extraction
"""


@dataclass
class Walk:
    datasets: int = 0
    written: int = 0
    removed: int = 0
    extracted: int = 0
    reused: int = 0
    warnings: list[tuple[str, str]] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"{self.datasets} datasets: {self.written} written, {self.removed} removed; "
            f"extraction: {self.extracted} run, {self.reused} reused; "
            f"{len(self.warnings)} warnings"
        )


def index(
    conn: psycopg.Connection,
    root: str,
    formats: list[Format],
    config: selection.Config | None = None,
    tika=None,
) -> Walk:
    """Walk root and bring the index up to date with it; returns what was done.

    `tika` is a modama_formats.tika.Server or None. The whole index is the tree
    below root: datasets of the index not found in this walk are deleted.
    """
    config = config or selection.Config()
    root = os.path.abspath(root)
    walk_id = conn.execute(
        "INSERT INTO walks (root) VALUES (%s) RETURNING id", (root,)
    ).fetchone()[0]
    conn.commit()
    try:
        result = walk(
            root,
            formats,
            exclude=config.exclude,
            per_path_ignores=config.per_path_ignores,
        )
        current = identity.digest(identity.ingredients()[0])
        report = extraction.extract(
            result, formats, root, identity=current, stored=stored_extractions(conn)
        )
        answers = {}
        if tika is not None:
            from modama_formats import tika as tika_module

            answers = tika_module.ask_all(
                tika,
                {
                    d.anchor: os.path.join(root, d.anchor.lstrip("/"))
                    for d in result.datasets
                    if not d.collapsed
                    and d.members in ((), (d.anchor,))
                    and tika_module.wanted(d.type)
                },
            )
        names = records.format_names(formats)
        done = Walk(
            datasets=len(result.datasets),
            extracted=report.run,
            reused=report.reused,
            warnings=result.all_warnings(),
        )
        with conn.cursor() as cur:
            for d in result.datasets:
                rec = records.record(d, names, answers.get(d.anchor))
                cur.execute(UPSERT, row(rec, d.stamp, d.extraction))
                done.written += cur.rowcount
            cur.execute(
                "DELETE FROM datasets WHERE NOT path = ANY(%s)",
                ([d.anchor for d in result.datasets],),
            )
            done.removed = cur.rowcount
            cur.execute(
                "UPDATE walks SET finished = now(), datasets = %s, written = %s, removed = %s,"
                " extracted = %s, reused = %s WHERE id = %s",
                (
                    done.datasets,
                    done.written,
                    done.removed,
                    done.extracted,
                    done.reused,
                    walk_id,
                ),
            )
        conn.commit()
    except BaseException as e:
        conn.rollback()
        conn.execute(
            "UPDATE walks SET finished = now(), error = %s WHERE id = %s",
            (repr(e), walk_id),
        )
        conn.commit()
        raise
    log.info("%s", done)
    return done


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
