-- Undo 017_env_streams.sql (runs fall back to the project's streams_at_once).
ALTER TABLE environments DROP COLUMN IF EXISTS streams_at_once;
DELETE FROM schema_migrations WHERE name = '017_env_streams.sql';
