-- The index: one row per dataset, as modama-formats recognised and extracted it.
-- `record` is its record (modama-formats-record/1); the columns beside it are what
-- searches filter and sort on, and `body` is the text searched by words.

CREATE TABLE IF NOT EXISTS datasets (
    path text PRIMARY KEY,           -- the anchor, relative to the data root, with a leading /
    folder text NOT NULL,
    type text NOT NULL,
    format text,
    owner_uid integer,
    owner_name text,
    modified timestamptz NOT NULL,
    size bigint,
    files integer,
    stamp text NOT NULL,             -- digest of the members' names, sizes and times
    record jsonb NOT NULL,
    extraction jsonb,                -- for reuse: extractor, identity, stamp, summary, subjects, values, error, seconds
    body text NOT NULL,
    words tsvector GENERATED ALWAYS AS (to_tsvector('simple', body)) STORED,
    indexed timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS datasets_words ON datasets USING gin (words);
CREATE INDEX IF NOT EXISTS datasets_folder ON datasets (folder text_pattern_ops);
CREATE INDEX IF NOT EXISTS datasets_type ON datasets (type);
CREATE INDEX IF NOT EXISTS datasets_modified ON datasets (modified);

CREATE TABLE IF NOT EXISTS walks (
    id serial PRIMARY KEY,
    root text NOT NULL,
    started timestamptz NOT NULL DEFAULT now(),
    finished timestamptz,
    datasets integer,
    written integer,
    removed integer,
    extracted integer,
    reused integer,
    error text
);
