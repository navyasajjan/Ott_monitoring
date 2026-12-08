-- D-109: how many items of one run may play at once on this project, each in its own Chrome (1 to 4). 1 = one stream
-- at a time, as before; raise it only with the platform team's written OK (aha: 4, OK 2026-12-08). Test / lab stream
-- runs are not limited by it (D-108). Rollback: rollback/012_streams_at_once_down.sql
ALTER TABLE projects ADD COLUMN streams_at_once INTEGER NOT NULL DEFAULT 1 CHECK (streams_at_once BETWEEN 1 AND 4);
