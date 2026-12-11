-- D-144: Functional Tests on Android apps. (1) ft_apps: each APK a person registered (what aapt2 read from it: package,
-- version, start screen, permissions); (2) which device ran each result and where its app log is (ft_results.device,
-- device_log); (3) which app version a run tested (ft_runs.app_version), so results of two versions can be told apart.
-- Web runs leave the new columns empty. Rollback: rollback/025_funtest_android_down.sql
CREATE TABLE IF NOT EXISTS ft_apps (
    id SERIAL PRIMARY KEY,
    platform TEXT NOT NULL,
    package TEXT NOT NULL,
    version_name TEXT,
    version_code TEXT,
    sha256 TEXT NOT NULL,
    path TEXT NOT NULL,                        -- the APK on this computer
    facts JSONB NOT NULL,                      -- label, start screen, permissions, Android versions, ABIs, size
    by_who TEXT,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, sha256)
);
ALTER TABLE ft_results ADD COLUMN IF NOT EXISTS device TEXT;
ALTER TABLE ft_results ADD COLUMN IF NOT EXISTS device_log TEXT;
ALTER TABLE ft_runs ADD COLUMN IF NOT EXISTS app_version TEXT;
