-- D-138: each functional test result keeps its steps: what was done, the Playwright call, how long, a picture of the
-- screen after it, and its status (passed / failed / blocked); the last one is the check (expected vs actual).
-- Rollback: rollback/022_funtest_steps_down.sql
ALTER TABLE ft_results ADD COLUMN IF NOT EXISTS steps JSONB;
