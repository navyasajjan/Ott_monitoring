-- D-138: the screen map of a recursive Discover. ft_screens = each kind of screen explored (a page, or a page with a
-- menu / tab / filter / dialog open; content ignored), with how to reach it (address + actions). ft_actions = every
-- control found on those screens and what happened: done (with its outcome), blocked (safety / forms), budget (not
-- tried), failed (broke or hung). Tests are written from the done and blocked ones. Rollback: rollback/021_funtest_map_down.sql
CREATE TABLE ft_screens (
    id SERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES ft_runs(id) ON DELETE CASCADE,
    fp TEXT NOT NULL,                          -- screen fingerprint
    url TEXT NOT NULL,
    template TEXT NOT NULL,                    -- page type (/movie/*)
    path JSONB NOT NULL,                       -- actions from the address to this screen
    depth INTEGER NOT NULL,
    title TEXT,
    controls INTEGER NOT NULL DEFAULT 0,
    browser INTEGER
);
CREATE INDEX ft_screens_run ON ft_screens (run_id);
CREATE TABLE ft_actions (
    id SERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES ft_runs(id) ON DELETE CASCADE,
    from_fp TEXT NOT NULL,
    url TEXT NOT NULL,
    template TEXT NOT NULL,
    path JSONB NOT NULL,
    action JSONB NOT NULL,                     -- role, name, value / to: what a test replays
    label TEXT NOT NULL,
    in_nav BOOLEAN NOT NULL DEFAULT false,
    card BOOLEAN NOT NULL DEFAULT false,
    status TEXT NOT NULL CHECK (status IN ('done', 'blocked', 'budget', 'failed')),
    outcome JSONB,                             -- what it did: navigates (to a page type) / dialog / expands / content / video / none
    reason TEXT,
    seconds REAL,
    to_fp TEXT,
    browser INTEGER
);
CREATE INDEX ft_actions_run ON ft_actions (run_id);
