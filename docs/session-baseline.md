# Session-baseline power loss experiment

The existing power-drop rule compares each heartbeat with a rolling one-hour median. During a gradual decline the median can fall with the station's output. This experiment holds the baseline fixed within each charging session and measures whether that helps detect more gradual power losses.

The detector takes the median of the first three consecutive five-minute charging heartbeats whose range is at most 10% of their median. It looks for that stable window within the first six heartbeat slots. It restarts at session boundaries, idle readings, or a heartbeat gap longer than 15 minutes. Short gaps reset the consecutive-loss count. Each candidate emits at most one alert per session.

## Evaluation protocol

The validation grid tests 20–60% loss in five-point increments and requires two, three, or four consecutive low readings. On days 21–30 of stress seed 45, selection maximizes gradual power losses detected beyond the existing rules, subject to a shared budget of five false alerts. Ties prefer fewer false alerts, then fewer candidate alerts. Abstention is available if no candidate adds a detection within budget. The selected policy is frozen before reading days 21–30 of stress seed 47.

The evaluation reuses the same incident windows as the [gradual power loss benchmark](stress-benchmark.md). Alerts are scored from their actual event timestamps. Both rule and candidate alerts count toward the combined budget. The experiment records results separately from the operational alert table.

## Results

Validation selected a 20% loss for three consecutive readings. The candidate matched all 16 validation power losses, including eight the rolling rule missed. The combined policy matched all 26 incidents with two false alerts.

| Policy | Test incidents matched | Gradual power losses matched | False alerts | Within budget |
| --- | ---: | ---: | ---: | --- |
| Existing rules | 16 / 26 | 1 / 11 | 8 | No |
| Session-baseline detector | 11 / 26 | 11 / 11 | 0 | Yes |
| Existing rules plus session baseline | 26 / 26 | 11 / 11 | 8 | No |

The candidate caught ten power losses missed by the existing rules, with a median power-loss detection delay of 45 minutes. The existing rules contributed seven false power-drop alerts and one false heartbeat-gap alert. The combined policy therefore exceeded the budget even though the candidate emitted zero false alerts. The [machine-readable report](session-baseline-results.json) includes the validation grid, metrics by incident type, and the extra detections.

The next experiment should substitute the session-baseline detector for the rolling power-drop rule while keeping heartbeat-gap and overheating detection. Score that policy on a new stress seed with the same false-alert budget.

## Reproduce

Generate stress seed 45 using the [stress benchmark commands](stress-benchmark.md#reproduce). Load a separate database for seed 47.

```sh
docker compose exec -T db createdb -U fleetpulse fleetpulse_stress47
POSTGRES_DB=fleetpulse_stress47 python -m fleetpulse --profile stress --seed 47 --no-up --out data/stress/session-test/raw --report data/stress/session-test/report.json
python -m detection.session_baseline --validation-db fleetpulse_stress45 --test-db fleetpulse_stress47 --false-alert-budget 5 --out data/stress/session-baseline.json
```

On PowerShell, set `$env:POSTGRES_DB` before running the pipeline command.
