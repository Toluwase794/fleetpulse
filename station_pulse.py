import argparse
import json
from pathlib import Path
import subprocess
from time import perf_counter

from detection import evaluate, model, rules
from ingest.db import ROOT, connect
from ingest.load_raw import load
from ingest.transform import transform
from simulator.simulate import CONTROLS_FILE, PROFILES, simulate, simulation_config


def run_pipeline(args):
    stages = {}
    start = perf_counter()

    def timed(name, operation):
        before = perf_counter()
        result = operation()
        stages[name] = round(perf_counter() - before, 2)
        return result

    if not args.no_up:
        subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)
    docker_ready = perf_counter()
    config = simulation_config(args.days, args.stations, args.seed, profile=args.profile)
    manifest = args.out / "simulation.json"
    if manifest.exists():
        if json.loads(manifest.read_text(encoding="utf-8")) != config:
            raise ValueError(f"Existing simulation in {args.out} uses different parameters")
        if len(list(args.out.glob("events-*.csv"))) != args.days:
            raise ValueError(f"Existing simulation in {args.out} is missing daily files")
        if args.profile in {"managed", "contextual"} and not (args.out / CONTROLS_FILE).is_file():
            raise ValueError(f"Existing simulation in {args.out} is missing its control log")
    else:
        timed("simulate", lambda: simulate(args.out, args.days, args.stations, args.seed, profile=args.profile))
    timed("load", lambda: load(args.out))
    if timed("transform_and_quality", transform):
        return 1
    timed("rules", rules.detect)
    timed("model", model.detect)
    report = timed("evaluation", evaluate.evaluate)
    elapsed = perf_counter()

    with connect() as conn:
        counts = conn.execute("""
            select (select count(*) from raw.charging_events),
                   (select count(*) from staging.stg_events),
                   (select count(*) from staging.quarantine_events),
                   (select count(*) from marts.dim_station),
                   (select count(distinct event_id) from raw.charging_events where event_type = 'heartbeat')
        """).fetchone()
        quality = conn.execute(
            "select status, tests, quarantine from ops.quality_runs order by run_id desc limit 1"
        ).fetchone()
    raw, staged, quarantined, stations, heartbeats = counts
    output = {
        "parameters": config, "raw_events": raw, "unique_raw_heartbeats": heartbeats,
        "staged_events": staged, "quarantined_events": quarantined,
        "duplicates_removed": raw - staged - quarantined, "stations": stations,
        "quarantine_rate": quarantined / (staged + quarantined),
        "pipeline_seconds": round(elapsed - docker_ready, 2),
        "total_seconds": round(elapsed - start, 2), "stages_seconds": stages,
        "quality_status": quality[0], "quality_checks": quality[1], "quarantine": quality[2],
        "evaluation": report,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(f"{raw:,} raw events, {stations} stations, {output['pipeline_seconds']:.2f}s. Report: {args.report}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Station Pulse pipeline")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--stations", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--profile", choices=PROFILES, default="benchmark")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--report", type=Path, default=ROOT / "data" / "pipeline-report.json")
    parser.add_argument("--no-up", action="store_true", help="Use an already running PostgreSQL database")
    raise SystemExit(run_pipeline(parser.parse_args()))
