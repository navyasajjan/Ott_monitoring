"""Database backup, restore and the 005 rollback (plan v2, D-62). pg_dump / pg_restore run inside the
Postgres container (docker compose service `db`), so nothing is installed on this machine.
Backups go to runs/backups/ (git-ignored); they hold run data, never logins (sessions live in secrets/)."""

from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path

from monitor import config, db

BACKUPS = config.RUNS / "backups"
COMPOSE = ["docker", "compose", "exec", "-T", "db"]
USER_DB = ["-U", "monitor", "-d", "monitor"]  # docker-compose.yml: POSTGRES_USER / POSTGRES_DB


def dump_cmd() -> list[str]:
    return [*COMPOSE, "pg_dump", *USER_DB, "-Fc"]


def restore_cmd() -> list[str]:
    return [*COMPOSE, "pg_restore", *USER_DB, "--clean", "--if-exists", "--no-owner"]


def backup() -> Path:
    """Write a full dump; refuse to call it done unless the file lists its tables."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    out = BACKUPS / f"monitor-{time.strftime('%Y%m%d-%H%M%S')}.dump"
    with out.open("wb") as f:
        subprocess.run(dump_cmd(), cwd=config.ROOT, stdout=f, check=True)
    listing = subprocess.run([*COMPOSE, "pg_restore", "-l"], cwd=config.ROOT, input=out.read_bytes(),
                             capture_output=True, check=True).stdout.decode(errors="replace")
    if "TABLE DATA" not in listing:
        raise RuntimeError(f"backup {out} is not a readable dump")
    return out


def restore(path: Path) -> None:
    """Put the database back exactly as in the dump (every table, including the new ones, is replaced)."""
    subprocess.run(restore_cmd(), cwd=config.ROOT, input=path.read_bytes(), check=True)


def rollback_005() -> None:
    """Remove what 005_monitors.sql added. Old tables were never changed, so they need nothing."""
    rollback("005_monitors_down.sql")


def rollback(name: str) -> None:
    """Run one file of migrations/rollback/ in a transaction."""
    sql = (config.ROOT / "migrations" / "rollback" / name).read_text(encoding="utf-8")
    con = db.connect()
    with con.transaction():
        con.execute(sql)  # type: ignore[arg-type]  # our own file


def main() -> None:
    ap = argparse.ArgumentParser(description="Back up or restore the monitor database (D-62).")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--restore", type=Path, help="restore this dump (replaces the current data)")
    g.add_argument("--rollback-005", action="store_true", help="remove the monitor tables added by 005")
    g.add_argument("--rollback-006", action="store_true", help="remove the per-project pause added by 006 (D-68)")
    g.add_argument("--rollback-007", action="store_true", help="remove the schedule types added by 007 (D-72)")
    ap.add_argument("--yes", action="store_true", help="needed for --restore and the rollbacks")
    a = ap.parse_args()
    if (a.restore or a.rollback_005 or a.rollback_006 or a.rollback_007) and not a.yes:
        raise SystemExit("this replaces data: add --yes (a fresh backup is taken first)")
    if a.restore or a.rollback_005 or a.rollback_006 or a.rollback_007:
        print(f"backup first: {backup()}")
    if a.restore:
        restore(a.restore)
        print(f"restored {a.restore}")
    elif a.rollback_005:
        rollback_005()
        print("005 rolled back; take 005_monitors.sql out of migrations/ (git revert) or the next start applies it again")
    elif a.rollback_006:
        rollback("006_project_pause_down.sql")
        print("006 rolled back; take 006_project_pause.sql out of migrations/ (git revert) or the next start applies it again")
    elif a.rollback_007:
        rollback("007_schedule_down.sql")
        print("007 rolled back; take 007_schedule.sql out of migrations/ (git revert) or the next start applies it again")
    else:
        print(backup())


if __name__ == "__main__":
    main()
