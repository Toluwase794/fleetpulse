# Expected-power fault detection

The `contextual` simulator profile records vehicle-requested power and the site's commanded power limit on heartbeats. Requested power includes healthy end-of-charge taper and ordinary demand variation. The site limit captures curtailment. Both values are set before the simulator applies delivery noise or injected failures.

The detector compares delivered power with the lower of the two targets. It emits an alert after a shortfall of at least 20% for three consecutive five-minute readings. An idle reading, missing target, zero target, or telemetry gap resets the count. The replay combines this detector with the existing heartbeat-gap and overheating rules.

Both the original and contextual CSV formats load through the same raw schema. Staging preserves typed target values, permits missing targets from older telemetry, and quarantines invalid supplied values. This experiment evaluates alerts offline from staged data.

## Fresh-seed protocol

The holdout is days 21–30 of seed 50 across 300 stations, with a budget of five false alerts. The profile adds four power faults that start under healthy controls: two begin during taper and two during an effective site limit. A control case passes only if the detector raises an alert during both the fault and the control window. The separate fleet metric follows the [existing incident-window matcher](calibration.md).

## Results

| Policy | Incidents matched | Power losses matched | False alerts | Median power-loss delay |
| --- | ---: | ---: | ---: | ---: |
| Existing rules | 28 / 29 | 13 / 14 | 6,495 | 65 min |
| Session-baseline replacement | 29 / 29 | 14 / 14 | 6,155 | 25 min |
| Expected-power replacement | 29 / 29 | 14 / 14 | 1 | 35 min |

The expected-power detector caught both taper faults in 15 minutes and both site-limit faults in 20 minutes. It produced zero false power-loss alerts across 6,633 taper windows and 157 effective site-limit windows. The retained heartbeat-gap rule produced the only false alert. All 131,133 staged charging heartbeats in the holdout carried both targets. See the [full report](expected-power-results.json) for per-incident scores.

The next check is to replay missing, stale, and noisy targets. Use that replay to define when the rule can trust a target, then run the detector in shadow mode against recorded station telemetry before enabling operator alerts.

## Reproduce

```sh
docker compose up -d --wait
docker compose exec -T db createdb -U fleetpulse fleetpulse_context50
POSTGRES_DB=fleetpulse_context50 python -m fleetpulse --profile contextual --seed 50 --no-up --out data/contextual/test/raw --report data/contextual/test/report.json
python -m detection.expected_power --test-db fleetpulse_context50 --controls data/contextual/test/raw/normal_controls.csv --false-alert-budget 5 --out data/contextual/expected-power.json
```

On PowerShell, set `$env:POSTGRES_DB` before running the pipeline command.
