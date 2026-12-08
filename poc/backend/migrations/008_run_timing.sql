-- D-86: scheduler timing. planned_at = the slot the scheduler meant (NULL for Run now / Retry); queued_at = when the run
-- entered the queue; the run's started_at is when it really began. planned -> queued is the scheduler's accuracy,
-- queued -> started is the wait for the one-stream-at-a-time queue (BR-002), kept apart in reports.
-- A slot can be queued once per monitor group, whoever ticks (two schedulers, a retry of the tick): the unique index.
-- Rollback: migrations/rollback/008_run_timing_down.sql
ALTER TABLE monitor_runs ADD COLUMN planned_at TIMESTAMPTZ;
ALTER TABLE monitor_runs ADD COLUMN queued_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE UNIQUE INDEX monitor_runs_one_per_slot ON monitor_runs (monitor_id, (definition->>'group'), planned_at)
    WHERE planned_at IS NOT NULL;
