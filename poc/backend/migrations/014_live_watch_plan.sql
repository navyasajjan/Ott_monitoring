-- D-121: the Live Watcher's watch list: what plays non-stop (a live channel = a targets.yaml target, or a catalogue
-- title: movie, episode, ...), at most the project's streams_at_once minus one (one stays free for scheduled runs).
-- The watch manager (started by the worker) keeps one Chrome per active row. Rollback: rollback/014_live_watch_plan_down.sql
CREATE TABLE live_watch_plan (
    id SERIAL PRIMARY KEY,
    project TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('target', 'title')),
    ref TEXT NOT NULL,                 -- target name, or the catalogue title id
    title TEXT NOT NULL,               -- the name shown
    active BOOLEAN NOT NULL DEFAULT true,
    note TEXT,                         -- why it stopped (login expired, not allowed ...)
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    added_by TEXT
);
CREATE UNIQUE INDEX live_watch_plan_one ON live_watch_plan (project, kind, ref) WHERE active;
