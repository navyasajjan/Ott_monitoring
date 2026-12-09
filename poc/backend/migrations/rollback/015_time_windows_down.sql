-- Undo 015_time_windows.sql: schedules and watched items run without from / until again.
ALTER TABLE monitors DROP COLUMN IF EXISTS active_from, DROP COLUMN IF EXISTS active_until;
ALTER TABLE live_watch_plan DROP COLUMN IF EXISTS start_at, DROP COLUMN IF EXISTS end_at;
DELETE FROM schema_migrations WHERE name = '015_time_windows.sql';
