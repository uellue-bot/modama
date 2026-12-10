# Demand and requirements: Modama's data search

Author: Claude (coding agent, agent machine `modama`), from the principal's conclusions of
2026-12-09 and the prototype on branch `crawler`. Principal: @weber. Date: started
2026-12-09. Interviewed: the principal in person (this document's rounds), and from the record:
the prototype's `python/crawler/design/requirements.md` (R1–R48, Q8–Q27),
`requirements-pipeline.md`, `requirements-operations.md` (OP, MA, SU), `stakeholders.md`,
`examples.md` and the decision log in `architecture.md`, all on branch `crawler` at `b97c2958`.

Markers per item: [answered] said or confirmed by the principal; [record] taken from the
prototype, not yet confirmed for this project; [assumed] proposed by the author; [unknown]
listed in 2.2 with what would resolve it; [deferred] listed under open questions with stage
and owner. "Prototype R25" names a requirement of the prototype's `requirements.md`.
On 2026-12-09 the principal confirmed every item still marked [record] or [assumed] in bulk:
"sound good for now, subject to change as we go anyway". The markers are left in place to show
where an item came from.

Status: **draft, after three rounds of the interview (2026-12-09).** Part F and the
private-data barrier (H3, H4) are deferred to a sub-story of their own. Not reviewed by a
person.

Vocabulary: the terms of `/CONTEXT.md`, section "Making data findable" [answered]. Its terms
for the EOSC stack (harvester, warehouse record, matchmaker, …) are replaced once our own
stack has names.

Order of work [answered]: first the test queries (E4); then the recognition core with Tika
and the oracle (parts A, B, C); then index and search (D, E); then the route in the
management interface (G). The back channels (H1, H2) come with C and E.

## What changes against the prototype

The principal's conclusions of 2026-12-09 [answered] override these parts of the prototype's
record:

- **No OAI-PMH, no Dublin Core.** They were there to feed the EOSC warehouse. The schema is
  ours to choose: an existing one where it serves, otherwise specific, documented, versioned
  and reusable. (Overrides prototype R17, R25's OAI-PMH part, R32's `oai_dc` part, R39.)
- **Our own stack instead of crawler + OAI-PMH server + harvester + warehouse + Airflow +
  OpenSearch.** "Overly complicated"; upstream EOSC Data Commons is moving away from it too.
  Upstream is MIT: inspiration and pieces, not a fork. "I don't care about implementation
  details, just that it works robustly, performs well, and is simple as far as that is
  possible and easy to deploy alongside the rest of modama."
- **Tika for metadata extraction as far as possible**, "since that is battle proven for the
  formats it supports"; our own extractors on upstream readers only for formats outside Tika.
  (Refines the prototype's decision of 2026-11-20: recognition stays ours; Tika now the first
  choice for extraction, not "at most".)
- **Separate repositories**: the recognition core `modama-formats`, format collections such as
  `modama-formats-em`; the requirements stay in this repository for now and are split per
  repository later.
- **The search UI is part of the management interface**, a separate search route for now, not
  a stand-alone page. Matchmaker (MIT) is a quarry.
- **The search harness is not upstream's**: a different index structure, prompts, additional
  search tools and facts about the site.

## 1. Demand

### 1.1 Problem and context

- [answered] File search with AI "is very, very nice and useful. We want that, for sure." The
  prototype showed it on ER-C's real data tree (staging, 2026-11-10 to 15).
- [answered] EOSC Data Commons' dataset search "is not 100 % transferable" to a file store: it
  needs a different index structure, harness and prompts, more search tools, and facts about
  the site (for example which microscopes there are).
- [answered] The search is good enough to be used "to stalk and monitor people": access
  barriers and query safeguards are required (part F, a sub-story of its own).
- [record] The data tree: petabytes, millions of files, overwhelmingly static; a messy research
  file system where anything can appear (prototype R10, survey of 2026-10-15).

### 1.2 Current solutions

- [record] The prototype on `crawler`: works end to end, but with a stack the principal calls
  overly complicated (see above).
- [record] Alternatives surveyed in the prototype (`project-split.md` section 6, on branch
  `project-split`): NOMAD Oasis (EM parsing and search, but by upload), Diskover and FSCrawler
  (a file tree indexed in place, without domain formats or multi-file datasets). Nothing
  found that recognises multi-file datasets in place.
- [answered, as a source of inspiration] PaN-Finder ("Photon and Neutron federated knowledge
  finder", OSCARS, lead: European Spallation Source; 2024-10 for 24 months): an AI-powered,
  prompt-based search extending the PaNOSC Data Portal over the data catalogues of European
  photon and neutron facilities; the project page names LLMs, RAG, autoencoders, information
  retrieval and NLP, but no code, models or indexed sources
  (https://oscars-project.eu/projects/pan-finder-photon-and-neutron-federated-knowledge-finder,
  read 2026-12-09). Its likely base is PaNOSC's federated search API
  (`panosc-eu/panosc-federated-search-service`, `SciCatProject/panosc-search-api`, named in a
  PaNOSC sustainability sheet, https://zenodo.org/records/7743914); not verified as
  PaN-Finder's code. Unlike us, it searches facility catalogues, not a file tree in place.
  Its application is public at https://github.com/PaN-Finder/pan-finder (read 2026-12-09, last
  push 2026-07-24; no licence file in that repository, but the project's deliverables
  repository, https://github.com/PaN-Finder/deliverables, README "Licensing", declares all its
  software GPL-3.0 and all content CC BY-SA 4.0; its `frontend/` is MIT from PaNOSC (2020).
  So: ideas freely, no code into our MIT repositories): a search API over
  PostgreSQL combining vector similarity (pgvector, all-MiniLM-L12-v2), full text and
  structured filters, with units in the database (postgresql-unit), fused by Reciprocal Rank
  Fusion; an LLM parses each query into intention, keywords and filters; FastAPI with SSE
  streaming, a React frontend, an ingestor. Its `benchmark/` is the closest to our E4: query
  sets by domain experts and synthetic ones (by author, facility, instrument, units, filters,
  "no intention"), each query with a target and the rank it should reach; a score per
  configuration (RRF parameters, prompt versions), with plots of the trend over runs.
- [answered] Multi-file dataset recognition "we did pretty well in the prototype … a pretty
  unique capability".
- [unknown] How people find data today without the search (folder names, colleagues, the
  ELN): prototype Q26, not answered then either.

### 1.3 Benefits

- [answered] Mostly finding one's own data by specific criteria that "would be a PAIN to
  specify in find, grep, traditional searches … Essentially why people use AI!" Example: the
  first useful query the principal ran on the prototype, "right on the money"
  (`uellue-bot/modama#2`): a person's latest PowerPoint decks on one topic, newest first,
  with what tells the versions apart (`examples.md`, E1).
- [unknown] No figure for time saved yet.

### 1.4 Users

- [answered] Search users: everyone with an account; about 90 people at the start.
- The personas are in `stakeholders.md`. [record] from the prototype, to confirm: operator,
  maintainer (people and coding agents), search user. [assumed] new: the owner of data in the
  tree, whose files others can find (part F).

## 2. Requirements

Priorities: **must** for the first version that replaces the prototype, **should** soon
after, **later** kept in mind. IDs by part: A recognition, B extraction, C the oracle, D index,
E search, F access and safeguards, G management interface, H feedback and the private-data
barrier, X across parts.

### Part A: Recognition of datasets

- **A1** [answered] Multi-file dataset recognition is our own project, its core in a
  repository separate from Modama (`modama-formats`).
- **A2** [answered] We follow XDG MIME (shared-mime-info), with our own extensions and
  mechanisms where it does not suffice.
- **A3** [answered] Format recognition and extraction can be spread over several repositories:
  at least `modama-formats-em` (prototyped); more to come, office formats among them.
- **A4** [answered: they hold in bulk and are questioned again one by one when built] The
  prototype's requirements on recognition: per-deployment selection and exclusion (R1, R33, R34), separate development of
  collections (R2, R3), deployment tests (R4), cross-talk detection (R5), anchor independent of
  order (R6), a live read-write file system (R7), explainability (R9), stray files reported
  (R22), what recognition sees (R35), severity model (R36), large trees collapsed (R11), time
  limits on probes (R12), MIME-type strings for dataset types (R25 without OAI-PMH), the search
  goals (R30, R31: no flooding, no missing).

### Part B: Metadata extraction

- **B1** [answered] Tika as far as possible, for the formats it supports.
- **B2** [answered] Formats outside Tika: our own extractors on upstream file readers, for now.
  Whether we write our own readers later is open (question for later).
- **B3** [answered] Inputs may be hostile: "a pretty open file system where we may encounter
  anything, incl hostile data/files or even users". Upstream readers are of mixed quality and
  often not hardened, unlike Tika. [record] prototype R23 (a failing reader does not take the
  run down), R24 (a compromised reader cannot modify data, reach the network or persist).
- **B4** [answered] The extracted metadata is also useful for the browsing tool of the
  management interface: it must be available to it (part G).
- **B5** [answered, in bulk as A4] Re-extraction when the code that produced a result may have changed, derived
  from the installation (prototype R44), and its visibility (R45).

### Part C: The oracle

- **C1** [answered] A command-line tool that recognises and extracts without an index, for
  tests and demos: "very nice and useful … We keep that." How it relates to the tool that
  feeds the index is not a requirement. [answered, in bulk as A4] prototype R40 (usable without shell tricks,
  records with their diagnostics).

- **C2** [answered] The oracle's output is JSON Lines, one record per dataset, with a version
  in the format and a short description of it; it stays readable for people and works well
  piped into `less`. Command `modama-formats records <path>`, package `modama_formats`,
  entry-point group `modama.formats`.
- **C3** [answered] Tika: for now its own server (container) that the core reaches over HTTP;
  without one, the oracle still works and leaves Tika's part out with a note. Later: a tool that
  runs fully self-contained, or where the Tika endpoint can be named, with a fallback.

### How the core is built [answered, 2026-12-09]

A port of the prototype, not new code: its parts brought over one by one and trimmed (MIME,
walk and grouping, the format interface, selection, extraction with time limits, extractor
identity, the test plugin, the oracle), without OAI-PMH, database or server; new readable
commits that name the prototype's commit, not its history. The common formats stay in
`modama-formats` for now, the electron microscopy formats go to `modama-formats-em`; "we
re-shuffle before the real release". Python 3.14, which stays supported longer. Work goes to
branches and draft pull requests on the bot's forks; the principal merges upstream.

### Part D: The index

- **D1** [answered] Incremental: identify changed datasets or metadata and merge only these
  into the index, since "the total number of datasets is in the million range and
  overwhelmingly static".
- **D2** [answered] Schema: an existing one as far as it serves us; otherwise specific,
  documented, versioned, reusable.
- **D3** [answered] Robust, performs well, simple, easy to deploy alongside the rest of Modama.
- **D4** [answered, in bulk as A4] prototype R42 (schema changes in place), R10 (scale), R43
  (CPU budget), R41 (fast turn-around for a path, a format, a subtree).

### Part E: The search

- **E1** [answered] AI search over files is a must.
- **E2** [answered] Index structure, harness and prompts, and search tools fit a file store,
  not a dataset catalogue; the LLM gets facts about the site (instruments, …). [record]
  prototype SU1, SU2 (R46), SU6 (lists and counts by aggregation), SU7 (the site's vocabulary).
- **E3** [answered] Embeddings: which model, and whether at all, is decided by how well test
  queries are served. Grace Hopper can afford expensive models (compute, GPU memory) and
  large texts into large embeddings, if that improves results.
- **E4** [answered] "In the end, I want to judge by how well test queries are served." A set
  of test queries with what counts as a good answer comes first (see 2.1 and `examples.md`).
- **E6** [answered] Test queries are easy to add, to try out (also on a staging deployment with
  real data), and don't get tangled. How they are stored is open.
- **E7** [answered] The search page offers example queries as buttons, as matchmaker did, so
  that we and new users can try it out and discover what it can do.
- **E5** [answered] The test queries start from what we have: the principal's logged chat
  questions and the demo questions of the prototype (its E10–E15, P6, P10), judged by the
  principal, and grow iteratively: "a long journey, probably never finished per se".
- **E8** [answered, 2026-12-10] If embeddings come, then beside the full-text search, not
  instead of it: together they retrieve a varied set of candidates from the many files and
  datasets, which a second, more expensive step narrows down and ranks (two-stage
  retrieval: candidate retrieval, then re-ranking). The first step must be wide and varied
  rather than precise.
- **E9** [answered, 2026-12-10] Test queries whose words differ from the data's (German and
  English, abbreviations, plurals, typos, content described in other words), and a sample
  tree varied enough to hold their targets, so that full text, full text with stemming and
  typo matching, and hybrid search can be compared (`examples.md`, E15 onwards). The sample
  tree is too small and uniform to decide on embeddings (E3); that needs real data (part F).

### Part F: Access and safeguards — placeholder

- **F1** [answered] File access barriers are enforced: "we absolutely need to enforce file
  access barriers".
- **F2** [answered] Safeguards on which queries are allowed and what they return, against
  stalking and monitoring people; "in some cases restricting results to the user themselves
  and/or to files in projects they are involved with".
- [deferred] The whole of part F is clarified separately (the principal's sub-story).

### Part G: Management interface

- **G1** [answered] The search integrates with the management web interface
  (`mgmtinterface-ui`): a separate search route for now; the general GUI overhaul later
  decides the rest. We take what we like from matchmaker (MIT).
- **G2** [answered] The extracted metadata is shown in the interface's data browser (B4).

### Part H: Feedback and the private-data barrier

- **H1** [answered] A browsing tool for improving and troubleshooting, "sth in the
  direction" of the prototype's `modama-chain browse`; in particular: comment on a specific
  dataset so that it reaches the maintainer (an agent) as a TODO item. "Not set on the
  implementation, but I'd like that kind of back channel."
- **H2** [answered] The search has a back channel too: make issues, test cases and fixes out
  of specific queries.
- **H3** [answered] Live user data is private and cannot be processed by Anthropic; yet
  analysing the live deployment was "the single best source" for missing dataset types and
  misbehaviour. A gateway in between anonymises it; one idea: a local LLM that keeps format
  and layout but replaces names, contents, dates and specifics in paths and metadata.
  [deferred] together with F.
- **H4** [answered] Troubleshooting a deployment by an agent while the private-data barrier
  holds: possibly an MCP server that lets the agent look around, troubleshoot and apply fixes
  on a staging deployment without seeing protected information. "It is not super super
  sensitive info, so an accident is no drama, but wholesale access is not OK." [deferred]
  together with F.
- **H5** [answered] Test data: look whether Tika's test files give a better basis; our formats
  are sometimes arcane. For the basics, a generated folder; once that works, more complex real
  data. [record] The prototype's decisions on test data hold as the starting point
  (`python/crawler/design/testing.md` on branch `crawler`, T1–T7): representative files are
  real files from the wild or generated by the library that writes the format in practice
  (h5py, tifffile, zarr-python, nbformat), never by our own code; reproducers for broken input
  are the only exception; synthetic files test only the rule engine; per-format tests never
  download; fixtures at most 100 KB, each with a licence and a validity entry; reproducers
  from production data are scrubbed and reviewed; one expectation file per deployment serves
  both tests on a snapshot and monitoring. The principal can clear parts of the tree that they control for tests;
  how to set that up is a separate issue, later.

### 2.1 Use scenarios

[record] from the prototype, to re-walk against the new stack: the operator's morning after
(P1), the maintainer fixing a failing format (P4), the search user finding their own work
(P6), a colleague's acquisitions by instrument or kind (P10), "my file is missing" (P11).
[assumed] new: a maintainer turns a search query into a test case (H2); a data owner checks
what others can find about them (F).

### 2.2 Demand uncertainties

- [unknown] Which embedding model, if any (E3): resolved by the test queries.
- [unknown, first measurement done] How far Tika covers our formats (B1). On 2026-12-09, Apache
  Tika 4.3.0 (`apache/tika:4.3.0-full`, its server's `/rmeta/text`) and the prototype's oracle
  (`modama-crawler records`, branch `crawler` at `b97c2958`) read the same 127 test files of
  `modama-formats-common` and `modama-formats-em`:
  - Office documents and PDF: Tika finds the same type for 20 of 21 files, more metadata for
    the OOXML and PDF files, and their text; it handles the encrypted and truncated files with
    a reported exception, without failing. The prototype is not better here.
  - Images: same types; Tika has more EXIF for a camera JPEG (159 keys against 42 lines), the
    prototype far more for microscope TIFFs (FEI 154 against 25, ImageJ 289 against 27), from
    the vendors' private tags. Tika runs OCR (Tesseract) on every image by default.
  - HDF5, NeXus, HyperSpy: Tika reports `application/x-hdf` (HDF4's type) and no metadata (its
    `EmptyParser`); the prototype reads the group and attribute tree. Whether Tika's scientific
    module would do better was not checked.
  - Electron microscopy (DM3/DM4, MRC, K2IS, Merlin, blockfile, Direct Electron): Tika knows
    none of them (`application/octet-stream` or `text/plain`, no metadata); the prototype reads
    all.
  - Notebooks, Python, TOML, reStructuredText, Quantum Espresso XML: Tika sees generic JSON or
    text; the prototype names the type and reads some metadata.
  - Multi-file datasets: Tika reads file by file; 57 of the 127 files are members of a dataset
    the prototype groups (frames, sidecars, headers with raw files).
  So: Tika for office documents, PDF and the generic metadata of images; our extractors on
  upstream readers for HDF5 and its family, electron microscopy, notebooks and vendor tags of
  microscope images; recognition and grouping stay ours. Counts compare our metadata lines
  with Tika's own keys (not its `tk:` keys), a rough measure. Not yet measured: time per file,
  hostile files, a part of the real tree.
- [unknown] Where upstream EOSC Data Commons goes (a hybrid search in Postgres on an unmerged
  branch, 2026-12-09): matters only for what we take from it.

### 2.3 Interfaces with existing systems

- [answered] Embeddings and the language model are reached over the network: Grace Hopper
  and Blablador. "We control all that and set it up as needed."
- [answered] Language models only from providers approved for the institute's data, such as
  Blablador (FZJ) or a model of our own on Grace Hopper; nothing outside FZJ.
- Not asked yet: the management interface (login, the data browser), the permissions service,
  the storage (part F).

### 2.4 Operating conditions

- [answered] Runs next to Modama's services, from `deploy/`'s compose files.

### 2.5 Availability and reliability

- [answered] Nothing critical depends on the search: down or wrong is "only annoyance, no harm
  per se". Wrong results are noticed through the test queries (E4) and the back channel (H2).
  What part F protects (access barriers) is the exception and is settled there.

### 2.6 Performance

- **X1** [answered] Freshness: a change in the data tree is in the search within a day at
  most; "faster is better". The goal later: changes from inotify, reflected in the index
  within seconds. "Step by step!"
- [answered] About 90 search users at the start (1.4).
- [record] Millions of datasets, overwhelmingly static (D1, prototype R10).

### 2.7 Testing, installation and service

- [answered] Operated by the principal and Modama's collaborators until it is stable; the
  hand-over to the admin colleagues comes later.

### 2.8 Portability and distribution

- [answered, to be reviewed when we get to that stage] The format collections are published on
  PyPI; the services as container images under `ghcr.io/modama-rdm/`, like the rest of
  `deploy/`.

### 2.9 Jurisdictions

- [answered] Licences: the format collections are MIT (`modama-formats`,
  `modama-formats-em`). Code and data taken from RosettaSciIO are kept clearly separated and
  attributed, under its current licence (GPL), which is stated where they are. RosettaSciIO is
  relicensing to BSD: an overwhelming majority of its contributors have agreed, one or two
  have not replied, no objection so far; treated as a question of time.
- [answered] Language models stay within FZJ (2.3).

### 2.10 Lifetime and decommissioning

- [answered] The index is derived data and can be recreated; that is "a bit expensive, takes
  about a night after optimizations". Links in answers point to canonical paths and promise
  nothing beyond that.
- [answered] No end date: "The system itself will be operated and improved continuously."

### 2.11 Safety and risks

- **X2** [answered] The search only reads the data tree, never writes to it.
- **X3** [answered] It will probably have to read with elevated privileges at some point; then
  it is our job to keep the access barriers, "like we do in other parts of modama. File system
  always has the last word." (Part F.)
- [answered] Hostile files and users are possible (B3).
- [answered] The principal is one of the storage's admins and can authorise reading it.

### 2.12 Applicable standards

- [answered] XDG MIME (shared-mime-info) for recognition (A2); an existing metadata schema
  where it serves (D2). Which schema: open.
- [answered] The glossary is `/CONTEXT.md`.

## Release

Decides and signs off: @weber [answered]. Builds: @weber, Modama's collaborators and coding
agents [answered]. Pays: "our job and we have budget" [answered]. Funding to credit: the RDM
Challenge and EOSC Data Commons, both [answered]. Owns the data tree it reads: its admins,
@weber among them, who can authorise reading [answered].

## Open questions

- Which metadata schema the index uses (D2, 2.12): for the build of part D, decided with
  examples of records.
- How much faster than a day the freshness gets, and when (X1): step by step, after the first
  version.

- Part F (access and safeguards) and the private-data barrier (H3, H4): for @weber, a
  separate sub-story, stage to be set.
- Own file readers instead of upstream ones (B2): for @weber, later.
- Setting up a cleared part of the tree for tests (H5): for @weber, "when we get there".
