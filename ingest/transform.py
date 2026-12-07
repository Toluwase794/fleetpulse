import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from psycopg.types.json import Jsonb

from ingest.db import ROOT, connect
from ingest.load_raw import initialize_schema


def run_dbt(target, args):
    env = dict(os.environ, DBT_TARGET_PATH=str(target))
    return subprocess.run(
        [sys.executable, "-c", "from dbt.cli.main import cli; cli()", *args,
         "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt")],
        env=env, check=False,
    ).returncode


def results(path, item_type):
    if not path.exists():
        return []
    return [
        {"name": (row["unique_id"].rsplit(".", 1)[-1] if item_type == "source"
                  else row["unique_id"].split(".")[2]), "status": row["status"],
         "failures": row.get("failures"), "message": row.get("message")}
        for row in json.loads(path.read_text(encoding="utf-8")).get("results", [])
        if row["unique_id"].startswith(item_type + ".")
    ]


def transform(full_refresh=False):
    with TemporaryDirectory() as directory, connect(autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(81611)")
        initialize_schema(conn)
        target = Path(directory)
        freshness = run_dbt(target, ["source", "freshness"])
        checks = results(target / "sources.json", "source")
        for check in checks:
            check["name"] = f'{check["name"]} freshness'
        build = run_dbt(target, ["build", *(["--full-refresh"] if full_refresh else [])])
        checks.extend(results(target / "run_results.json", "test"))
        quarantine = {}
        if conn.execute("select to_regclass('staging.quarantine_events')").fetchone()[0]:
            quarantine = dict(conn.execute(
                "select reason, count(*) from staging.quarantine_events group by reason"
            ).fetchall())
        status = "fail" if freshness or build else "warn" if any(
            check["status"] == "warn" for check in checks
        ) else "pass"
        conn.execute(
            "insert into ops.quality_runs (status, tests, quarantine) values (%s, %s, %s)",
            (status, Jsonb(checks), Jsonb(quarantine)),
        )
        return int(bool(freshness or build))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full-refresh", action="store_true")
    raise SystemExit(transform(parser.parse_args().full_refresh))
