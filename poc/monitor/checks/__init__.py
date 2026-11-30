"""PRD-15 checks, one file per area. Each has an observe side (reads the page) and pure decide functions
that return player_api.result() dicts. New checks run in shadow mode (BR-1503): their results go into
result.json stats["checks"] and never change PASS/FAIL or alerts until their lab case passes."""
