-- D-140: (1) a functional test that failed keeps a short video of itself (ft_results.video, file in runs/funtest/<run>/<test>/);
-- (2) user journeys written by people on the dashboard (ft_journeys): name and steps in the same step language as the
-- platform files (goto / click / click_card / fill / press / expect_text / expect_url / expect_page); Discover never
-- retires them. Rollback: rollback/024_funtest_journeys_down.sql
ALTER TABLE ft_results ADD COLUMN IF NOT EXISTS video TEXT;
CREATE TABLE IF NOT EXISTS ft_journeys (
    id SERIAL PRIMARY KEY,
    platform TEXT NOT NULL,
    name TEXT NOT NULL,
    steps JSONB NOT NULL,
    active BOOLEAN NOT NULL DEFAULT true,
    by_who TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ft_journeys_platform ON ft_journeys (platform) WHERE active;
