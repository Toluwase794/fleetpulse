"""Convert EPFL's co-timestamped charge measurements into shadow CSV recordings."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
from hashlib import file_digest
import json
from math import isfinite
from pathlib import Path

from openpyxl import load_workbook


SOURCE_COLUMNS = ("Date and time", "CCS", "Session", "P (W)", "Pset (W)", "Preq (W)")
OUTPUT_COLUMNS = (
    "station_id", "event_ts", "power_kw", "status", "vehicle_request_kw",
    "site_limit_kw", "vehicle_request_ts", "site_limit_ts",
)


def prepare(workbook, out):
    phases = [[] for _ in range(5)]
    counts = Counter()
    connections = set()
    first, last = None, None
    source = load_workbook(workbook, read_only=True, data_only=True)
    try:
        for sheet_name in ("CCS1", "CCS2"):
            rows = source[sheet_name].iter_rows(max_col=6, values_only=True)
            if next(rows) != SOURCE_COLUMNS:
                raise ValueError(f"Unexpected EPFL column layout in {sheet_name}")
            for stamp, plug, session, power, limit, request in rows:
                if session is None:
                    continue
                counts["session_rows"] += 1
                if plug != sheet_name or not isinstance(stamp, datetime) or stamp.second or stamp.microsecond:
                    raise ValueError(f"Unexpected connector or minute timestamp in {sheet_name}")
                if power is None or not isfinite(power) or power < 0:
                    counts["invalid_delivered_power_rows"] += 1
                    continue
                first = stamp if first is None else min(first, stamp)
                last = stamp if last is None else max(last, stamp)
                # The workbook has a single naive clock. A fixed offset preserves its minute intervals.
                key = stamp.replace(tzinfo=timezone.utc).isoformat()
                station = f"{plug}-{session}"
                connections.add(station)
                phases[stamp.minute % 5].append((station, key, power / 1000, "charging",
                                                request / 1000 if request is not None else None,
                                                limit / 1000 if limit is not None else None,
                                                key if request is not None else None,
                                                key if limit is not None else None))
    finally:
        source.close()

    out.mkdir(parents=True, exist_ok=True)
    for phase, events in enumerate(phases):
        with (out / f"phase-{phase}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(OUTPUT_COLUMNS)
            writer.writerows(sorted(events, key=lambda row: row[:2]))
    with workbook.open("rb") as handle:
        checksum = file_digest(handle, "sha256").hexdigest()
    metadata = {
        **counts, "connector_sessions": len(connections), "workbook_sha256": checksum,
        "first_source_timestamp": first.isoformat(), "last_source_timestamp": last.isoformat(),
        "rows_by_sampling_phase": [len(events) for events in phases],
    }
    (out / "recording-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prepare(args.workbook, args.out)
