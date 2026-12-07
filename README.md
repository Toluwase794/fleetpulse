# Station Pulse

[![Station Pulse CI](https://github.com/Toluwase794/station-pulse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Toluwase794/station-pulse/actions/workflows/ci.yml)

Station Pulse simulates EV charging telemetry, loads it into PostgreSQL 16, validates it with dbt, and serves station health, open alerts, and quality results through FastAPI and a React dashboard.

The 30-day benchmark processed **2.72 million events from 300 charging stations in 93.74 seconds**. Rules detected all 75 injected incidents at 98.68% precision.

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

```sh
python -m venv .venv
# macOS or Linux
source .venv/bin/activate
# Windows PowerShell instead
# .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix web ci
python -m fleetpulse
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
| `make psql` | `docker compose exec db psql -U fleetpulse -d fleetpulse` with the default database settings |
| `make simulate` | `python -m simulator.simulate` |
| `make load` | `python -m ingest.load_raw` |
| `make transform` | `python -m ingest.transform` |
| `make detect` | Run `python -m detection.rules`, `python -m detection.model`, then `python -m detection.evaluate --out data/evaluation.json` |
| `make api` | `python -m uvicorn api.main:app --port 8000` |
| `make web` | `npm --prefix web run dev` |
| `make down` | `docker compose down` retains the database volume |
| `make reset` | Deletes and recreates the Compose database volume |

For a smaller run, use `python -m fleetpulse --days 2 --stations 20 --seed 1` with a fresh database and output directory. The pipeline accepts `--out` and `--report` to set those paths and `--no-up` to use an already running database. For a new seed or station roster, use a separate database and directory so filenames can identify batches within each dataset. A repeat load of the same filenames keeps the original rows. Freshness still measures the age of the original ingestion.

### Tests and API

Run the unit tests with `python -m pytest`. To include the API tests against a populated database, set `FLEETPULSE_INTEGRATION=1` before running pytest. The GitHub Actions workflow runs the normal and intentionally bad batches in separate PostgreSQL 16 service containers. The bad-batch job requires a nonzero dbt exit specifically from `quarantine_rate`. The workflow also installs the pinned frontend dependencies and builds the dashboard.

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

The rules picked up power drops at the first qualifying heartbeat, which brings the overall median delay to zero. The rule median was 5 minutes for overheating and approximately 10 minutes for heartbeat gaps. On the shared holdout, the model added 1,455 false alarms and detected no incidents beyond those already found by rules.

In the [independent calibration experiment](docs/calibration.md), rules detected 19 of 19 test incidents with three false alerts. The model added zero detections within the shared budget of five false alerts.

In the [gradual power loss benchmark](docs/stress-benchmark.md), rules matched 4 of 14 gradual power losses and raised three false alerts across the test window. The calibrated model added zero detections within the same budget.

On fresh stress seed 48, the [session-baseline replacement policy](docs/session-baseline.md#replacement-policy) matched all 23 incidents, including 13 gradual power losses, with zero false alerts. The existing rules matched 12 of 23 with six false alerts.

The [managed charging replay](docs/managed-charging-replay.md#results) exposed a failure mode for the frozen replacement. It raised 6,003 false alerts, including 5,990 during taper-only windows, against a budget of five.

On fresh seed 50, the [expected-power rule](docs/expected-power.md#results) matched all 29 incidents with one false alert. It detected all four faults that started during taper or a site limit while those controls were still active.

On seed 51, the [shadow replay](docs/shadow-replay.md#results) matched all 30 incidents with zero false alerts under mixed missing, stale, and noisy targets. Two forced outages spanning entire faults masked those two incidents.

The [commercial charger replay](docs/field-shadow.md) produced 132 candidate alerts from 12,362 sampled readings on two CCS connectors. The public recording supports candidate review and uses a shared timestamp for both targets.

### Résumé bullets

- Built a Python, PostgreSQL, and dbt ELT pipeline that processed 2.72 million simulated EV telemetry events from 300 charging stations and served the results through FastAPI and React.
- Added 12 dbt tests and a source freshness check to GitHub Actions, quarantining 13,339 rows in a seeded benchmark and verifying rejection of a batch with a 5% null-station injection rate.
- Detected 75 of 75 injected incidents at 98.68% precision using event-time rules and benchmarked them against a chronological Isolation Forest baseline.
