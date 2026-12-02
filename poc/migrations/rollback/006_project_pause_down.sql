-- Undo 006 (D-68). Afterwards only the global kill switch (runs/PAUSE) pauses anything.
ALTER TABLE projects DROP COLUMN paused;
DELETE FROM schema_migrations WHERE name = '006_project_pause.sql';
