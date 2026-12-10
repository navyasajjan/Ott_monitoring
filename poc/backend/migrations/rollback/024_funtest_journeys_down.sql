-- Undo 024_funtest_journeys.sql (user journeys are dropped; failure videos stay in runs/funtest but are no longer linked).
DROP TABLE IF EXISTS ft_journeys;
ALTER TABLE ft_results DROP COLUMN IF EXISTS video;
DELETE FROM schema_migrations WHERE name = '024_funtest_journeys.sql';
