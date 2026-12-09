"""Searches over the index: by words and fields, counts by a field, one dataset, and facts about the index.

These are the tools AI mode calls, and what the search API serves. Every function takes
the same `Filters`, so that what limits a search (later also who may see what, part F)
has one place: `_where`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg import sql

# Fields a count can be grouped by, with their SQL
GROUPS = {
    "type": sql.SQL("type"),
    "format": sql.SQL("format"),
    "owner": sql.SQL("owner_name"),
    "folder": sql.SQL("folder"),
    "year": sql.SQL("extract(year FROM modified)::int"),
    "creator": sql.SQL(
        "coalesce(record #>> '{metadata,core.creator}', record #>> '{tika,metadata,dc:creator}')"
    ),
}


@dataclass
class Filters:
    """What a search is limited to; every field is optional."""

    words: str = ""  # words to find, websearch syntax: "exact phrase", -excluded, or
    types: tuple[
        str, ...
    ] = ()  # MIME types, or prefixes ending in "/" or "." (image/, application/vnd.ms-)
    format: str = ""  # collection/format, or a collection (common)
    folder: str = ""  # below this folder (/projects/thin-films)
    person: str = ""  # a name: in the path, the owner, or the files' metadata
    after: datetime | None = None  # modified at or after
    before: datetime | None = None  # modified before


def _where(f: Filters) -> tuple[sql.Composed, list]:
    clauses, params = [sql.SQL("TRUE")], []
    if f.words.strip():
        clauses.append(sql.SQL("words @@ websearch_to_tsquery('simple', %s)"))
        params.append(f.words)
    if f.types:
        ors = []
        for t in f.types:
            if t.endswith(("/", ".")):
                ors.append(sql.SQL("type LIKE %s"))
                params.append(t.replace("%", r"\%").replace("_", r"\_") + "%")
            else:
                ors.append(sql.SQL("type = %s"))
                params.append(t)
        clauses.append(sql.SQL("(") + sql.SQL(" OR ").join(ors) + sql.SQL(")"))
    if f.format:
        if "/" in f.format:
            clauses.append(sql.SQL("format = %s"))
            params.append(f.format)
        else:
            clauses.append(sql.SQL("format LIKE %s"))
            params.append(f.format + "/%")
    if f.folder and f.folder != "/":
        folder = "/" + f.folder.strip("/")
        clauses.append(sql.SQL("(folder = %s OR folder LIKE %s)"))
        params.extend([folder, folder.replace("%", r"\%").replace("_", r"\_") + "/%"])
    if f.person.strip():
        # Each word of the name somewhere in what names people: the path, the
        # owner, the files' own text and tags
        for word in f.person.split():
            clauses.append(sql.SQL("words @@ to_tsquery('simple', %s)"))
            params.append(_lexeme(word))
    if f.after is not None:
        clauses.append(sql.SQL("modified >= %s"))
        params.append(f.after)
    if f.before is not None:
        clauses.append(sql.SQL("modified < %s"))
        params.append(f.before)
    return sql.SQL(" AND ").join(clauses), params


def _lexeme(word: str) -> str:
    """One word as a tsquery lexeme, quoted so that no operator in it counts."""
    return "'" + word.lower().replace("'", "''").replace("\\", "\\\\") + "'"


ORDERS = {
    "relevance": sql.SQL("rank DESC, modified DESC"),
    "newest": sql.SQL("modified DESC"),
    "oldest": sql.SQL("modified ASC"),
    "largest": sql.SQL("size DESC NULLS LAST"),
    "path": sql.SQL("path"),
}


def search(
    conn: psycopg.Connection,
    f: Filters,
    order: str = "relevance",
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """The matching datasets, ranked, with the total number of matches."""
    where, params = _where(f)
    rank = (
        sql.SQL("ts_rank_cd(words, websearch_to_tsquery('simple', %s))")
        if f.words.strip()
        else sql.SQL("0.0")
    )
    rank_params = [f.words] if f.words.strip() else []
    query = sql.SQL(
        "SELECT path, type, format, modified, size, files, owner_name,"
        " record->>'description', {rank} AS rank, count(*) OVER () AS total"
        " FROM datasets WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s"
    ).format(rank=rank, where=where, order=ORDERS[order])
    rows = conn.execute(query, [*rank_params, *params, limit, offset]).fetchall()
    return {
        "total": rows[0][-1] if rows else _count(conn, f),
        "hits": [
            {
                "path": r[0],
                "type": r[1],
                "format": r[2],
                "modified": r[3].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "size": r[4],
                "files": r[5],
                "owner": r[6],
                "description": r[7],
            }
            for r in rows
        ],
    }


def _count(conn: psycopg.Connection, f: Filters) -> int:
    where, params = _where(f)
    return conn.execute(
        sql.SQL("SELECT count(*) FROM datasets WHERE {}").format(where), params
    ).fetchone()[0]


def aggregate(conn: psycopg.Connection, f: Filters, by: str, limit: int = 100) -> dict:
    """Counts of the matching datasets by one field, over all matches: for lists and counts."""
    where, params = _where(f)
    group = GROUPS[by]
    rows = conn.execute(
        sql.SQL(
            "SELECT {group} AS value, count(*) FROM datasets WHERE {where}"
            " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT %s"
        ).format(group=group, where=where),
        [*params, limit],
    ).fetchall()
    return {
        "by": by,
        "total": _count(conn, f),
        "counts": [{"value": v, "datasets": n} for v, n in rows],
    }


def dataset(conn: psycopg.Connection, path: str) -> dict | None:
    """The whole record of one dataset."""
    found = conn.execute(
        "SELECT record FROM datasets WHERE path = %s", (path,)
    ).fetchone()
    return found[0] if found else None


def facts(conn: psycopg.Connection) -> dict:
    """What the index holds: counts by type and format, and when it was last brought up to date."""
    total = conn.execute("SELECT count(*) FROM datasets").fetchone()[0]
    types = conn.execute(
        "SELECT type, record->>'type_name', count(*) FROM datasets GROUP BY 1, 2 ORDER BY 3 DESC"
    ).fetchall()
    last = conn.execute(
        "SELECT finished, datasets FROM walks WHERE finished IS NOT NULL AND error IS NULL"
        " ORDER BY finished DESC LIMIT 1"
    ).fetchone()
    return {
        "datasets": total,
        "types": [{"type": t, "name": n, "datasets": c} for t, n, c in types],
        "last_walk": last[0].strftime("%Y-%m-%dT%H:%M:%SZ") if last else None,
    }
