-- Undo 020_funtest.sql (functional testing runs, pages, tests and results are dropped; screenshots stay in runs/funtest).
DROP TABLE IF EXISTS ft_results;
DROP TABLE IF EXISTS ft_tests;
DROP TABLE IF EXISTS ft_pages;
DROP TABLE IF EXISTS ft_runs;
DELETE FROM schema_migrations WHERE name = '020_funtest.sql';
