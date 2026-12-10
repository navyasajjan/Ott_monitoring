-- Undo 022_funtest_steps.sql (results lose their step list; the step pictures stay in runs/funtest).
ALTER TABLE ft_results DROP COLUMN IF EXISTS steps;
DELETE FROM schema_migrations WHERE name = '022_funtest_steps.sql';
