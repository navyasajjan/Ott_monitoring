-- D-134: functional testing. ft_runs = a Discover or a test run (queued as a worker job, one at a time); ft_pages = the
-- pages a Discover found; ft_tests = the test cases written from them (stable key per platform, retired when not seen
-- again); ft_results = one row per test per run (state, reason, expected vs actual, screenshot, log, seconds).
-- Rollback: rollback/020_funtest_down.sql
CREATE TABLE ft_runs (
    id SERIAL PRIMARY KEY,
    project TEXT NOT NULL,
    platform TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('discover', 'test')),
    state TEXT NOT NULL DEFAULT 'queued',      -- queued / running / passed / failed / error / aborted / cancelled
    job_id INTEGER,
    parent_run INTEGER REFERENCES ft_runs(id) ON DELETE SET NULL,   -- a rerun of this run's failed tests
    test_keys JSONB,                           -- only these tests (null = every active test)
    total INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    passed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    lanes INTEGER,
    cancel BOOLEAN NOT NULL DEFAULT false,
    note TEXT,
    by_who TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ
);
CREATE INDEX ft_runs_platform ON ft_runs (platform, id DESC);
CREATE TABLE ft_pages (
    id SERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES ft_runs(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    final_url TEXT,
    status INTEGER,
    title TEXT,
    depth INTEGER,
    error BOOLEAN NOT NULL DEFAULT false,
    facts JSONB NOT NULL,                      -- links, buttons, inputs, forms, search, video (no page text kept)
    shot TEXT
);
CREATE TABLE ft_tests (
    platform TEXT NOT NULL,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    spec JSONB NOT NULL,
    active BOOLEAN NOT NULL DEFAULT true,
    first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (platform, key)
);
CREATE TABLE ft_results (
    id BIGSERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES ft_runs(id) ON DELETE CASCADE,
    test_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    state TEXT NOT NULL,                       -- passed / failed / error / skipped
    reason TEXT,
    expected TEXT,
    actual TEXT,
    shot TEXT,
    log JSONB NOT NULL DEFAULT '[]',
    seconds REAL,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ft_results_run ON ft_results (run_id, id);
