import argparse
import csv
from pathlib import Path

from ingest.db import connect
from simulator.simulate import CONTEXT_FIELDS, FIELDS

SOURCES = {
    "stations.csv": "raw.stations (station_id, station_type, rated_kw, site)",
    "incidents.csv": "ops.incidents_truth (station_id, incident_type, start_ts, end_ts)",
}
def event_table(path):
    with path.open(encoding="utf-8", newline="") as handle:
        fields = tuple(next(csv.reader(handle), ()))
    if fields not in (FIELDS, FIELDS + CONTEXT_FIELDS):
        raise ValueError(f"Unrecognized event CSV header in {path}")
    return f"raw.charging_events ({', '.join(fields)})"


def initialize_schema(conn):
    conn.execute(Path(__file__).with_name("schema.sql").read_text())


def load(directory):
    directory = Path(directory)
    events = sorted(directory.glob("events-*.csv"))
    if not events:
        raise FileNotFoundError(f"No daily event files in {directory}")
    with connect(autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(81611)")
        with conn.transaction():
            initialize_schema(conn)
        for path in [*(directory / name for name in SOURCES), *events]:
            with conn.transaction(), conn.cursor() as cur:
                # The unique manifest claim and COPY commit together, including on retries.
                batch = cur.execute(
                    "insert into raw.load_batches (source_file) values (%s) "
                    "on conflict (source_file) do nothing returning batch_id", (path.name,),
                ).fetchone()
                if not batch:
                    continue
                cur.execute("select set_config('station_pulse.batch_id', %s, true)", (str(batch[0]),))
                table = SOURCES.get(path.name) or event_table(path)
                with path.open("rb") as handle:
                    with cur.copy(f"copy {table} from stdin with (format csv, header match)") as copy:
                        while chunk := handle.read(1024 * 1024):
                            copy.write(chunk)
                count = cur.rowcount
                cur.execute(
                    "update raw.load_batches set row_count = %s, loaded_at = clock_timestamp() "
                    "where batch_id = %s", (count, batch[0]),
                )
            print(f"{path.name}: {count:,} rows", flush=True)
        conn.execute("analyze raw.charging_events")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load daily Station Pulse CSVs into PostgreSQL")
    parser.add_argument("--input", type=Path, default=Path("data/raw"))
    load(parser.parse_args().input)
