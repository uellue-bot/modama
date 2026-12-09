# modama-search

The index of the datasets in Modama's data tree, and the search over it. Early: the
index, its searches, AI mode (a language model with the searches as tools), an HTTP API
and a benchmark of the test queries exist; the route in the management interface and
who may see what (`docs/search/requirements.md`, part F) do not yet. Run it on test
data only.

Requirements, design and test queries: `docs/search/` at the top of this repository.

## Try it

Python 3.14, [modama-formats](https://github.com/modama-rdm/modama-formats) with its
common formats (and modama-formats-em, for electron microscopy), and a PostgreSQL
database it may create tables in:

```bash
pip install -e path/to/modama-formats -e path/to/modama-formats/common -e .
export MODAMA_SEARCH_DB=postgresql://search@localhost/search

python -m modama_formats_common.sampletree /tmp/sample/tree   # a made-up data tree
modama-search index /tmp/sample/tree     # walk it; again later: only what changed
modama-search search RDM challenge --person "Ada Example" --order newest
modama-search aggregate --type application/x-npy --by year
modama-search serve                      # the API on 127.0.0.1:7660: /search, /aggregate, /dataset, /facts, /ask, /ask/stream
modama-search benchmark                  # score the test queries on the sample tree

# AI mode: an OpenAI-compatible endpoint (default Blablador) and a file with its key
export MODAMA_SEARCH_LLM_KEY_FILE=~/.config/modama/blablador.key   # mode 600
modama-search ask "Find Ada Example's latest slides on the RDM challenge"
modama-search benchmark --ai --show      # AI mode answers the test queries; scored
```

AI mode's settings: `MODAMA_SEARCH_LLM_URL` (default Blablador's),
`MODAMA_SEARCH_LLM_MODELS` (tried in order, default `alias-large,alias-fast`),
`MODAMA_SEARCH_SITE` (a Markdown file with facts about the site: instruments and what
people call them, folder conventions; `src/modama_search/sample-site.md` is the sample
tree's).

`/ask` answers with JSON once the answer is complete. `/ask/stream` sends one JSON
object per line as AI mode works, for the portal's search page: each search the model
runs, with its first hits, then the answer piece by piece (`Agent.events` in
`src/modama_search/agent.py` lists the kinds).

`index` reads the files of datasets that are new or changed only; a second run over an
unchanged tree reads none. With `MODAMA_FORMATS_TIKA_URL` naming a Tika server, office
documents and PDFs also get Tika's metadata and text.

## Tests

```bash
pip install -e '.[test]'
pytest
```

They start a PostgreSQL server of their own (`pytest-postgresql`), which needs the
server's programs installed (Debian: `postgresql`). `tests/test_benchmark.py` runs every
test query of `src/modama_search/queries.toml` against the sample tree.
