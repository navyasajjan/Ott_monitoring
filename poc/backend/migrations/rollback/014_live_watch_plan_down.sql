-- Undo 014_live_watch_plan.sql (the watch list is dropped; past watch sessions and events stay).
DROP TABLE IF EXISTS live_watch_plan;
DELETE FROM schema_migrations WHERE name = '014_live_watch_plan.sql';
