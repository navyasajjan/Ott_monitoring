-- Undo 023_funtest_gaps.sql (gap runs are deleted with their results).
DELETE FROM ft_runs WHERE kind = 'gaps';
ALTER TABLE ft_runs DROP CONSTRAINT IF EXISTS ft_runs_kind_check;
ALTER TABLE ft_runs ADD CONSTRAINT ft_runs_kind_check CHECK (kind IN ('discover', 'test'));
DELETE FROM schema_migrations WHERE name = '023_funtest_gaps.sql';
