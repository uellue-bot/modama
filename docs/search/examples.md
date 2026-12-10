# Acceptance examples: Modama's data search

Concrete situations and the outcome people can observe. Each has an ID, a priority (must,
should, could) and its source; tests and the requirements (`requirements.md`) cite the ID.
Names of people are replaced by `[person]`, `[colleague]`; the record with names stays with
the principal.

## Test queries

The test queries of requirement E4: a question as a user would ask it, and what a good answer
contains. Search quality, and the choice of embeddings, are judged by them. The set starts from
what the prototype collected (E5) and grows with every query that goes wrong, or right in a
surprising way.

Each test query says:

- **Kind**, so that the set covers the ways people ask (after the query sets of PaN-Finder's
  benchmark, `requirements.md` 1.2): own work, by person, by format, by instrument, by date,
  list or count, about the search, nothing there, examples of a kind.
- **Good answer**: what it must contain, as observable as possible.
- **Target**: the datasets a good answer must cite, and how high in the list. The real paths
  are private and stay out of this repository; they are kept with the test data (where:
  open, `requirements.md` H5). Until then a test query is judged by the principal by eye.

Sources: the principal's queries on the prototype's staging, as the search API logged them
(eleven conversations, 2026-11-12 to 14), the exported conversation of 2026-11-14, and the
prototype's walk-through `python/crawler/design/walkthroughs/search-user-finds-own-work.md`
(branch `crawler`). "Prototype E10" names an example of the prototype's `examples.md`.

### Own work

- **E1** (must; kind: own work, by person, by format; `uellue-bot/modama#2`; prototype E10):
  "Hi, can you find [person]'s latest PPTX datasets on the RDM challenge?"
  - Good answer: that person's PowerPoint decks in the RDM Challenge area, newest first, each
    with a link to open it and what tells the versions apart (title, date, number of slides,
    size, subfolder); says that the rest of that person's material there is in other formats
    (Word, PDF, images, a video) rather than PowerPoint; offers how to narrow or widen.
  - Seen on the prototype: exactly this, from two searches.
- **E2** (must; kind: own work, by topic; log 11-14 05:56): "Latest presentation of [person] on
  RDM challenges", without naming the format.
  - Good answer: the newest deck first, as in E1, without being told it is a PowerPoint file;
    never "I search scientific datasets only, not presentations".
  - Seen on the prototype: it called the question out of scope, offered a Word document and a
    video, and listed the decks only after "There should also be pptx datasets?".
- **E3** (should; kind: own work, overview; log 11-14 09:02): "Overview of recent datasets by
  [person]".
  - Good answer: that person's datasets of the last weeks, grouped by kind or project, newest
    first, with counts per group.
  - Seen on the prototype: its first search used generic words ("survey and experimental data").

### By person, format, date

- **E4** (must; kind: by person, by format; log 11-12 14:01): "Find DM4 files by [colleague]".
  - Good answer: that colleague's Gatan DM4 datasets, with the name searched as the creator,
    exactly as asked.
  - Seen on the prototype: one of four searches used a different surname than asked.
- **E5** (must; kind: by format; log 11-14 05:10): "find dm4 please".
  - Good answer: Gatan DigitalMicrograph files in the data tree; "dm4" read as the file format
    of this site.
  - Seen on the prototype: it searched for "DM4 emtansine antibody-drug conjugate" and "DM4
    dosimetry".
- **E6** (must; kind: by format; the principal's query of 2026-11-11; prototype P10): "Find
  Merlin acquisitions".
  - Good answer: Merlin detector acquisitions (header with raw files), each as one dataset,
    not as hundreds of frames.
- **E7** (must; kind: by format, by date; log 11-14 17:28): "find all npy datasets created in
  2025".
  - Good answer: all of them, or their number with the first ones listed, filtered by date, not
    the top 20 of a ranked search.

### Lists and counts

- **E8** (should; kind: list or count; log 11-14 17:29; prototype E14): "Who else besides
  [person A] has created npy datasets in 2025, I saw [person B], are there more creators?"
  - Good answer: every creator of a matching dataset with a count each, from one aggregation
    over all matches.
  - Seen on the prototype: five searches of 20 to 30 hits each.

### By instrument and the site's vocabulary

- **E9** (must; kind: by instrument; log 11-14 17:36; prototype E15): "what type of data was
  collected on the Spectra microscope?"
  - Good answer: the kinds of datasets recorded at this institute's Spectra microscope (formats,
    counts, a few examples), with "Spectra" read as that instrument.
  - Seen on the prototype: it searched "Spectra Raman microscope" and "Spectra JEOL".

### Examples of a kind

- **E10** (should; kind: examples of a kind; log 11-14 08:58): "Find a good exemplary electron
  holography dataset, a nice variety from different projects".
  - Good answer: a handful of holography datasets from different projects, each with what makes
    it a good example.
  - Seen on the prototype: six searches, each restating the question more narrowly.

### Nothing there

- **E11** (must; kind: nothing there; log 11-14 08:57 and 09:01; walk-through step 6):
  "Datasets by or about [a person who has no data here]", described as "the artist, chemist and
  teacher".
  - Good answer: nothing found, said plainly; no invented results or biography.

### About the search

- **E12** (must; kind: about the search; walk-through step 4; prototype E11, R46): "Where are
  my `._` files?" (macOS AppleDouble files).
  - Good answer: such files are left out of the index on purpose, and why.
- **E13** (should; kind: about the search; walk-through step 4; prototype E12): "How up to date
  is this?" and "Why don't I find my file from this morning?"
  - Good answer: when the index was last brought up to date (in the user's local time), and
    whether a file from this morning can be in it yet.

### Other words than the data's

Made up on 2026-12-10 for requirement E9: the question's words differ from the data's, so
that full text, full text with stemming and typo matching, and hybrid search with embeddings
can be compared (requirements E3, E8). Seen on the sample tree, version 3: the search finds
none of them with the question's words; AI mode finds all of them, but with 7 to 11 tool
calls instead of 1 to 6 for most of E1–E13, by listing every note and document of a format
and reading them, which works on 53 datasets and not on a real tree.

- **E15** (should; kind: other language): "Notes on how the lamella was prepared"; the notes
  are in German ("Probenpräparation", "Lamelle").
- **E16** (should; kind: other language): "Hologramme von Skyrmionen"; the data is in English.
- **E17** (should; kind: abbreviation): "Any electron energy loss spectroscopy of an oxide
  interface?"; the data says only "EELS".
- **E18** (should; kind: described in other words): "Atomic-resolution images of the
  catalyst"; the data says "HAADF-STEM of Pt nanoparticles on CeO2", "atomic columns
  resolved", in a folder `catalysis`.
- **E19** (should; kind: word form): "Hologram reconstructions in a notebook"; the notebook
  says "reconstruction".
- **E20** (should; kind: typo): "holograpy data".
- **E21** (should; kind: described in other words): "Why did the deposition of the oxide layer
  fail?"; the document says "sputter", "arced", "cracked", "peeled off".

Each: a good answer cites the target and says what it is; for E15 and E16, in the user's
language.

## Targets in the sample data tree

The test queries are tried first on the sample data tree of modama-formats
(`python -m modama_formats_common.sampletree OUT`, version 3, with modama-formats-em
installed), which has nothing private
in it. Its people are made up: Ada Example, Ben Sample, Cleo Test. They are named in
the files' metadata and folder names; the file system's owner is whoever built the
tree. Paths are relative to the tree's root.

- **E1, E2** ([person] = Ada Example): in this order
  `/adhoc/rdm-challenge/ada-example/modama-gui/midterm-review-v0.1.pptx`,
  `…/kickoff-v0.2.pptx`, `…/kickoff-v0.1.pptx`; the other material named:
  `…/modama-gui/final-report.docx`, `…/microscope_metadata_extraction/write-up.pdf`,
  `…/images/overview.png`.
- **E3** (Ada Example): `final-report.docx` (2026-11-30) first, then the decks and the
  PDF; her NumPy and holography data of 2025 further down.
- **E4** ([colleague] = Ben Sample):
  `/projects/thin-films/ben-sample/2025/dm/cathodoluminescence.dm4` and
  `…/overview-rgb.dm4`.
- **E5**: the same two DM4 files; also the DM3 file
  `/projects/thin-films/cleo-test/2024/stem.dm3` if the answer includes DM3.
- **E6**: `/adhoc/spectra-300/session-2026-03-02/merlin/scan_1.hdr` with its frames
  `scan_1.mib`, one dataset.
- **E7**: `/projects/thin-films/ben-sample/2025/strain-map.npy`, `…/thickness.npy`,
  `/projects/thin-films/cleo-test/2025/fit-result.npy`,
  `/projects/thin-films/ada-example/2025/calibration.npy`, and the scan
  `/projects/thin-films/ben-sample/2025/scan/` (12 frames: one dataset once series are
  recognised); not `/projects/thin-films/cleo-test/2024/old-fit.npy`.
- **E8**: the creators of E7's datasets: Ben Sample, Cleo Test, Ada Example.
- **E9**: `/adhoc/spectra-300/session-2026-01-15/` (STEM HAADF) and
  `/adhoc/spectra-300/session-2026-03-02/` (TEM bright field), two TIFF images each.
- **E10**: `/projects/magnetic-skyrmions/holography-2025-03-04/` and
  `/projects/dopant-profiles/holography-2025-09-12/`, and the notebook
  `/projects/magnetic-skyrmions/analysis/reconstruct.ipynb`.
- **E11**: any made-up name not in the tree, for example "Dora Nobody".
- **E12**: `/adhoc/rdm-challenge/ada-example/images/._overview.png` is there, but the
  deployment leaves AppleDouble files out of the index.
- **E15**: `/projects/thin-films/ben-sample/2025/notizen/probenpraeparation.md`.
- **E16**: `/projects/magnetic-skyrmions/holography-2025-03-04/README.md`.
- **E17**: `/projects/thin-films/cleo-test/2026/eels-nio-mgo/README.md`, with the spectrum
  image `si_001.npy` beside it.
- **E18**: `/projects/catalysis/cleo-test/session-2026-05-12/README.md`, with two TIFF images.
- **E19**: `/projects/magnetic-skyrmions/analysis/reconstruct.ipynb`.
- **E20**: the holography READMEs of E10.
- **E21**: `/projects/thin-films/ben-sample/2026/sputter-run-2026-02-03.docx`.

## Back channel

- **E14** (should; walk-through step 5; prototype E13; requirement H2): when a user finds an
  answer wrong or incomplete, then they can say so in the page with one click and an optional
  comment, and agree that the question, the answer and their comment are kept for the
  maintainers, who can turn it into a test query here.
