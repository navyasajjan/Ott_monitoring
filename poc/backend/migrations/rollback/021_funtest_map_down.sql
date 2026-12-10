-- Undo 021_funtest_map.sql (the screen map of Discover runs is dropped; runs, tests and results stay).
DROP TABLE IF EXISTS ft_actions;
DROP TABLE IF EXISTS ft_screens;
DELETE FROM schema_migrations WHERE name = '021_funtest_map.sql';
