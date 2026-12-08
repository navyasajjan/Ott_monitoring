-- Undo 012_streams_at_once.sql: every project plays one stream at a time again.
ALTER TABLE projects DROP COLUMN IF EXISTS streams_at_once;
DELETE FROM schema_migrations WHERE name = '012_streams_at_once.sql';
