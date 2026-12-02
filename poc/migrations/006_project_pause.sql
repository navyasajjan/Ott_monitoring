-- D-68: pause one project (e.g. aha) while others (public test streams) may run. The global kill switch
-- (runs/PAUSE) stays above it and stops everything. aha starts paused: monitoring it needs the user's OK.
-- Rollback: migrations/rollback/006_project_pause_down.sql
ALTER TABLE projects ADD COLUMN paused BOOLEAN NOT NULL DEFAULT false;
UPDATE projects SET paused = true WHERE id = 'aha';
