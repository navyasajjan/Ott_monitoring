-- Undo 013_live_watch.sql (the Live Watcher's sessions, events and per-minute numbers are dropped).
DROP TABLE IF EXISTS live_watch_minutes;
DROP TABLE IF EXISTS live_watch_events;
DROP TABLE IF EXISTS live_watch;
DELETE FROM schema_migrations WHERE name = '013_live_watch.sql';
