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

## Replacement policy

The replacement experiment keeps the validated 20% loss threshold and three consecutive readings. It uses session-baseline alerts for power loss and retains existing heartbeat-gap and overheating alerts. The original rules serve as the reference on stress seed 48, days 21–30, with the same budget of five false alerts. The report records both extra detections and incidents lost relative to the existing rules.

| Policy on stress seed 48 | Incidents matched | Gradual power losses matched | False alerts | Median power-loss delay |
| --- | ---: | ---: | ---: | ---: |
| Existing rules | 12 / 23 | 2 / 13 | 6 | 60 min |
| Replacement | 23 / 23 | 13 / 13 | 0 | 55 min |

The replacement recovered 11 gradual losses and retained every detection made by the existing rules. Its five heartbeat-gap and five overheating detections were all correct. The [machine-readable report](session-replacement-results.json) includes per-incident-type scores and delays. As a regression check, the replacement also matched all 15 abrupt power drops and all 27 incidents overall on the original seed-42 holdout, with zero false alerts.

The next test should add healthy end-of-charge taper and commanded power limits to the simulator. Apply the frozen policy to that replay and count whether normal reductions trigger alerts before promoting the detector.

## Reproduce

Generate stress seed 45 using the [stress benchmark commands](stress-benchmark.md#reproduce). Load a separate database for seed 47.

```sh
docker compose exec -T db createdb -U fleetpulse fleetpulse_stress47
POSTGRES_DB=fleetpulse_stress47 python -m fleetpulse --profile stress --seed 47 --no-up --out data/stress/session-test/raw --report data/stress/session-test/report.json
python -m detection.session_baseline --validation-db fleetpulse_stress45 --test-db fleetpulse_stress47 --false-alert-budget 5 --out data/stress/session-baseline.json
```

On PowerShell, set `$env:POSTGRES_DB` before running the pipeline command.

To test the frozen replacement policy on seed 48, use a separate database and the `--replace-rolling` flag.

```sh
docker compose exec -T db createdb -U fleetpulse fleetpulse_stress48
POSTGRES_DB=fleetpulse_stress48 python -m fleetpulse --profile stress --seed 48 --no-up --out data/stress/replacement-test/raw --report data/stress/replacement-test/report.json
python -m detection.session_baseline --replace-rolling --test-db fleetpulse_stress48 --false-alert-budget 5 --out data/stress/session-replacement.json
```
