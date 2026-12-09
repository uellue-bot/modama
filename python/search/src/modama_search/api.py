"""The search API: the queries of query.py over HTTP. Run with `modama-search serve`.

The database is named by MODAMA_SEARCH_DB (a PostgreSQL connection string). Part F
(who may see what) is not built yet: run it only behind the management interface's
login and only on test data (docs/search/design.md, S7).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse

from . import query

app = FastAPI(title="Modama search", version="0.0.1")
log = logging.getLogger("modama_search")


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


@app.post("/ask/stream")
def ask_stream(question: str):
    """AI mode as it happens: one JSON object per line (agent.Agent.events), so that a
    page can show the first hits and the answer as it is written."""
    from . import agent

    conn = psycopg.connect(os.environ.get("MODAMA_SEARCH_DB", ""))
    try:
        model = agent.Agent.from_environment(conn)
    except agent.LLMError as e:
        conn.close()
        raise HTTPException(502, f"the language model did not answer: {e}") from None
    except BaseException:
        conn.close()
        raise

    # The connection is the stream's own: a dependency's would be closed before the
    # stream is read
    def lines():
        try:
            for event in model.events(question):
                if event["type"] == "error":
                    event["detail"] = (
                        f"the language model did not answer: {event['detail']}"
                    )
                yield json.dumps(event, ensure_ascii=False, default=str) + "\n"
        except Exception:
            # The status line has gone out: the page learns of the failure from the
            # last line. What failed goes to the log only, not to the page.
            log.exception("AI mode failed while answering")
            failed = {"type": "error", "detail": "the search failed while answering"}
            yield json.dumps(failed) + "\n"
        finally:
            conn.close()

    # X-Accel-Buffering: nginx passes each line on at once instead of collecting them
    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.get("/examples")
def examples():
    """Example questions for the search page's buttons: the lines of the file MODAMA_SEARCH_EXAMPLES names, none without it."""
    name = os.environ.get("MODAMA_SEARCH_EXAMPLES", "")
    if not name:
        return {"examples": []}
    try:
        with open(name, encoding="utf-8") as f:
            lines = [line.strip() for line in f]
    except OSError as e:
        raise HTTPException(
            500, f"cannot read MODAMA_SEARCH_EXAMPLES: {e.strerror}"
        ) from None
    return {
        "examples": [line for line in lines if line and not line.startswith("#")][:12]
    }
