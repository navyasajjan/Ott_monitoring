-- D-128: how many items of one run may play at once in this environment (1 to 4). NULL = the project's
-- streams_at_once (D-109), so every existing environment behaves exactly as before. Production starts at 1 (D-126):
-- raise it only with the platform team's written OK. Rollback: rollback/017_env_streams_down.sql
ALTER TABLE environments ADD COLUMN streams_at_once INTEGER CHECK (streams_at_once BETWEEN 1 AND 4);
