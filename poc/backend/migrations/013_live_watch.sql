-- D-119: the Live Watcher plays a live channel non-stop. live_watch = one watching session (heartbeat every 10 s);
-- live_watch_events = each problem with start, end and length (buffering, frozen, stopped, error, no audio, paused,
-- quality change, reconnect, Chrome restart, login expired); live_watch_minutes = per-minute numbers (seconds in each
-- state, delay behind live, picture height). Rollback: rollback/013_live_watch_down.sql
CREATE TABLE live_watch (
    id SERIAL PRIMARY KEY,
    project TEXT NOT NULL,
    target TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ,
    last_beat TIMESTAMPTZ NOT NULL DEFAULT now(),
    state TEXT NOT NULL DEFAULT 'starting',   -- starting / playing / buffering / frozen / stopped / error / no_audio / paused / ended
    note TEXT
);
CREATE INDEX live_watch_target ON live_watch (target, started_at DESC);
CREATE TABLE live_watch_events (
    id SERIAL PRIMARY KEY,
    watch_id INTEGER NOT NULL REFERENCES live_watch(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    kind TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    seconds REAL,
    detail JSONB NOT NULL DEFAULT '{}',
    shot TEXT                                  -- runs/livewatch/... screenshot at the start, no query strings
);
CREATE INDEX live_watch_events_target ON live_watch_events (target, started_at DESC);
CREATE TABLE live_watch_minutes (
    target TEXT NOT NULL,
    minute TIMESTAMPTZ NOT NULL,
    seconds JSONB NOT NULL,                    -- {"playing": 58, "buffering": 2}
    latency_avg REAL,
    latency_max REAL,
    height INTEGER,
    PRIMARY KEY (target, minute)
);
