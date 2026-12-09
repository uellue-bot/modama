"""Score the test queries (queries.toml) against an index: the tool calls of a good AI mode, and what they must find.

A query scores between 0 and 1: the share of its targets among the first hits (in
order, if it asks for that: half the score for the right ones in the wrong order),
the share of expected values in a count, and 0 for a wrong total.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import datetime
from importlib import resources

import psycopg

from . import query


@dataclass
class Result:
    id: str
    question: str
    score: float
    note: str


def load() -> list[dict]:
    return tomllib.loads(
        resources.files(__package__).joinpath("queries.toml").read_text()
    )["query"]


def _filters(spec: dict) -> query.Filters:
    f = dict(spec)
    for key in ("after", "before"):
        if key in f:
            f[key] = datetime.fromisoformat(f[key])
    if "types" in f:
        f["types"] = tuple(f["types"])
    return query.Filters(**f)


def score(conn: psycopg.Connection, q: dict) -> Result:
    tool = q["tool"]
    if tool == "facts":
        found = query.facts(conn)
        ok = found["last_walk"] is not None and found["datasets"] > 0
        return Result(
            q["id"], q["question"], float(ok), f"last walk {found['last_walk']}"
        )
    f = _filters(q.get("filters", {}))
    if tool == "aggregate":
        found = query.aggregate(conn, f, q["by"])
        values = [str(c["value"]) for c in found["counts"]]
        wanted = q.get("values", [])
        hit = [w for w in wanted if any(w in v for v in values)]
        return Result(
            q["id"],
            q["question"],
            len(hit) / len(wanted) if wanted else 1.0,
            f"{len(hit)}/{len(wanted)} values; {len(values)} groups",
        )
    targets = q.get("targets", [])
    within = q.get("within", max(len(targets), 1))
    found = query.search(conn, f, q.get("order", "relevance"), limit=within)
    paths = [h["path"] for h in found["hits"]]
    notes = []
    s = 1.0
    if targets:
        present = [t for t in targets if t in paths]
        s = len(present) / len(targets)
        notes.append(f"{len(present)}/{len(targets)} targets in the first {within}")
        in_hits = [p for p in paths if p in targets]
        if q.get("ordered") and len(present) == len(targets) and in_hits != targets:
            s = 0.5
            notes.append("in the wrong order")
    if "total" in q and found["total"] != q["total"]:
        s = 0.0
        notes.append(f"total {found['total']}, expected {q['total']}")
    elif "total" in q:
        notes.append(f"total {found['total']}")
    return Result(q["id"], q["question"], s, "; ".join(notes))


def run(conn: psycopg.Connection, queries: list[dict]) -> list[Result]:
    return [score(conn, q) for q in queries]


def report(results: list[Result]) -> str:
    lines = [
        f"{r.id:4} {r.score:4.2f}  {r.question[:70]:70}  {r.note}" for r in results
    ]
    total = sum(r.score for r in results)
    lines.append(f"score {total:.2f} of {len(results)}")
    return "\n".join(lines)
