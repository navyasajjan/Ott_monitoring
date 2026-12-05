-- Undo 008_run_timing.sql (planned / queued times are lost; runs are kept).
DROP INDEX IF EXISTS monitor_runs_one_per_slot;
ALTER TABLE monitor_runs DROP COLUMN IF EXISTS queued_at;
ALTER TABLE monitor_runs DROP COLUMN IF EXISTS planned_at;
DELETE FROM schema_migrations WHERE name = '008_run_timing.sql';
