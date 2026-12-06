# Gradual power loss benchmark

The stress profile replaces abrupt power drops with 60–120 minute declines. Power falls at each five-minute heartbeat until the station reaches 20–60% of the power it would otherwise deliver. These failures keep the `power_drop` incident label so the evaluation can compare them with the original benchmark. Silence and overheating use their original injection logic.

Healthy telemetry now includes a seven-day cycle in session-start probability and four-hour swings in charging power. The session-start multiplier ranges from 60–100%. The power multiplier ranges from 80–100%, with phase shifts by station and day. These healthy changes carry no incident labels.

## Protocol

Train the existing Isolation Forest candidates on seed 42 in the original profile, days 1–20. Calibrate on stress-profile seed 45 and score stress-profile seed 46, using days 21–30 from each 300-station run. Rules and the calibrated model share the same budget of five false alerts per holdout. The split tests how the existing detector handles a shift in operating conditions.

## Results

On validation, the rules matched 18 of 26 incidents, including 8 of 16 gradual power losses, with two false alerts. Neither model variant matched an incident within the remaining allowance of three false alerts, so calibration selected abstention.

| Policy | Test incidents matched | Gradual power losses matched | False alerts | Within budget |
| --- | ---: | ---: | ---: | --- |
| Rules | 17 / 27 | 4 / 14 | 3 | Yes |
| Original Isolation Forest cutoff | 6 / 27 | 3 / 14 | 892 | No |
| Calibrated Isolation Forest | 0 / 27 | 0 / 14 | 0 | Yes |
| Rules plus calibrated Isolation Forest | 17 / 27 | 4 / 14 | 3 | Yes |

The rule alerts matched all six heartbeat gaps and all seven overheating incidents. All ten misses were gradual power losses. The median delay among detected power losses was 45 minutes. The [machine-readable report](stress-results.json) provides both splits and the full metrics.

For the next experiment, compare the current rolling baseline with a detector that measures sustained power loss relative to the start of each charging session. Tune on the validation seed and evaluate on a fresh stress seed at the same false-alert budget.

## Reproduce

Load the original seed-42 benchmark into `fleetpulse` using the [quickstart](../README.md#quickstart), then create two empty databases and run the stress-profile simulations. The same calibration command evaluates both feature variants, freezes the choice on seed 45, and scores seed 46.

```sh
docker compose exec -T db createdb -U fleetpulse fleetpulse_stress45
docker compose exec -T db createdb -U fleetpulse fleetpulse_stress46
POSTGRES_DB=fleetpulse_stress45 python -m fleetpulse --profile stress --seed 45 --no-up --out data/stress/validation/raw --report data/stress/validation/report.json
POSTGRES_DB=fleetpulse_stress46 python -m fleetpulse --profile stress --seed 46 --no-up --out data/stress/test/raw --report data/stress/test/report.json
python -m detection.calibrate --train-db fleetpulse --validation-db fleetpulse_stress45 --test-db fleetpulse_stress46 --false-alert-budget 5 --out data/stress/report.json
```

On PowerShell, set `$env:POSTGRES_DB` before each pipeline command.
