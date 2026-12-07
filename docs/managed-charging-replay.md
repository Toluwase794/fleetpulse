# Healthy charging reductions replay

The `managed` simulator profile starts with the [gradual power loss profile](stress-benchmark.md) and adds two healthy changes in delivered power.

| Healthy behavior | Simulation |
| --- | --- |
| End-of-charge taper | Sessions lasting at least 50 minutes reduce charging power over their final five heartbeats. The multiplier declines from 90% to 50%. |
| Commanded site limit | From 17:00 to 18:00 UTC, a rotating group of sites caps output at 45% of station rating. The control log records only heartbeats where the limit reduces power. |

The simulator records healthy windows in `normal_controls.csv`, independently of fault labels. The session-baseline detector reads the same telemetry it used in the previous experiment. The evaluator consults the control log after scoring, assigning each unmatched alert to taper, limit, both, or outside those windows. The attribution indicates timing overlap.

## Protocol

Run the frozen replacement policy from the [session-baseline experiment](session-baseline.md#replacement-policy) on fresh seed 49. The rule flags a 20% loss for three consecutive readings and retains the existing heartbeat-gap and overheating detectors. Use days 21–30 across 300 stations with the same shared limit of five false alerts.

## Results

The holdout included 6,447 taper windows and 146 effective site-limit windows. Both policies exceeded the false-alert budget.

| Policy | Incidents matched | Gradual power losses matched | False alerts | Median power-loss delay |
| --- | ---: | ---: | ---: | ---: |
| Existing rules | 23 / 23 | 15 / 15 | 6,312 | 85 min |
| Session-baseline replacement | 23 / 23 | 15 / 15 | 6,003 | 25 min |

| False-alert context | Existing rules | Replacement |
| --- | ---: | ---: |
| Charge taper only | 6,301 | 5,990 |
| Commanded limit only | 6 | 10 |
| Both controls | 2 | 3 |
| Outside control windows | 3 | 0 |

The matching metric uses station and time windows, so an alert near an injected fault can match even if a healthy control is active at the same time. The [full report](managed-charging-results.json) contains incident and control counts.

The next experiment should carry charger requests and site limits into telemetry, then compare delivered power with the lower of those two values. Evaluate healthy reductions and failures that overlap an active control in the same replay, using the five-false-alert budget as the promotion gate.

## Reproduce

```sh
docker compose up -d --wait
docker compose exec -T db createdb -U fleetpulse fleetpulse_managed49
POSTGRES_DB=fleetpulse_managed49 python -m fleetpulse --profile managed --seed 49 --no-up --out data/managed/test/raw --report data/managed/test/report.json
python -m detection.session_baseline --replace-rolling --test-db fleetpulse_managed49 --controls data/managed/test/raw/normal_controls.csv --false-alert-budget 5 --out data/managed/replay.json
```

On PowerShell, set `$env:POSTGRES_DB` before running the pipeline command.
