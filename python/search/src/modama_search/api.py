"""The search API: the queries of query.py over HTTP. Run with `modama-search serve`.

The database is named by MODAMA_SEARCH_DB (a PostgreSQL connection string). Part F
(who may see what) is not built yet: run it only behind the management interface's
login and only on test data (docs/search/design.md, S7).
"""

from __future__ import annotations

import os
from datetime import datetime

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query

from . import query

app = FastAPI(title="Modama search", version="0.0.1")


def connection():
    with psycopg.connect(os.environ.get("MODAMA_SEARCH_DB", "")) as conn:
        yield conn


def filters(
    words: str = "",
    type: list[str] = Query(default=[]),  # noqa: A002 (the parameter's name in the API)
    format: str = "",  # noqa: A002
    folder: str = "",
    person: str = "",
    after: datetime | None = None,
    before: datetime | None = None,
) -> query.Filters:
    return query.Filters(words, tuple(type), format, folder, person, after, before)


@app.get("/search")
def search(
    f: query.Filters = Depends(filters),
    order: str = "relevance",
    limit: int = Query(20, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(connection),
):
    if order not in query.ORDERS:
        raise HTTPException(422, f"order is one of {', '.join(query.ORDERS)}")
    return query.search(conn, f, order, limit, offset)


@app.get("/aggregate")
def aggregate(
    by: str,
    f: query.Filters = Depends(filters),
    limit: int = Query(100, ge=1, le=1000),
    conn=Depends(connection),
):
    if by not in query.GROUPS:
        raise HTTPException(422, f"by is one of {', '.join(query.GROUPS)}")
    return query.aggregate(conn, f, by, limit)


@app.get("/dataset")
def dataset(path: str, conn=Depends(connection)):
    found = query.dataset(conn, path)
    if found is None:
        raise HTTPException(404, f"no dataset at {path}")
    return found


@app.get("/facts")
def facts(conn=Depends(connection)):
    return query.facts(conn)


@app.post("/ask")
def ask(question: str, conn=Depends(connection)):
    """AI mode: a language model answers with the searches above as its tools."""
    from . import agent

    try:
        answer = agent.Agent.from_environment(conn).ask(question)
    except agent.LLMError as e:
        raise HTTPException(502, f"the language model did not answer: {e}") from None
    return {
        "answer": answer.text,
        "model": answer.model,
        "seconds": round(answer.seconds, 1),
        "tools": answer.calls,
    }
