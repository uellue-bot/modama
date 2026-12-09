# Modama

Modama is a data management system for research labs whose data comes from shared
instruments: it organizes data in projects and sessions, gets data from the instruments
into them while they are being used, and makes it findable through a search.

## Language

### Projects and sessions

**Project**:
A collection of sessions with an owner and a list of members, who all have access to its data.
Its files are kept in its project folder.
_Avoid_: Group

**Project folder**:
The folder that holds a project's files. Its owner on the file system is the project's owner.

**Owner**:
The user responsible for a project, and the only one who can change its members.

**Member**:
A user who has access to a project's data and can seal its sessions. Members can add files
and folders anywhere in the project folder except in sealed raw folders, but can only change
or remove what they added themselves. Not to be confused with a member file of a dataset.

**Session**:
The data kept together in one session folder of a project: its raw data, anything derived
from it, and its description. A session is meant to hold one stretch of work at one resource,
usually no longer than a day, but nothing enforces that.
_Avoid_: Dataset (for a session)

**Session folder**:
A folder directly inside a project folder that contains a raw folder, however it was created.
It holds one session.
_Avoid_: Session directory

**Raw data**:
The data as it was recorded, kept apart from anything derived from it.

**Raw folder**:
The `raw/` folder of a session folder, which holds its raw data and is what sealing makes
immutable.

**Canonical path**:
The part of a file's or folder's path that is the same for every way of access to the whole of
Modama's storage (Samba, SSH, Nextcloud, …) and on every computer, like
`adhoc/testproject/session2`. An ingest share gives access to a single session folder, so paths
in it leave out that folder's canonical path.
_Avoid_: Dest path, data path, storage path

**Description**:
The text that describes a project or a session, kept as a `README.md` in its folder. Like any
file in a project, only the user who wrote it first can change it.

**Sealing**:
Making a session's raw data immutable, so that nobody can change, rename or remove it, not
even its owner, and it can be trusted as the original record. Only administrators can unseal
it again, on request. A session whose raw data is not sealed is **open**.
_Avoid_: Freezing, locking, write-protecting, making read-only, writable (for open)

### Instruments

**Instrument**:
A data-producing apparatus, such as an electron microscope, a FIB or an X-ray diffractometer.
In text for users, it also stands for the resource it belongs to.

**Resource**:
One or more instruments together with the instrument computers that belong to them: the unit
at which ingest shares are available. The term for code, APIs and administration; text for
users says "instrument" or the resource's name. Not the "resource" a record describes in
OAI-PMH or DataCite: in the search, that is a dataset.
_Avoid_: Microscope, device

**Instrument computer**:
A computer that belongs to a resource and works with its data: one that records data, such as
the computer of a camera or detector, or one that manages, processes or analyzes it there. Not
necessarily a desktop PC.
_Avoid_: Instrument PC, PC, producer, data generating system, client

### Getting data in

**Ingest**:
Getting data from the instrument computers into a session folder. Users upload data into an
ingest share; ingest is the whole process. Not harvesting, which EOSC calls metadata ingestion.
_Avoid_: Import, upload (as the name of the process)

**Ingest share**:
A temporary network share that writes into one session folder as the user who started it, with
credentials that are only valid until it is stopped. A user has at most one ingest share per
session folder at each resource; other users can have their own for the same session folder.
_Avoid_: Share (in user-facing text), network drive, drop, opening or closing (for starting
or stopping it)

**Ingest live**:
The status of a session that has at least one ingest share, whether or not it is sealed.
Not to be confused with sharing data with other people.

**Foreground ingest**:
The ingest share that new data at a resource should go to; at most one per resource. Starting
an ingest at a resource makes its share the foreground ingest.
_Avoid_: Current share, active share

**Hand-off**:
Starting an ingest at a resource whose ingest shares belong to another user: a resource has
the ingest shares of one user at a time. The other user's ingest shares are no longer
available at the resource, but are not stopped, so they keep working anywhere else.
_Avoid_: Detaching, closing (for what happens to the other user's ingest shares)

**Agent**:
The background program on an instrument computer that mounts the ingest shares of its resource
and lets users create them. Not the language model that answers in AI Mode.
_Avoid_: Client, ingest client, daemon

**Enrolled agent**:
An agent that an administrator has enrolled for one resource. It holds a certificate naming
it and that resource, which is why it is trusted to belong to the resource.
_Avoid_: Certified agent, privileged agent

**Anonymous agent**:
An agent without a certificate, which takes part at a resource through an enrolled agent on
the same lab network. The name it reports is for display only.

**Participant**:
An agent connected to its resource and taking part in it; the same agent can briefly appear
as two participants after reconnecting.

**Session helper**:
The part of an agent that runs inside each user's login session and mounts the ingest shares
there.

**Login session**:
A user being logged in to an instrument computer, at the desktop or remotely.
_Avoid_: Session (that word means a modama session)

### Trust

**Lab network**:
The local network of a resource. Anyone who can reach it can take part in the resource's
ingest.
_Avoid_: Security domain (except when discussing trust)

### Making data findable

A dataset stays where it is; what travels to the search is its record, under a new name at
each step: record, harvest event, warehouse record, warehouse index document, hit.

**Data tree**:
Modama's storage as the file system crawler reads it: all project folders under one root.
_Avoid_: File tree, data file tree, file system (for the data)

**File system crawler**:
The Modama service that reads the data tree and publishes a record for every dataset, for
harvesters to collect.
_Avoid_: Crawler (alone: EOSC's harvester calls itself that too), indexer

**File system crawl**:
One pass of the file system crawler over the data tree, which brings the records up to date.
A **subtree crawl** covers one folder and everything below it.
_Avoid_: Scan, harvest

**File system walk**:
The first step of a file system crawl: listing the data tree and recognizing its datasets.
_Avoid_: Crawl (for this step)

**Dataset**:
Files that belong together and get one record, such as a single file, a detector's header
with its raw data file, or a Zarr store. A session folder usually holds many.
_Avoid_: Item, resource, entry; session (for a dataset)

**Member file**:
A file that belongs to a dataset.
_Avoid_: Member (that is a member of a project)

**Anchor**:
The member file whose path identifies its dataset: the one a user would open.

**Collection**:
A dataset that groups other datasets, which stay datasets of their own.

**Format collection**:
A package that teaches the file system crawler a family of file formats: how to recognize
their datasets and what metadata to extract from them.
_Avoid_: Collection (for a package of formats)

**Record**:
The metadata about one dataset, with an identifier and a datestamp, as the file system
crawler publishes it.
_Avoid_: Item, entry, document

**Datestamp**:
When a record last changed, so that a harvester can fetch only what changed.
_Avoid_: Modification time (that is a file's)

**Endpoint**:
An address the warehouse harvests records from; the file system crawler's is Modama's.
_Avoid_: Repository

**Harvester**:
The EOSC program that fetches records from endpoints into the warehouse.
_Avoid_: Crawler, metadata crawler

**Harvest**:
Fetching an endpoint's records into the warehouse, kept as a **harvest run**. An
**incremental harvest** fetches only the records that changed since the last one.
_Avoid_: Crawl, ingest, import, sync

**Harvest event**:
One record as a harvest run fetched it.
_Avoid_: Harvested record, raw record

**Metadata warehouse**:
The EOSC system that harvests endpoints, keeps their records and makes them searchable;
**warehouse** for short.
_Avoid_: Pipeline, backend

**Warehouse record**:
A record as the warehouse keeps it, converted to DataCite.
_Avoid_: Record (alone, on the warehouse's side)

**Warehouse indexing**:
Making the harvest events of one harvest run searchable: converting each into a warehouse
record (its **transformation**) and adding it to the warehouse index.
_Avoid_: Indexing (alone), transform (for the whole step)

**Warehouse index**:
What searches run against, filled by warehouse indexing. "The index" only after the full
name, where nothing else could be meant.
_Avoid_: Search index, OpenSearch (for the index)

**Warehouse index document**:
One warehouse record in the warehouse index.
_Avoid_: Entry, record

**Search API**:
The EOSC service that answers searches and AI Mode's questions from the warehouse index.
_Avoid_: Search server, MCP server, backend

**Matchmaker**:
The web application in which users search and use AI Mode.
_Avoid_: Frontend, GUI, search UI

**Search**:
A query whose answer is a list of hits, ranked by keywords and meaning together.
_Avoid_: Basic search

**Hit**:
A record in the answer to a search, pointing to its dataset.
_Avoid_: Result (for one hit), match

**AI Mode**:
Matchmaker's mode in which a language model searches on the user's behalf and answers in
text, citing the datasets it found.
_Avoid_: Chat (except for the search API's interface behind it), agent, assistant, advanced
search

**Search chain**:
The steps a dataset's record passes from the data tree to a hit.
_Avoid_: Pipeline, flow
