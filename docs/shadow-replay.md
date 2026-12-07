# Target reliability and shadow replay

Shadow mode reads a timestamped recording and writes candidate alerts to a local JSON file. It requires both target values and their own timestamps. Each target must be finite, nonnegative, and no more than five minutes old at the heartbeat. Future-dated targets are rejected. An invalid or zero target clears the three-reading shortfall streak.

## Test protocol

The replay uses a captured recording from the 300-station contextual simulator, seed 51, with days 21–30 scored. For the simulated capture, both target timestamps equal the heartbeat timestamp before any perturbation. The rule keeps the 20% shortfall threshold and three consecutive readings from the previous experiment. The retained heartbeat-gap and overheating rules count toward the five-false-alert budget.

| Scenario | Target changes |
| --- | --- |
| Clean | Replay the complete capture |
| Missing | Drop the vehicle request in roughly 2% of randomly selected station half-hour blocks |
| Stale | Age the site-limit timestamp to 15 minutes in a separate roughly 2% of blocks |
| Noisy | Multiply each present target by independent noise bounded at ±15% |
| Mixed | Apply the same missing blocks, stale blocks, and noise together |
| Fault dropout | Remove the request throughout one taper fault and stale the site limit throughout one commanded-limit fault |

## Results

| Replay | All incidents matched | Power losses matched | False alerts | Median power-loss delay | Control-overlap faults caught during the control |
| --- | ---: | ---: | ---: | ---: | ---: |
| Clean | 30 / 30 | 17 / 17 | 0 | 30 min | 4 / 4 |
| Missing | 30 / 30 | 17 / 17 | 0 | 30 min | 4 / 4 |
| Stale | 30 / 30 | 17 / 17 | 0 | 30 min | 4 / 4 |
| Noisy | 30 / 30 | 17 / 17 | 0 | 35 min | 4 / 4 |
| Mixed | 30 / 30 | 17 / 17 | 0 | 35 min | 4 / 4 |
| Fault dropout | 28 / 30 | 15 / 17 | 0 | 30 min | 2 / 4 |

In the mixed replay, the gate rejected 2,581 charging heartbeats with missing targets and 2,577 with stale targets. The forced outages masked both affected faults. The [full report](shadow-replay-results.json) gives target availability and incident counts for each scenario.

The standalone shadow runner wrote 17 candidate alerts from the simulated recording. A field replay needs a station export with the independent target timestamps below. Field review should measure target availability and audit candidate alerts before operator rollout. A separate target-health signal can surface periods in which power-loss detection lacks usable inputs.

## Reproduce

```sh
docker compose up -d --wait
docker compose exec -T db createdb -U station_pulse station_pulse_context51
POSTGRES_DB=station_pulse_context51 python -m station_pulse --profile contextual --seed 51 --no-up --out data/shadow/seed51/raw --report data/shadow/seed51/pipeline-report.json
python -m detection.shadow --simulate-db station_pulse_context51 --controls data/shadow/seed51/raw/normal_controls.csv --recording data/shadow/seed51/recording.csv --out data/shadow/seed51/replay.json
```

On PowerShell, set `$env:POSTGRES_DB` before the pipeline command. Use a new recording path for each export.

For a field recording, supply staged heartbeat rows sorted by station and event timestamp, with one heartbeat per station and timestamp. Use this header and timezone offsets on all timestamps. Empty target fields represent missing telemetry.

```csv
station_id,event_ts,power_kw,status,vehicle_request_kw,site_limit_kw,vehicle_request_ts,site_limit_ts
```

```sh
python -m detection.shadow --recording path/to/recording.csv --out data/shadow/field-alerts.json
```
