-- D-123: the Live Run log lines in the database too (the dashboard reads them from here; runs/logs keeps the file copy).
-- target = the watched item's key (target name or title-<id>). Kept LOG_DAYS (14) by monitor/cleanup.py.
-- Rollback: rollback/016_live_watch_log_down.sql
CREATE TABLE live_watch_log (
    id BIGSERIAL PRIMARY KEY,
    watch_id INTEGER REFERENCES live_watch(id) ON DELETE CASCADE,
    target TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    line TEXT NOT NULL
);
CREATE INDEX live_watch_log_target ON live_watch_log (target, id DESC);
