"""AI mode: a language model answers a question with the index's searches as its tools.

The model is reached through an OpenAI-compatible endpoint (Blablador, or one of our
own); only providers approved for the institute's data (requirements 2.3). Settings:

- MODAMA_SEARCH_LLM_URL: the endpoint, default Blablador's
- MODAMA_SEARCH_LLM_KEY_FILE: a file holding the API key (read, never printed)
- MODAMA_SEARCH_LLM_MODELS: models to try in order, default "alias-large,alias-fast"
- MODAMA_SEARCH_SITE: a Markdown file with facts about the site (instruments, groups,
  what people call them), given to the model with every question
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg

from . import query

log = logging.getLogger("modama_search")

DEFAULT_URL = "https://api.helmholtz-blablador.fz-juelich.de/v1"
DEFAULT_MODELS = "alias-large,alias-fast"
MAX_ROUNDS = 8  # tool calls before the model must answer
MAX_RESULT = 20_000  # characters of a tool's result given to the model
TIMEOUT = 120.0

FILTERS = {
    "words": {
        "type": "string",
        "description": "Words to find in paths, names, metadata and text; websearch syntax: "
        '"exact phrase", -excluded, word or word',
    },
    "types": {
        "type": "array",
        "items": {"type": "string"},
        "description": "MIME types, or prefixes ending in / or . "
        "(image/, application/vnd.openxmlformats-officedocument.presentationml.)",
    },
    "format": {
        "type": "string",
        "description": "A format id collection/format (em/dm4, common/pptx) or a collection (em)",
    },
    "folder": {"type": "string", "description": "Only below this folder, /projects/x"},
    "person": {
        "type": "string",
        "description": "A person's name: found in paths, owners, the files' metadata and text",
    },
    "after": {"type": "string", "description": "Modified at or after, ISO date"},
    "before": {"type": "string", "description": "Modified before, ISO date"},
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Find datasets (files, or groups of files that belong together) by words "
            "and fields; returns the total number of matches and the first hits with path, type, "
            "format, modified time, size, owner and a description.",
            "parameters": {
                "type": "object",
                "properties": {
                    **FILTERS,
                    "order": {"type": "string", "enum": list(query.ORDERS)},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "aggregate",
            "description": "Count all matching datasets by one field: use it for lists and counts "
            "(who, how many, which kinds, which years), never repeated searches.",
            "parameters": {
                "type": "object",
                "properties": {
                    **FILTERS,
                    "by": {"type": "string", "enum": list(query.GROUPS)},
                },
                "required": ["by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dataset",
            "description": "The whole record of one dataset by its path: all its metadata and text.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "facts",
            "description": "What the index holds: counts by type, and when it was last brought up to date.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

SYSTEM = """\
You answer questions about the files in a research institute's data storage, a file
system of project and session folders, by searching an index of its datasets. A dataset
is a file, or a group of files that belong together (a detector's header with its frames,
a Zarr store, a Python environment). People ask mostly for their own work: slides,
documents, measurements, by person, topic, type, instrument and date.

Rules:
- Use the tools; answer only from what they return. If nothing is found, say so plainly;
  never invent files, people or contents.
- For lists and counts (who, how many, which), use `aggregate`, which counts all
  matches; do not add up pages of `search`.
- "pptx", "dm4", "npy" and the like are file formats: use `types` or `format`.
  Presentations, documents and spreadsheets are datasets too.
- A person's name goes into `person`, not into `words`.
- Cite every dataset you mention by its path, in backticks, newest first unless asked
  otherwise, with what tells similar ones apart (date, size, title, number of files).
- Say what you could not see (for example: the index holds titles and text of office
  documents, not of images).
- Refer to people by their name, not by a pronoun guessed from it.
- Answer in the language of the question, briefly.

Today is {today}. What the index holds: {facts}
{site}"""


@dataclass
class Answer:
    text: str
    model: str
    calls: list[dict] = field(default_factory=list)
    seconds: float = 0.0


class LLMError(Exception):
    pass


class Agent:
    def __init__(
        self,
        conn: psycopg.Connection,
        url: str,
        key: str,
        models: list[str],
        site: str = "",
    ):
        self.conn, self.url, self.key, self.models, self.site = (
            conn,
            url.rstrip("/"),
            key,
            models,
            site,
        )

    @classmethod
    def from_environment(cls, conn: psycopg.Connection) -> Agent:
        key_file = os.environ.get("MODAMA_SEARCH_LLM_KEY_FILE", "")
        if not key_file:
            raise LLMError("MODAMA_SEARCH_LLM_KEY_FILE names no file with the API key")
        try:
            key = Path(key_file).read_text().strip()
        except OSError as e:
            raise LLMError(
                f"cannot read MODAMA_SEARCH_LLM_KEY_FILE: {e.strerror}"
            ) from None
        site_file = os.environ.get("MODAMA_SEARCH_SITE", "")
        site = Path(site_file).read_text() if site_file else ""
        models = os.environ.get("MODAMA_SEARCH_LLM_MODELS", DEFAULT_MODELS).split(",")
        return cls(
            conn,
            os.environ.get("MODAMA_SEARCH_LLM_URL", DEFAULT_URL),
            key,
            [m.strip() for m in models if m.strip()],
            site,
        )

    def _complete(self, model: str, messages: list[dict]) -> dict:
        body = {"model": model, "messages": messages, "tools": TOOLS, "temperature": 0}
        req = urllib.request.Request(
            self.url + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.load(r)["choices"][0]["message"]
        except urllib.error.HTTPError as e:
            raise LLMError(f"{model}: HTTP {e.code} {e.reason}") from None
        except (
            urllib.error.URLError,
            TimeoutError,
            ValueError,
            KeyError,
            IndexError,
        ) as e:
            raise LLMError(f"{model}: {type(e).__name__}: {e}") from None

    def _tool(self, name: str, args: dict):
        if name == "facts":
            return query.facts(self.conn)
        if name == "dataset":
            found = query.dataset(self.conn, str(args.get("path", "")))
            return found if found is not None else {"error": "no dataset at that path"}
        f = query.Filters(
            words=str(args.get("words", "")),
            types=tuple(args.get("types") or ()),
            format=str(args.get("format", "")),
            folder=str(args.get("folder", "")),
            person=str(args.get("person", "")),
            after=datetime.fromisoformat(args["after"]) if args.get("after") else None,
            before=datetime.fromisoformat(args["before"])
            if args.get("before")
            else None,
        )
        if name == "search":
            order = args.get("order", "relevance")
            limit = max(1, min(int(args.get("limit", 20)), 100))
            return query.search(
                self.conn, f, order if order in query.ORDERS else "relevance", limit
            )
        if name == "aggregate":
            if args.get("by") not in query.GROUPS:
                return {"error": f"by is one of {', '.join(query.GROUPS)}"}
            return query.aggregate(self.conn, f, args["by"])
        return {"error": f"no tool {name}"}

    def ask(self, question: str) -> Answer:
        facts = query.facts(self.conn)
        system = SYSTEM.format(
            today=datetime.now().strftime("%Y-%m-%d"),
            facts=json.dumps(facts, ensure_ascii=False),
            site=("\nAbout this site:\n" + self.site) if self.site else "",
        )
        errors = []
        for model in self.models:
            try:
                return self._ask(model, system, question)
            except LLMError as e:
                log.warning("%s", e)
                errors.append(str(e))
        raise LLMError("; ".join(errors))

    def _ask(self, model: str, system: str, question: str) -> Answer:
        started = time.monotonic()
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ]
        calls: list[dict] = []
        for _ in range(MAX_ROUNDS):
            message = self._complete(model, messages)
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                return Answer(
                    message.get("content") or "",
                    model,
                    calls,
                    time.monotonic() - started,
                )
            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    result = self._tool(name, args if isinstance(args, dict) else {})
                except (ValueError, TypeError) as e:
                    args, result = {}, {"error": f"{type(e).__name__}: {e}"}
                calls.append({"tool": name, "arguments": args})
                text = json.dumps(result, ensure_ascii=False, default=str)[:MAX_RESULT]
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": text}
                )
        messages.append(
            {"role": "user", "content": "Answer now with what you have found."}
        )
        message = self._complete(model, messages)
        return Answer(
            message.get("content") or "", model, calls, time.monotonic() - started
        )
