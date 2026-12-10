# Design: the index and the search

Status: **proposal**, written by a coding agent (agent machine `modama`) on 2026-12-09 from
`requirements.md`; the leans below are the agent's, not decided. Not reviewed by a person.
Questions for the principal are in the working tracker (`uellue-bot/modama`, issue
"Search: decisions for the index and the search").

## For people: the proposal in short

- **One service, `modama-search`, in this repository** (`python/search/`), next to the other
  services of `deploy/`. It walks the data tree with modama-formats, keeps the records in
  **PostgreSQL**, and answers searches. No harvester, no warehouse, no Airflow, no OpenSearch.
- **One table of records, searched three ways at once:** words (PostgreSQL's full-text
  search), fields (type, format, owner, folder, dates, the file's own tags), and, if the
  test queries show it helps, meaning (embeddings with pgvector). The rankings are merged
  (Reciprocal Rank Fusion), as PaN-Finder and EOSC's Postgres branch do.
- **AI mode is a language model with tools** over that table: search, count and list by a
  field, describe one dataset, facts about the site. Lists and counts (E7, E8) come from one
  query over all matches, not from repeated top-20 searches.
- **Incremental from the start:** a walk reuses the results of folders and files that did not
  change (the prototype's mechanism); only changed datasets are written to the table.
- **A benchmark before tuning:** the test queries of `examples.md` run against the sample
  data tree and are scored, as PaN-Finder's benchmark does; every change to ranking, prompt
  or model is judged by that score.

## Decisions, with leans

| # | Question | Lean | Strongest argument against |
|---|---|---|---|
| S1 | Where the code lives | `python/search/` in this repository, package `modama-search`; split off later if wanted (requirements: "in the modama repo for now") | The core already lives in its own repository; the search could too |
| S2 | Store and engine | PostgreSQL 17 with pgvector: full text, JSONB fields and vectors in one database, one service to run; Modama already runs PostgreSQL | OpenSearch ranks text better out of the box (BM25, analyzers); PostgreSQL's ranking needs care |
| S3 | Record schema in the table | The record of modama-formats (`modama-formats-record/1`) as JSONB, plus columns for what is filtered on (path, folder, type, format, owner, modified, size) | An existing schema (DataCite, schema.org Dataset) is not used for storage; it can be an export later (requirement D2) |
| S4 | Embeddings | None in the first version; the benchmark decides whether a model helps, and which (requirement E3). If they come, then beside full text as a wide first step, narrowed and ranked by a second (requirement E8). The test queries E15–E21 (other words than the data's) are missed by full text; AI mode finds them on the sample tree only by reading through whole formats | The prototype's demo used embeddings, and AI mode's quality may depend on them |
| S5 | Language model | An OpenAI-compatible endpoint named by the deployment (Blablador, or a model on Grace Hopper); no provider outside FZJ (requirement 2.3) | — |
| S6 | Freshness | A nightly walk as a timer of the service (requirement X1); a walk of one path on demand (prototype R41) | inotify would make it seconds; later, step by step |
| S7 | Who sees what | Until part F is decided: the service is reachable only behind the management interface's login, and its tests and demos run on the sample tree only | Part F decides; nothing with real data before it |
| S9 | Model and speed of AI mode | `alias-large` first, `alias-fast` only if it fails. Measured 2026-12-09 on the sample tree, the 12 test questions, three runs each: `alias-fast` 7.33–7.67 of 12, median 1.6–2.0 s, at most 5.3 s; `alias-large` 12.00 of 12 in every run, median 11.8–13.8 s, at most 79.9 s. `alias-fast` answers too briefly (only the newest of three decks, E1, E2), leaves out creators (E8) and misses the Spectra data (E9). The wait is to be met in the page instead: the hits of the first search shown at once, the answer streamed. Built (`/ask/stream`); one question on Blablador: the first hits after 1.2 s, the first words after 2.3 s, the whole answer after 5 s | Users wait 10 to 80 s for an answer; a faster model that is good enough may appear on Blablador |
| S8 | The test queries | A file of queries with their targets in the sample tree (`examples.md` E1–E13), run by a benchmark command that prints a score per query and in total | — |

## The pieces

1. **Indexer**: `modama-search index` walks the data tree with modama-formats (its library,
   not the command), compares with what the table holds (path, stamp, extractor identity),
   and writes only what changed; datasets that are gone are deleted. One run at a time.
2. **Search API**: an HTTP service (FastAPI, as `mgmtinterface-api`) with `/search` (words,
   fields, ranking), `/aggregate` (counts by a field over all matches), `/dataset` (one
   record), `/facts` (what the index holds: types, formats, counts, last walk), and
   `/ask` (AI mode, streaming).
3. **Benchmark**: `modama-search benchmark` runs the test queries against an index of the
   sample tree and prints the score.
4. **Route in the management interface**: later, after the API (requirement G1).

## Open

- Part F (access barriers, no stalking) changes `/search` and `/ask`: every query will carry
  the user and be limited to what the file system lets them read, and some queries about
  people need limits of their own. The API is built so that this filter has one place.
- The private-data barrier (H3, H4).
