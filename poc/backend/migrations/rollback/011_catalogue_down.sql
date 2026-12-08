-- Undo 011_catalogue.sql (the catalogue file in runs/ is untouched and still loads again).
DROP TABLE IF EXISTS catalogue_refreshes;
DROP TABLE IF EXISTS catalogue_items;
DELETE FROM schema_migrations WHERE name = '011_catalogue.sql';
