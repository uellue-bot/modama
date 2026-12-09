# modama-search

The index of the datasets in Modama's data tree, and the search over it. Early: the
index, the searches AI mode will call as tools, an HTTP API and a benchmark of the test
queries exist; AI mode itself, the route in the management interface and who may see
what (`docs/search/requirements.md`, part F) do not yet. Run it on test data only.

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
modama-search serve                      # the API on 127.0.0.1:7660: /search, /aggregate, /dataset, /facts
modama-search benchmark                  # score the test queries on the sample tree
```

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
