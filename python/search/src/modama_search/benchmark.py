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


def _mentioned(answer: str, path: str) -> int:
    """Where the answer names a dataset, by its path or its file name; -1 if it does not."""
    at = answer.find(path)
    if at < 0:
        at = answer.find(path.rsplit("/", 1)[-1])
    return at


def score_answer(conn: psycopg.Connection, q: dict, answer: str) -> Result:
    """Score an answer of AI mode to the query's question: the targets named (in order, if
    asked), the expected values named, nothing named where nothing is there."""
    if q["tool"] == "facts":
        last = query.facts(conn)["last_walk"] or "no walk"
        ok = last[:10] in answer
        return Result(
            q["id"],
            q["question"],
            float(ok),
            f"names the last walk's date {last[:10]}: {ok}",
        )
    if q["tool"] == "aggregate":
        wanted = q.get("values", [])
        low = answer.lower()
        hit = [
            w for w in wanted if w.lower() in low or w.replace("-", " ").lower() in low
        ]
        return Result(
            q["id"],
            q["question"],
            len(hit) / len(wanted) if wanted else 1.0,
            f"{len(hit)}/{len(wanted)} values named",
        )
    targets = q.get("targets", [])
    if not targets:
        named = [p for (p,) in conn.execute("SELECT path FROM datasets") if p in answer]
        return Result(
            q["id"],
            q["question"],
            float(not named),
            "names no dataset" if not named else f"names {len(named)} datasets",
        )
    at = {t: _mentioned(answer, t) for t in targets}
    present = [t for t in targets if at[t] >= 0]
    s = len(present) / len(targets)
    note = f"{len(present)}/{len(targets)} targets named"
    if (
        q.get("ordered")
        and len(present) == len(targets)
        and sorted(targets, key=at.get) != targets
    ):
        s, note = 0.5, note + "; in the wrong order"
    return Result(q["id"], q["question"], s, note)


def run_ai(
    conn: psycopg.Connection, queries: list[dict], agent
) -> list[tuple[Result, object]]:
    """Ask AI mode every question; each result with the answer (agent.Answer)."""
    out = []
    for q in queries:
        answer = agent.ask(q["question"])
        out.append((score_answer(conn, q, answer.text), answer))
    return out


def report(results: list[Result]) -> str:
    lines = [
        f"{r.id:4} {r.score:4.2f}  {r.question[:70]:70}  {r.note}" for r in results
    ]
    total = sum(r.score for r in results)
    lines.append(f"score {total:.2f} of {len(results)}")
    return "\n".join(lines)
