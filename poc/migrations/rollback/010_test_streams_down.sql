-- Undo 010_test_streams.sql (streams added from the dashboard are lost; their past runs stay in runs/).
DROP TABLE IF EXISTS test_streams;
DELETE FROM schema_migrations WHERE name = '010_test_streams.sql';
