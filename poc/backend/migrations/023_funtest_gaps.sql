-- D-138: a third kind of functional run, 'gaps' = explore only what the last Discover left (controls not tried,
-- page types not opened), write tests for them (nothing is retired) and run those tests.
-- Rollback: rollback/023_funtest_gaps_down.sql
ALTER TABLE ft_runs DROP CONSTRAINT IF EXISTS ft_runs_kind_check;
ALTER TABLE ft_runs ADD CONSTRAINT ft_runs_kind_check CHECK (kind IN ('discover', 'test', 'gaps'));
