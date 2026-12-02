-- Undo 007 (D-72). Schedules other than "every N minutes" are lost; aborted runs keep their state word.
ALTER TABLE monitors DROP COLUMN schedule;
DELETE FROM schema_migrations WHERE name = '007_schedule.sql';
