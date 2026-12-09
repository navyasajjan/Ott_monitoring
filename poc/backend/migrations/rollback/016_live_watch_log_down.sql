-- Undo 016_live_watch_log.sql (the log lines stay in runs/logs files).
DROP TABLE IF EXISTS live_watch_log;
DELETE FROM schema_migrations WHERE name = '016_live_watch_log.sql';
