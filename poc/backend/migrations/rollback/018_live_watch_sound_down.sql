-- Undo 018_live_watch_sound.sql (the Live Run plays as Chrome was launched).
ALTER TABLE live_watch DROP COLUMN IF EXISTS muted;
DELETE FROM schema_migrations WHERE name = '018_live_watch_sound.sql';
