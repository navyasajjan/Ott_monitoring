-- Undo 009_incidents.sql (acknowledgements, notes and hand resolutions are lost; runs and labels are kept).
DROP TABLE IF EXISTS incident_events;
DELETE FROM schema_migrations WHERE name = '009_incidents.sql';
