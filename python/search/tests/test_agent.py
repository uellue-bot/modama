"""AI mode (agent.py) against a stand-in language model in this process: the tool loop, the fallback, the settings.

The test against the real model is the benchmark (`modama-search benchmark --ai`), which
needs the key and is run by hand.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import dsn_of
from fastapi.testclient import TestClient
from modama_search import agent, api, benchmark, indexer


class StandIn(BaseHTTPRequestHandler):
    """An OpenAI-compatible /chat/completions that plays a script: the answers in turn, by model."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.headers.get("Authorization"), body))
        script = self.server.scripts.get(body["model"])
        if script is None:
            self.send_response(503)
            self.end_headers()
            return
        message = script.pop(0)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta in deltas(message):
            out = {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(out)}\n\n".encode())
        if message.get("cut"):
            return  # the stream ends without its end marker, as when a proxy cuts it
        self.wfile.write(
            b": a comment, as servers send to keep the line open\n\ndata: [DONE]\n\n"
        )

    def log_message(self, *args):
        pass


def deltas(message: dict) -> list[dict]:
    """A message in the pieces a streaming model sends: its reasoning, the text in two
    halves, each tool call's id and name first, then its arguments in two halves."""
    out = [{"role": "assistant", "content": ""}, {"reasoning": "Let me think."}]
    text = message.get("content") or ""
    half = len(text) // 2
    out += [{"content": text[:half]}, {"content": text[half:]}]
    for i, c in enumerate(message.get("tool_calls") or []):
        args = c["function"]["arguments"]
        half = len(args) // 2
        out.append(
            {
                "tool_calls": [
                    {
                        "index": i,
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["function"]["name"]},
                    }
                ]
            }
        )
        out.append(
            {"tool_calls": [{"index": i, "function": {"arguments": args[:half]}}]}
        )
        out.append(
            {"tool_calls": [{"index": i, "function": {"arguments": args[half:]}}]}
        )
    return out


@pytest.fixture
def llm():
    server = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    server.scripts, server.requests = {}, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def call(name: str, **arguments) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": f"call-{name}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


def say(text: str) -> dict:
    return {"role": "assistant", "content": text}


@pytest.fixture
def indexed(conn, formats, sample):
    indexer.index(conn, str(sample), formats)
    return conn


@pytest.fixture
def settings(llm, tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text("secret-key\n")
    monkeypatch.setenv(
        "MODAMA_SEARCH_LLM_URL", f"http://127.0.0.1:{llm.server_address[1]}/v1"
    )
    monkeypatch.setenv("MODAMA_SEARCH_LLM_KEY_FILE", str(key))
    monkeypatch.setenv("MODAMA_SEARCH_LLM_MODELS", "large,fast")
    monkeypatch.delenv("MODAMA_SEARCH_SITE", raising=False)


def test_the_tools_run_and_their_results_reach_the_model(indexed, llm, settings):
    llm.scripts["large"] = [
        call(
            "search",
            person="Ada Example",
            types=["application/vnd.openxmlformats-officedocument.presentationml."],
            order="newest",
        ),
        say(
            "The newest deck is `/adhoc/rdm-challenge/ada-example/modama-gui/midterm-review-v0.1.pptx`."
        ),
    ]
    answer = agent.Agent.from_environment(indexed).ask("Ada's latest decks?")
    assert answer.model == "large"
    assert answer.calls == [
        {
            "tool": "search",
            "arguments": {
                "person": "Ada Example",
                "types": [
                    "application/vnd.openxmlformats-officedocument.presentationml."
                ],
                "order": "newest",
            },
        }
    ]
    auth, second = llm.requests[1]
    assert auth == "Bearer secret-key"
    result = json.loads(second["messages"][-1]["content"])
    assert result["total"] == 3
    assert result["hits"][0]["path"].endswith("midterm-review-v0.1.pptx")
    # What the index holds is in the instructions
    assert '"datasets":' in second["messages"][0]["content"]


def test_the_next_model_when_one_fails(indexed, llm, settings):
    llm.scripts["fast"] = [say("Nothing found.")]  # "large" answers 503
    answer = agent.Agent.from_environment(indexed).ask("Anything by Dora Nobody?")
    assert (answer.model, answer.text) == ("fast", "Nothing found.")


def test_all_models_failing_is_an_error(indexed, llm, settings):
    with pytest.raises(agent.LLMError, match="large: HTTP 503.*fast: HTTP 503"):
        agent.Agent.from_environment(indexed).ask("?")


def test_a_bad_tool_call_is_told_to_the_model(indexed, llm, settings):
    bad = call("aggregate", by="shoe_size")
    broken = call("search")
    broken["tool_calls"][0]["function"]["arguments"] = "{not json"
    llm.scripts["large"] = [bad, broken, call("nonesuch"), say("Sorry.")]
    answer = agent.Agent.from_environment(indexed).ask("?")
    results = [
        json.loads(m["content"])
        for m in llm.requests[-1][1]["messages"]
        if m["role"] == "tool"
    ]
    assert results[0] == {
        "error": "by is one of type, format, owner, folder, year, creator"
    }
    assert results[1]["error"].startswith("JSONDecodeError")
    assert results[2] == {"error": "no tool nonesuch"}
    assert answer.text == "Sorry."


def test_a_model_that_never_stops_calling_tools_is_made_to_answer(
    indexed, llm, settings
):
    llm.scripts["large"] = [call("facts") for _ in range(agent.MAX_ROUNDS)] + [
        say("Done.")
    ]
    answer = agent.Agent.from_environment(indexed).ask("?")
    assert answer.text == "Done." and len(answer.calls) == agent.MAX_ROUNDS
    assert llm.requests[-1][1]["messages"][-1] == {
        "role": "user",
        "content": "Answer now with what you have found.",
    }


def test_without_a_key_file(indexed, monkeypatch):
    monkeypatch.delenv("MODAMA_SEARCH_LLM_KEY_FILE", raising=False)
    with pytest.raises(agent.LLMError, match="MODAMA_SEARCH_LLM_KEY_FILE"):
        agent.Agent.from_environment(indexed)


def test_the_key_is_never_in_an_error(indexed, llm, settings):
    with pytest.raises(agent.LLMError) as e:
        agent.Agent.from_environment(indexed).ask("?")
    assert "secret-key" not in str(e.value)


def test_ask_over_http(indexed, llm, settings, monkeypatch):
    monkeypatch.setenv("MODAMA_SEARCH_DB", dsn_of(indexed))
    llm.scripts["large"] = [call("facts"), say("53 datasets.")]
    client = TestClient(api.app)
    found = client.post("/ask", params={"question": "How many?"}).json()
    assert found["answer"] == "53 datasets." and found["tools"] == [
        {"tool": "facts", "arguments": {}}
    ]
    llm.scripts.clear()
    assert client.post("/ask", params={"question": "?"}).status_code == 502


def test_scoring_an_answer(indexed):
    queries = {q["id"]: q for q in benchmark.load()}
    e1 = queries["E1"]
    right = "midterm-review-v0.1.pptx, then kickoff-v0.2.pptx, then kickoff-v0.1.pptx"
    wrong = "kickoff-v0.1.pptx, kickoff-v0.2.pptx, midterm-review-v0.1.pptx"
    assert benchmark.score_answer(indexed, e1, right).score == 1.0
    assert benchmark.score_answer(indexed, e1, wrong).score == 0.5
    assert benchmark.score_answer(indexed, e1, "Nothing.").score == 0.0
    e11 = queries["E11"]
    assert benchmark.score_answer(indexed, e11, "Nothing found.").score == 1.0
    assert (
        benchmark.score_answer(
            indexed, e11, "See `/projects/thin-films/cleo-test/2024/old-fit.npy`"
        ).score
        == 0.0
    )


def test_the_events_as_they_happen(indexed, llm, settings):
    llm.scripts["large"] = [
        call("search", person="Ada Example", order="newest"),
        say("Three decks, newest first."),
    ]
    events = list(agent.Agent.from_environment(indexed).events("Ada's decks?"))
    assert [e["type"] for e in events] == ["model", "search", "text", "text", "done"]
    search = events[1]
    assert search["arguments"] == {"person": "Ada Example", "order": "newest"}
    assert search["result"]["total"] >= 3
    assert len(search["result"]["hits"]) == agent.GLIMPSE
    assert set(search["result"]["hits"][0]) == {
        "path",
        "type",
        "modified",
        "description",
    }
    assert (
        "".join(e["text"] for e in events if e["type"] == "text")
        == "Three decks, newest first."
    )
    assert events[-1]["answer"] == "Three decks, newest first."


def test_the_events_start_over_with_the_next_model(indexed, llm, settings):
    llm.scripts["fast"] = [say("Nothing found.")]  # "large" answers 503
    events = list(agent.Agent.from_environment(indexed).events("?"))
    assert [(e["type"], e.get("model")) for e in events] == [
        ("model", "large"),
        ("model", "fast"),
        ("text", None),
        ("text", None),
        ("done", "fast"),
    ]


def test_ask_streamed_over_http(indexed, llm, settings, monkeypatch):
    monkeypatch.setenv("MODAMA_SEARCH_DB", dsn_of(indexed))
    llm.scripts["large"] = [call("facts"), say("53 datasets.")]
    client = TestClient(api.app)
    with client.stream("POST", "/ask/stream", params={"question": "How many?"}) as r:
        assert r.headers["content-type"] == "application/x-ndjson"
        assert r.headers["x-accel-buffering"] == "no"
        events = [json.loads(line) for line in r.iter_lines() if line]
    assert events[1] == {
        "type": "search",
        "tool": "facts",
        "arguments": {},
        "result": {"datasets": 53},
    }
    assert events[-1]["type"] == "done" and events[-1]["answer"] == "53 datasets."
    llm.scripts.clear()
    with client.stream("POST", "/ask/stream", params={"question": "?"}) as r:
        last = json.loads(list(r.iter_lines())[-1])
    assert last["type"] == "error" and last["detail"].startswith(
        "the language model did not answer: large: HTTP 503"
    )


def test_ask_streamed_without_a_key_file(indexed, monkeypatch):
    monkeypatch.setenv("MODAMA_SEARCH_DB", dsn_of(indexed))
    monkeypatch.delenv("MODAMA_SEARCH_LLM_KEY_FILE", raising=False)
    r = TestClient(api.app).post("/ask/stream", params={"question": "?"})
    assert r.status_code == 502


def test_an_answer_that_breaks_off_goes_to_the_next_model(indexed, llm, settings):
    llm.scripts["large"] = [{**say("Half an ans"), "cut": True}]
    llm.scripts["fast"] = [say("Nothing found.")]
    events = list(agent.Agent.from_environment(indexed).events("?"))
    assert [(e["type"], e.get("model")) for e in events] == [
        ("model", "large"),
        ("text", None),
        ("text", None),
        ("model", "fast"),
        ("text", None),
        ("text", None),
        ("done", "fast"),
    ]


def test_a_failure_while_streaming_ends_the_stream_with_an_error(
    indexed, llm, settings, monkeypatch
):
    def broken(self, name, args):
        raise RuntimeError("the database went away: host=secret-place")

    monkeypatch.setenv("MODAMA_SEARCH_DB", dsn_of(indexed))
    monkeypatch.setattr(agent.Agent, "_tool", broken)
    llm.scripts["large"] = [call("facts")]
    with TestClient(api.app).stream(
        "POST", "/ask/stream", params={"question": "?"}
    ) as r:
        last = json.loads(list(r.iter_lines())[-1])
    # What failed stays in the log
    assert last == {"type": "error", "detail": "the search failed while answering"}
