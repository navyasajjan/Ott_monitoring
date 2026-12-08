-- D-103: the platform catalogue in the database. One row per title; a title that disappears is marked removed
-- (removed_at), never deleted, so saved monitors and history keep their names. catalogue_refreshes records each load:
-- the first one from the existing catalogue file, later ones from "Get latest". Rollback: rollback/011_catalogue_down.sql
CREATE TABLE catalogue_items (
    project TEXT NOT NULL,
    id TEXT NOT NULL,
    type TEXT NOT NULL,              -- as the platform names it: live, movie, tvSeries, tvSeason, tvEpisode, trailer, shortVideo, ...
    title TEXT NOT NULL,
    code TEXT,
    path TEXT,                       -- the title's page, without a query string (Safety 8)
    access TEXT,                     -- Guest / Subscribed / Authorized; NULL = free
    section TEXT,                    -- where the site lists it (row of the home page)
    series_id TEXT,                  -- the series / season it belongs to (titles.build)
    season_id TEXT,
    first_seen TIMESTAMPTZ NOT NULL,
    last_seen TIMESTAMPTZ NOT NULL,
    removed_at TIMESTAMPTZ,
    PRIMARY KEY (project, id)
);
CREATE INDEX catalogue_items_type ON catalogue_items (project, type);

CREATE TABLE catalogue_refreshes (
    id BIGSERIAL PRIMARY KEY,
    project TEXT NOT NULL,
    source TEXT NOT NULL,            -- 'file' (the first load) or 'platform' ("Get latest")
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ,
    by_who TEXT,
    state TEXT NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'finished', 'failed', 'cancelled')),
    total INT,
    added INT,
    removed INT,
    note TEXT
);
