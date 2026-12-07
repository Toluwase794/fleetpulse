import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
from math import sin, tau
from pathlib import Path
import random

import yaml

FIELDS = (
    "event_id", "station_id", "event_ts", "event_type", "power_kw", "energy_kwh",
    "temp_c", "status", "error_code", "observed_ts",
)
STEP = timedelta(minutes=5)
TICKS_PER_DAY = 288
PROFILES = ("benchmark", "stress", "managed", "contextual")
CONTROLS_FILE = "normal_controls.csv"
CONTROL_TYPES = ("charge_taper", "commanded_limit")
CONTEXT_FIELDS = ("vehicle_request_kw", "site_limit_kw")


def simulation_config(days, stations, seed, null_rate=None, profile="benchmark"):
    if profile not in PROFILES:
        raise ValueError(f"Unknown simulation profile: {profile}")
    config = {"days": days, "stations": stations, "seed": seed, "null_station_rate": null_rate}
    if profile != "benchmark":
        config["profile"] = profile
    return config


def power_retention(offset, first, end, retained, gradual):
    if not gradual:
        return retained
    progress = (offset - first + 1) / (end - first)
    return 1 + progress * (retained - 1)


def managed_targets(power, rated, tick, begin, end, day, offset, station_index):
    remaining = end - tick
    taper = end - begin >= 10 and 1 <= remaining <= 5
    if taper:
        power *= (4 + remaining) / 10

    site_on_limit = (station_index // 5) % 10 == day % 10 and 204 <= offset < 216
    limit = rated * 0.45 if site_on_limit else rated
    return power, limit, taper


def managed_power(power, rated, tick, begin, end, day, offset, station_index):
    request, limit, taper = managed_targets(power, rated, tick, begin, end, day, offset, station_index)
    limited = request > limit
    return min(request, limit), taper, limited


def add_control_faults(incidents, fleet, days):
    """Inject faults that start during planned taper and active site limits."""
    cases = [(20, "taper"), (22, "limit"), (24, "taper"), (26, "limit")]
    for day, case in cases:
        if day >= days:
            continue
        for index, (station, *_rest) in enumerate(fleet):
            if (day, station) in incidents or (case == "limit" and (index // 5) % 10 != day % 10):
                continue
            first, duration = (120, 5) if case == "taper" else (206, 9)
            incidents[day, station] = [(first, first + duration, "power_drop", 0.3, case)]
            break


def record_control(controls, station, kind, tick):
    windows = controls.setdefault((station, kind), [])
    if windows and windows[-1][1] == tick:
        windows[-1][1] += 1
    else:
        windows.append([tick, tick + 1])


def simulate(out, days=30, stations=300, seed=42, null_rate=None, *, profile="benchmark"):
    if days < 1 or stations < 1 or (null_rate is not None and not 0 <= null_rate <= 1):
        raise ValueError("Days and stations must be positive and null rate must be between 0 and 1")

    manifest = simulation_config(days, stations, seed, null_rate, profile)
    stress = profile != "benchmark"
    contextual = profile == "contextual"
    managed = profile in {"managed", "contextual"}
    config = yaml.safe_load(Path(__file__).with_name("config.yaml").read_text())
    if null_rate is not None:
        config["null_station_rate"] = null_rate
    start = datetime.fromisoformat(config["start"]).astimezone(timezone.utc)
    rng = random.Random(seed)
    noise = random.Random(seed + 1)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    metadata = ("stations.csv", "incidents.csv", CONTROLS_FILE)
    if any(out.glob("events-*.csv")) or any((out / name).exists() for name in metadata):
        raise FileExistsError(f"Use an empty output directory or remove previous simulator files in {out}")

    fleet = [
        (f"ST-{index + 1:04}", "DC fast" if index % 4 == 0 else "Level 2",
         rng.choice([50, 75, 100, 125, 150] if index % 4 == 0 else [7, 11, 15, 19]),
         f"Site {index // 5 + 1:02}")
        for index in range(stations)
    ]
    slots = [(day, station[0], tick) for day in range(days) for station in fleet
             for tick in (24, 72, 120, 168, 216, 250)]
    rng.shuffle(slots)
    incidents = {}
    durations = {"silent": (4, 24), "power_drop": (12, 24) if stress else (3, 18), "overheat": (2, 12)}
    for kind, count in config["incidents"].items():
        scaled = min(count, max(1, round(count * days * stations / 9000)))
        for _ in range(scaled):
            day, station_id, first = slots.pop()
            duration = rng.randint(*durations[kind])
            severity = rng.uniform(0.2, 0.6)
            incidents.setdefault((day, station_id), []).append((first, first + duration, kind, severity, None))
    if contextual:
        add_control_faults(incidents, fleet, days)
    truth = [
        (station, kind, (start + timedelta(days=day) + first * STEP).isoformat(),
         (start + timedelta(days=day) + last * STEP).isoformat())
        for (day, station), schedule in incidents.items() for first, last, kind, _, _ in schedule
    ]

    for name, header, rows in (
        ("stations.csv", ("station_id", "station_type", "rated_kw", "site"), fleet),
        ("incidents.csv", ("station_id", "incident_type", "start_ts", "end_ts"), sorted(truth)),
    ):
        with (out / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)

    timestamps = [(start + step * STEP).isoformat() for step in range(days * TICKS_PER_DAY + 6)]
    states = {station[0]: (0, 0, 0.0, 0.0) for station in fleet}
    controls = {}
    pending = []
    serial = 0
    for day in range(days):
        date = (start + timedelta(days=day)).date()
        daily_demand = 0.8 + 0.2 * sin(tau * day / 7) if stress else 1.0
        with (out / f"events-{date}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS + CONTEXT_FIELDS if contextual else FIELDS)
            writer.writerows(pending)
            pending.clear()

            def emit(station, rated, tick, event_type, power, energy, temp, status, code="", *, targets=None):
                nonlocal serial
                serial += 1
                observed = tick + noise.randint(1, 6) if noise.random() < config["late_rate"] else tick
                if noise.random() < config["null_station_rate"]:
                    station = ""
                if noise.random() < config["bad_power_rate"]:
                    power = noise.choice((-5, rated * 1.8))
                row = (f"EV-{serial:09}", station, timestamps[tick], event_type, round(power, 3),
                       round(energy, 4), round(temp, 2), status, code, timestamps[observed])
                if contextual:
                    row += tuple(round(value, 3) for value in targets) if targets else ("", "")
                spills = observed // TICKS_PER_DAY > day and day < days - 1
                write = pending.append if spills else writer.writerow
                write(row)
                if noise.random() < config["duplicate_rate"]:
                    write(row)

            for station_index, (station, _, rated, _) in enumerate(fleet):
                begin, end, base, energy = states[station]
                schedule = incidents.get((day, station), ())
                for offset in range(TICKS_PER_DAY):
                    tick = day * TICKS_PER_DAY + offset
                    active_incident = next((item for item in schedule if item[0] <= offset < item[1]), None)
                    warmup = next((item for item in schedule if item[2] == "power_drop"
                                   and item[0] - 12 == offset), None)
                    silent = active_incident is not None and active_incident[2] == "silent"
                    if tick == end and base:
                        if not silent:
                            emit(station, rated, tick, "session_end", 0, energy, 25, "idle")
                        base = energy = 0.0
                    peak = 96 <= offset < 120 or 204 <= offset < 240
                    if warmup or (not base and rng.random() < daily_demand * (0.055 if peak else 0.017)):
                        if not base:
                            begin = tick
                            base = rated * rng.uniform(0.56, 0.96)
                            energy = 0
                            if not silent:
                                emit(station, rated, tick, "session_start", base, 0, 27, "charging")
                        end = max(end, tick + rng.randint(4, 14))
                        if warmup:
                            case = warmup[4]
                            planned_end = day * TICKS_PER_DAY + warmup[1]
                            end = planned_end if case == "taper" else max(end, planned_end + 2)
                            if case == "limit":
                                base = 0.85 * rated
                    jitter = rng.uniform(0.96, 1.04)
                    power = base * jitter
                    swing = 1.0
                    if stress and base:
                        # Shift the normal charging swing across stations and days.
                        phase = offset / 48 + station_index / 5 + day / 7
                        swing = 0.9 + 0.1 * sin(tau * phase)
                        power *= swing
                    targets = None
                    if contextual:
                        request, limit, taper = managed_targets(base * swing, rated, tick, begin, end, day, offset, station_index)
                        power = min(request, limit) * jitter
                        targets = request, limit
                        limited = request > limit
                    elif managed and base and not silent:
                        power, taper, limited = managed_power(power, rated, tick, begin, end, day, offset, station_index)
                    if managed and base and not silent:
                        if taper:
                            record_control(controls, station, "charge_taper", tick)
                        if limited:
                            record_control(controls, station, "commanded_limit", tick)
                    if active_incident and active_incident[2] == "power_drop":
                        first, last, _, retained, _ = active_incident
                        power *= power_retention(offset, first, last, retained, stress)
                    energy += power / 12
                    temp = 22 + 18 * power / rated + rng.uniform(-2, 5)
                    status = "charging" if base else "idle"
                    if active_incident and active_incident[2] == "overheat":
                        temp = rng.uniform(63, 77)
                        if offset == active_incident[0]:
                            emit(station, rated, tick, "fault", power, 0, temp, "faulted", "OVERHEAT")
                    elif not silent and rng.random() < 0.00012:
                        emit(station, rated, tick, "fault", power, 0, temp, "faulted", "CONNECTOR")
                    if not silent:
                        emit(station, rated, tick, "heartbeat", power, 0, temp, status, targets=targets)
                states[station] = begin, end, base, energy
    if managed:
        with (out / CONTROLS_FILE).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("station_id", "control_type", "start_ts", "end_ts"))
            writer.writerows((station, kind, timestamps[first], timestamps[last])
                             for (station, kind), windows in sorted(controls.items()) for first, last in windows)
    (out / "simulation.json").write_text(
        json.dumps(manifest, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description="Generate deterministic EV station telemetry")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--stations", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("data/raw"))
    parser.add_argument("--null-station-rate", type=float)
    parser.add_argument("--profile", choices=PROFILES, default="benchmark")
    args = parser.parse_args()
    simulate(args.out, args.days, args.stations, args.seed, args.null_station_rate, profile=args.profile)


if __name__ == "__main__":
    main()
