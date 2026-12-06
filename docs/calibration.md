# Isolation Forest calibration

The experiment asks whether a calibrated model can add incident coverage to the rules within a budget of five false alerts per 10-day, 300-station holdout. The rules retain their deployed thresholds and share that cap with the model in the combined policy. Each policy is judged against the same cap on the test seed. Actual false-alert counts can differ.

| Split | Simulator seed | Days used | Station-hours |
| --- | ---: | --- | ---: |
| Training | 42 | 1–20 | 144,000 |
| Validation | 43 | 21–30 | 72,000 |
| Test | 44 | 21–30 | 72,000 |

The experiment compares the original power features in kW with power divided by each charger's rated kW. Both variants retain peak temperature, event count, and error count. Threshold selection favors incidents missed by rules, then overall model coverage, then fewer false alerts. Equal scores enter together, and abstaining is a candidate. The selected variant and threshold are frozen before the test dataset is read. The original model's 2% contamination cutoff is included as a reference. All comparisons use the pipeline's existing incident matching windows.

## Results

Rules found all 26 validation incidents with two false alerts. To stay within the shared budget of five, the model could add at most three false alerts. Every threshold that matched a validation incident exceeded that allowance for both feature variants, so calibration selected abstention.

| Policy | Test incidents detected | Test false alerts | Within budget |
| --- | ---: | ---: | --- |
| Rules | 19 / 19 | 3 | Yes |
| Original Isolation Forest cutoff | 3 / 19 | 1,295 | No |
| Calibrated Isolation Forest | 0 / 19 | 0 | Yes |
| Rules plus calibrated Isolation Forest | 19 / 19 | 3 | Yes |

The calibrated model added zero detections. Keep rules as the operating default for these incident scenarios. The [machine-readable report](calibration-results.json) includes both splits, per-incident-type scores, and detection delays.

The next experiment should hold out subtler failures, such as gradual loss of power, alongside ordinary demand swings. Those cases let us measure whether a model catches actionable incidents the rules miss at the same alert budget.

## Reproduce

Load the default seed-42 benchmark into `fleetpulse` per the [quickstart](../README.md#quickstart). Create two empty PostgreSQL databases. Run each experiment seed in its own database and output directory.

```sh
docker compose exec -T db createdb -U fleetpulse fleetpulse_validation43
docker compose exec -T db createdb -U fleetpulse fleetpulse_test44
POSTGRES_DB=fleetpulse_validation43 python -m fleetpulse --no-up --seed 43 --out data/calibration/validation/raw --report data/calibration/validation/report.json
POSTGRES_DB=fleetpulse_test44 python -m fleetpulse --no-up --seed 44 --out data/calibration/test/raw --report data/calibration/test/report.json
python -m detection.calibrate --train-db fleetpulse --validation-db fleetpulse_validation43 --test-db fleetpulse_test44 --false-alert-budget 5 --out data/calibration/report.json
```

On PowerShell, set `$env:POSTGRES_DB` before each corresponding pipeline command. Pass the three explicit database names to the calibration command.
