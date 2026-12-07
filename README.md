# Station Pulse

[![Station Pulse CI](https://github.com/Toluwase794/station-pulse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Toluwase794/station-pulse/actions/workflows/ci.yml)

Station Pulse simulates EV charging telemetry, loads it into PostgreSQL 16, validates it with dbt, and serves station health, open alerts, and quality results through FastAPI and a React dashboard.

The 30-day benchmark processed **2.72 million simulated events from 300 charging stations in 93.74 seconds**. The rules were tuned to the simulator’s fault patterns and detected all 75 injected incidents at 98.68% precision on that benchmark. The Isolation Forest failed to improve on the rules.

**[Try the interactive demo](https://toluwase794.github.io/station-pulse/).** Select **Inspect overheating** to see the alert and 76.35 °C spike at ST-0037, then open **View quarantine results** to see why the pipeline rejected 13,339 rows. The demo bundles one day from six simulated stations and shows the full benchmark's quality results.

![Station Pulse overview showing fleet metrics, the alert source filter, and a table of rule alerts](docs/images/fleet-overview.png)

```mermaid
flowchart LR
    Sim[Seeded simulator] --> CSV[Daily telemetry CSVs]
    CSV --> Raw[Raw events and load manifest]
    Raw --> Stage[Typed and deduplicated events]
    Stage --> Quarantine[Quarantine with reasons]
    Stage --> Marts[Station, hourly and daily marts]
    Stage --> Rules[Event-time rules]
    Marts --> Model[Hourly Isolation Forest]
    Rules --> Alerts[Operational alerts]
    Model --> Alerts
    Sim --> Truth[Injected incident truth]
    Truth --> Eval[Detector evaluation]
    Alerts --> Eval
    Raw --> Quality[dbt tests and source freshness]
    Stage --> Quality
    Marts --> Quality
    Quarantine --> Quality
    Quality --> API[FastAPI]
    Alerts --> API
    Marts --> API
    API --> Web[React dashboard]
```

## Quickstart

You need Python 3.11, Docker with Compose, and Node.js 22 or newer with npm. Copy `.env.example` to `.env` first. The file configures a local database whose port is bound to loopback.

For a database volume created before the rename, see the [local database upgrade](docs/local-database-upgrade.md).

```sh
python -m venv .venv
# macOS or Linux
source .venv/bin/activate
# Windows PowerShell instead
# .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix web ci
python -m station_pulse
```

The last command starts PostgreSQL, generates 30 days for 300 stations with seed 42, loads the CSVs, runs freshness and dbt tests, and evaluates both detectors. It writes the measurements and per-incident-type scores to `data/pipeline-report.json`. A quality failure exits with a nonzero status before detection.

Run the two serving commands in separate terminals.

```sh
python -m uvicorn api.main:app --port 8000
npm --prefix web run dev
```

Open the dashboard at [http://127.0.0.1:5173](http://127.0.0.1:5173) and the interactive API docs at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). The dashboard has a fleet overview with paginated alerts, a station picker and 24-hour plots, and the latest data quality run.

The alert source filter defaults to rules. Switch to **Model** or **All** to change the alert count, tables, and station chart markers. The selection follows you between the fleet overview and station detail until you reload the dashboard.

To preview the standalone demo locally, run `npm --prefix web run build:demo` and then `npm --prefix web run preview`. GitHub Pages builds the demo from the committed JSON snapshot. From a loaded default benchmark with passing quality checks, run `python -m web.export_demo` to regenerate that snapshot.

### Run individual stages

| Make target | Direct command |
| --- | --- |
| `make up` | `docker compose up -d --wait` |
| `make psql` | `docker compose exec db psql -U station_pulse -d station_pulse` with the default database settings |
| `make simulate` | `python -m simulator.simulate` |
| `make load` | `python -m ingest.load_raw` |
| `make transform` | `python -m ingest.transform` |
| `make detect` | Run `python -m detection.rules`, `python -m detection.model`, then `python -m detection.evaluate --out data/evaluation.json` |
| `make api` | `python -m uvicorn api.main:app --port 8000` |
| `make web` | `npm --prefix web run dev` |
| `make down` | `docker compose down` retains the database volume |
| `make reset` | Deletes and recreates the Compose database volume |

For a smaller run, use `python -m station_pulse --days 2 --stations 20 --seed 1` with a fresh database and output directory. The pipeline accepts `--out` and `--report` to set those paths and `--no-up` to use an already running database. For a new seed or station roster, use a separate database and directory so filenames can identify batches within each dataset. A repeat load of the same filenames keeps the original rows. Freshness still measures the age of the original ingestion.

### Tests and API

Run the unit tests with `python -m pytest`. To include the API tests against a populated database, set `STATION_PULSE_INTEGRATION=1` before running pytest. The GitHub Actions workflow runs the normal and intentionally bad batches in separate PostgreSQL 16 service containers. The bad-batch job requires a nonzero dbt exit specifically from `quarantine_rate`. The workflow also installs the pinned frontend dependencies and builds the dashboard.

| Endpoint | Response |
| --- | --- |
| `GET /stations` | Inventory, online status, and latest heartbeat |
| `GET /stations/{id}/health` | Station details, latest 24 hourly bins, and open alerts |
| `GET /alerts?status=open` | Open historical detections, newest first |
| `GET /metrics/summary` | Stations online, open alerts, and completed-session energy for the latest telemetry date |
| `GET /quality/latest` | Test outcomes and quarantine counts by reason |

## Design decisions

- **Raw and quarantine.** PostgreSQL COPY preserves unvalidated telemetry fields as text. A manifest claim and the corresponding COPY commit together. Staging keeps the earliest ingested row for each event ID, parses values, and records one primary reason for each rejected row. Event IDs are unique in staging. Station IDs are required there and unique in the station dimension. Reconciliation accounts for raw rows, staged rows, quarantined rows, and duplicates.
- **Time and late arrivals.** CSVs represent delivery days, and the final file includes the last day's spillover. Raw rows preserve event time, simulated delivery time, and the actual database ingestion timestamp. UTC event time drives the marts and dashboard. An incremental build refreshes the latest 24 hourly bins plus affected older hours from newly ingested batches. The dashboard compares heartbeat age against the latest timestamp in the historical dataset.
- **Quality.** The 2% quarantine threshold uses deduplicated rows as its denominator. Source freshness warns after 15 minutes and fails after 60 minutes, based on actual database ingestion. Staging and marts remain queryable for diagnosis after a failing quality run.
- **Detectors.** Rules replay historical events to measure event-time detection delay. Isolation Forest trains on the first 20 days and scores the next 10 days. Model alert times are stamped at the end of the scored hour, when those features would be available. The detector never reads incident truth. Rules and model output are persisted separately and can both be inspected.
- **Evaluation.** A same-station alert matches an incident from five minutes before its start through 30 minutes after its end. One detected incident contributes one true positive, and unmatched alerts contribute false positives. Untyped model false positives appear in each per-type precision denominator, so per-type false-positive counts should be read independently. The report includes a shared holdout for comparing both detectors.

## Measured results

Default parameters for all figures were 30 days, 300 stations, seed 42. The time covers CSV generation, COPY, dbt freshness and build, both detectors, and evaluation. Docker startup and report assembly are outside that interval.

| Metric | Result |
| --- | ---: |
| Raw events processed | 2,722,213 |
| Unique raw heartbeats | 2,591,774 |
| Stations | 300 |
| Valid staged rows | 2,682,128 |
| Duplicates removed | 26,746 |
| Quarantined rows | 13,339 |
| Quarantine rate | 0.495% |
| Quality checks | 12 dbt tests and 1 source freshness check passed |
| Full pipeline runtime | 93.74 s, measured with Python 3.11 and PostgreSQL 16 on Docker Desktop |

The separate bad batch quarantined 676 of 11,953 deduplicated rows (5.66%) and failed the quarantine rate test.

| Detector | Evaluation period | Detected / injected | Precision | Recall | F1 | Median delay |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Rules | Full 30 days | 75 / 75 | 98.68% | 100.00% | 99.34% | 0 min |
| Isolation Forest | Full 30 days | 5 / 75 | 0.34% | 6.67% | 0.65% | 60 min |
| Combined | Full 30 days | 75 / 75 | 4.90% | 100.00% | 9.34% | 0 min |
| Rules | Days 21–30 | 27 / 27 | 100.00% | 100.00% | 100.00% | 0 min |
| Isolation Forest | Days 21–30 | 5 / 27 | 0.34% | 18.52% | 0.67% | 60 min |
| Combined | Days 21–30 | 27 / 27 | 1.82% | 100.00% | 3.58% | 0 min |

The rules were tuned to this simulator, so the 75-of-75 result describes the injected scenarios on seed 42. The median rule delay was five minutes for overheating and about ten minutes for heartbeat gaps. Immediate detections of the simulated power drops brought the overall median to zero.

The **Isolation Forest failed to improve detection**. It matched 5 of the 75 injected incidents overall at 0.34% precision. The model scored only the final 10 days. On that common holdout, it found 5 of 27 incidents and generated 1,455 false alerts. The rules found all 27. Adding the model left recall at 100% and lowered precision from 100% to 1.82%.

### Résumé bullets

- Built a Python, PostgreSQL, and dbt ELT pipeline that processed 2.72 million simulated EV telemetry events from 300 charging stations and served the results through FastAPI and React.
- Added 12 dbt tests and a source freshness check to GitHub Actions, quarantining 13,339 rows in a seeded benchmark and verifying rejection of a batch with a 5% null-station injection rate.
- Tuned event-time rules to simulated EV charging faults and detected 75 of 75 injected incidents at 98.68% precision. Compared both detectors on a shared holdout, where the Isolation Forest generated 1,455 false alerts.

## Further experiments

- [Independent model calibration](docs/calibration.md) and the [gradual power loss benchmark](docs/stress-benchmark.md).
- [Session-baseline rules](docs/session-baseline.md), [healthy charging reductions](docs/managed-charging-replay.md), and [expected-power detection](docs/expected-power.md).
- [Target reliability and shadow replay](docs/shadow-replay.md), the [commercial charger replay](docs/field-shadow.md), and the [station pilot setup](docs/pilot.md).
