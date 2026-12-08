-- D-93: public test streams added from the dashboard (Project Settings of test-streams). They join targets.yaml's
-- targets as source: test (config.load_targets); a name already in targets.yaml wins. Platform targets never live
-- here (Safety 3): this table has no source or project column on purpose. URLs are stored without a query string
-- (Safety 8). Disable keeps the row and its run history. Rollback: migrations/rollback/010_test_streams_down.sql
CREATE TABLE test_streams (
    name TEXT PRIMARY KEY CHECK (name ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
    kind TEXT NOT NULL CHECK (kind IN ('hls', 'dash')),
    url TEXT NOT NULL CHECK (url ~ '^https://' AND url !~ '[?#]'),
    live BOOLEAN NOT NULL DEFAULT false,
    enabled BOOLEAN NOT NULL DEFAULT true,
    note TEXT CHECK (length(note) <= 300),
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
