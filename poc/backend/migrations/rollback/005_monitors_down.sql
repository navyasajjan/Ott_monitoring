-- Undo 005_monitors.sql (D-62). Old packages, executions, pipelines and pipeline runs were never changed,
-- so nothing else needs restoring. Run with: python backup.py --rollback-005 --yes
-- The 005 file must also be taken out of migrations/ (git revert), or the next start applies it again.
DROP TABLE IF EXISTS monitor_runs;
DROP TABLE IF EXISTS monitors;
DROP TABLE IF EXISTS test_accounts;
DROP TABLE IF EXISTS environments;
ALTER TABLE projects DROP COLUMN IF EXISTS min_interval_min;
ALTER TABLE projects DROP COLUMN IF EXISTS org_id;
DROP TABLE IF EXISTS organizations;
DELETE FROM schema_migrations WHERE name IN ('005_monitors.sql', '007_schedule.sql', '008_run_timing.sql', '015_time_windows.sql');  -- 007, 008, 015 add to monitors / monitor_runs
