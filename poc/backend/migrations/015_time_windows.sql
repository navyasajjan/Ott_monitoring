-- D-122: from / until for schedules and for the Live Watcher's watch list. A schedule queues nothing before active_from
-- and stops itself at active_until; a watched item starts at start_at and stops at end_at. NULL = no limit.
-- Rollback: rollback/015_time_windows_down.sql
ALTER TABLE monitors ADD COLUMN IF NOT EXISTS active_from TIMESTAMPTZ, ADD COLUMN IF NOT EXISTS active_until TIMESTAMPTZ;
ALTER TABLE live_watch_plan ADD COLUMN IF NOT EXISTS start_at TIMESTAMPTZ, ADD COLUMN IF NOT EXISTS end_at TIMESTAMPTZ;  -- IF NOT EXISTS: applied again after a 005 rollback
