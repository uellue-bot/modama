# Stakeholders: Modama's data search

Who uses, runs and develops the search, for walk-throughs and hallway tests. One entry per
persona; each says where it comes from. Taken over from the prototype's
`python/crawler/design/stakeholders.md` (branch `crawler`, 2026-11-15) and updated with the
principal's answers of 2026-12-09; the [record] and [assumed] parts were confirmed by the
principal in bulk the same day, "for now, subject to change as we go". Names of people stay
out of this file.

## Search user

- **Who:** anyone with a Modama account: scientists and research data managers; about 90
  people at the start [answered].
- **Wants:** mostly to find their own data by criteria that are a pain to express with `find`,
  `grep` or a traditional search [answered]; also a colleague's acquisition or files of one kind
  [record]. To open what they found, and to know whether the answer is complete and fresh
  [record].
- **Knows:** their own data and its jargon; not how the index is built [record].
- **Has:** a browser and a Modama account; the search is a route of the management interface
  [answered].
- **Never reads:** documentation; at most the answer's caveats [record].
- **Source:** the principal's own queries on the prototype (`examples.md`, E1) and the demo of
  2026-11-17; otherwise simulated.

## Operator

- **Who:** for now the principal and Modama's collaborators; later the admin colleagues
  [answered].
- **Wants:** to know each morning whether the night's run worked and how fresh the search is;
  to bring it up after an upgrade without breaking a running night; to get it working again
  [record].
- **Knows:** Linux, Docker Compose, the institute's storage and accounts [record].
- **Has:** a shell on the server; `deploy/`'s scripts [record].
- **Never reads:** the code or the design documents; reads a runbook step and a command's
  output [record].
- **Source:** simulated from the principal's operator work on the prototype's staging.

## Maintainer

- **Who:** developers of the format collections, the extraction, the index and the search's
  prompts and tools: the principal, Modama's collaborators, and coding agents briefed by them
  [answered].
- **Wants:** to see which real files fail or read badly, and why; to get a fix live quickly;
  comments on a dataset or a query that arrive as a TODO (H1, H2) [answered].
- **Knows:** Python and the formats of their field; agents know only what is in Git and the
  briefs [record].
- **Has:** a development machine without the private data; access to a deployment only through
  the private-data barrier (H3, H4) [answered].
- **Source:** the principal in conversation (2026-11-10 to 15, 2026-12-09).

## Data owner

- **Who:** anyone whose files are in the data tree, which others can find through the search
  [assumed].
- **Wants:** that nobody finds more about them or their files than the file system lets them
  see, and that the search cannot be used to monitor them (part F) [answered as a requirement;
  the persona is assumed].
- **Source:** simulated; part F is clarified separately.
