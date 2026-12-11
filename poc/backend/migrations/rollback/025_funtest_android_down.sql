-- Undo 025_funtest_android.sql (registered APKs are forgotten; the APK files and app logs stay on disk).
DROP TABLE IF EXISTS ft_apps;
ALTER TABLE ft_results DROP COLUMN IF EXISTS device;
ALTER TABLE ft_results DROP COLUMN IF EXISTS device_log;
ALTER TABLE ft_runs DROP COLUMN IF EXISTS app_version;
DELETE FROM schema_migrations WHERE name = '025_funtest_android.sql';
