"""Command line: `index` (bring the index up to date), `search`, `aggregate`, `serve`, `benchmark`.

The database is named by MODAMA_SEARCH_DB, a PostgreSQL connection string such as
`postgresql://search@localhost/search`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from datetime import datetime
from importlib import resources
from pathlib import Path

import psycopg

from . import indexer, query

log = logging.getLogger("modama_search")


def _connect() -> psycopg.Connection:
    dsn = os.environ.get("MODAMA_SEARCH_DB")
    if not dsn:
        log.error("MODAMA_SEARCH_DB names no database (a PostgreSQL connection string)")
        raise SystemExit(2)
    return psycopg.connect(dsn)


def _formats(args):
    """The enabled formats, with the MIME database built and activated, as `modama-formats records` does."""
    from modama_formats import cli as formats_cli

    _, formats, _ = formats_cli.configure(
        argparse.Namespace(config=args.config, select=None, ignore=None)
    )
    return formats


def cmd_index(args) -> int:
    from modama_formats import selection, tika

    formats = _formats(args)
    config = selection.load_config(args.config)
    server = tika.from_environment()
    with _connect() as conn:
        indexer.create(conn)
        done = indexer.index(conn, args.root, formats, config, server)
    for path, text in done.warnings:
        log.warning("%s: %s", path, text)
    print(done)
    return 0


def _filters(args) -> query.Filters:
    return query.Filters(
        words=" ".join(args.words),
        types=tuple(args.type or ()),
        format=args.format or "",
        folder=args.folder or "",
        person=args.person or "",
        after=datetime.fromisoformat(args.after) if args.after else None,
        before=datetime.fromisoformat(args.before) if args.before else None,
    )


def cmd_search(args) -> int:
    with _connect() as conn:
        found = query.search(conn, _filters(args), args.order, args.limit)
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return 0


def cmd_aggregate(args) -> int:
    with _connect() as conn:
        found = query.aggregate(conn, _filters(args), args.by)
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return 0


def cmd_ask(args) -> int:
    from . import agent

    with _connect() as conn:
        try:
            answer = agent.Agent.from_environment(conn).ask(" ".join(args.question))
        except agent.LLMError as e:
            log.error("%s", e)
            return 1
    print(answer.text)
    log.info(
        "%s, %.1f s; tools: %s",
        answer.model,
        answer.seconds,
        "; ".join(
            f"{c['tool']} {json.dumps(c['arguments'], ensure_ascii=False)}"
            for c in answer.calls
        ),
    )
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    _connect().close()  # fail early, with the message, if there is no database
    uvicorn.run("modama_search.api:app", host=args.host, port=args.port)
    return 0


def cmd_benchmark(args) -> int:
    from . import benchmark

    with tempfile.TemporaryDirectory(prefix="modama-search-sample-") as tmp:
        root = Path(tmp) / "tree"
        from modama_formats_common import sampletree

        if sampletree.main([str(root)]) != 0:
            return 1
        formats = _formats(args)
        with _connect() as conn:
            indexer.create(conn)
            indexer.index(conn, str(root), formats)
            if not args.ai:
                results = benchmark.run(conn, benchmark.load())
            else:
                from . import agent

                try:
                    ai = agent.Agent.from_environment(conn)
                    if not os.environ.get("MODAMA_SEARCH_SITE"):
                        ai.site = (
                            resources.files(__package__)
                            .joinpath("sample-site.md")
                            .read_text()
                        )
                    answered = benchmark.run_ai(conn, benchmark.load(), ai)
                except agent.LLMError as e:
                    log.error("%s", e)
                    return 1
                results = [r for r, _ in answered]
                if args.show:
                    for r, a in answered:
                        print(f"## {r.id} {r.question}\n\n{a.text}\n")
                        print(
                            f"({a.model}, {a.seconds:.1f} s; tools: "
                            + "; ".join(
                                f"{c['tool']} {json.dumps(c['arguments'], ensure_ascii=False)}"
                                for c in a.calls
                            )
                            + ")\n"
                        )
    print(benchmark.report(results))
    return 0 if all(r.score == 1.0 for r in results) or not args.strict else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modama-search", description=__doc__.split("\n")[0]
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="modama-formats' TOML file of formats and exclusions",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "index", help="walk a data tree and bring the index up to date with it"
    )
    p.add_argument("root", help="the data tree's root")
    p.set_defaults(func=cmd_index)

    def filter_args(p):
        p.add_argument(
            "words", nargs="*", help='words to find ("exact phrase", -excluded, or)'
        )
        p.add_argument(
            "--type",
            action="append",
            help="MIME type, or a prefix ending in / or . (repeatable)",
        )
        p.add_argument("--format", help="collection/format, or a collection")
        p.add_argument("--folder", help="only below this folder")
        p.add_argument(
            "--person",
            help="a person's name: in paths, owners, the files' metadata and text",
        )
        p.add_argument("--after", help="modified at or after (ISO date)")
        p.add_argument("--before", help="modified before (ISO date)")

    p = sub.add_parser("search", help="search the index; prints the hits as JSON")
    filter_args(p)
    p.add_argument("--order", choices=list(query.ORDERS), default="relevance")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("aggregate", help="count the matches by a field; prints JSON")
    filter_args(p)
    p.add_argument("--by", choices=list(query.GROUPS), required=True)
    p.set_defaults(func=cmd_aggregate)

    p = sub.add_parser("serve", help="serve the search API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7660)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser(
        "benchmark",
        help="index the sample data tree into the database and score the test queries",
    )
    p.add_argument(
        "--strict", action="store_true", help="exit 1 unless every query scores 1"
    )
    p.add_argument(
        "--ai",
        action="store_true",
        help="ask AI mode the questions and score its answers (needs the language model's settings)",
    )
    p.add_argument("--show", action="store_true", help="with --ai: print every answer")
    p.set_defaults(func=cmd_benchmark)

    p = sub.add_parser("ask", help="ask AI mode a question; prints its answer")
    p.add_argument("question", nargs="+")
    p.set_defaults(func=cmd_ask)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(message)s"
    )
    return args.func(args)
