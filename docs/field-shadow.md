# Commercial charger shadow replay

This replay uses DESL at EPFL's public measurements from two CCS connectors at one commercial charging station in Switzerland. The frozen Station Pulse rule flags a shortfall of at least 20% for three consecutive five-minute readings. [Dataset and measurement definitions](https://github.com/DESL-EPFL/Level-3-EV-charging-dataset/blob/680bc3bb751f86a47db32a5641f09dcfa079caae/README.md)

## Signal mapping

| Station Pulse input | EPFL source |
| --- | --- |
| Delivered power | `P`, the measured AC charging power |
| Vehicle request | `Preq`, the recorded vehicle power request |
| Commanded limit | `Pset`, the recorded charging station setpoint for the connector |
| Heartbeat and target timestamps | The shared one-minute measurement timestamp |

The workbook reports watts. The adapter converts them to kilowatts and treats each connector-session as a separate trace. The primary replay keeps the readings at minutes divisible by five. The other four offsets show sensitivity to which minute is sampled. Each replay uses observed values and preserves gaps. The source clock has no timezone offset. The adapter applies a fixed offset to preserve its recorded intervals, without inferring the timestamps' real UTC instants.

This recording can show whether the rule flags a sustained difference between measured power and recorded targets. The shared timestamp leaves independent target freshness unmeasured. The published power reading is on the AC side, and the workbook has no fault labels. The adapter treats rows with a recorded session ID as charging context and preserves zero targets. Candidate counts measure the volume of alerts to review.

## Results

The pinned workbook contained 61,816 session readings across 1,878 connector-sessions. The main replay used 12,362 five-minute readings. Of these, 12,352 had usable nonzero targets according to the co-timestamped inputs. The remaining ten had a zero target.

| Sampling minute offset | Recorded readings | Usable target pairs | Candidate alerts |
| --- | ---: | ---: | ---: |
| 0 | 12,362 | 12,352 | 132 |
| 1 | 12,340 | 12,329 | 125 |
| 2 | 12,359 | 12,352 | 132 |
| 3 | 12,369 | 12,360 | 133 |
| 4 | 12,386 | 12,378 | 134 |

The primary replay flagged 130 connector-sessions. Two alerts triggered while the connector setpoint was below the vehicle request. Three triggered with zero measured power and a positive target. These conditions provide starting points for review. The next field check should pair candidate alerts with charger status or service records and replay separately timestamped target signals to measure freshness coverage before enabling notifications.

## Reproduce

Download [Measurement_data.xlsx at the pinned source revision](https://github.com/DESL-EPFL/Level-3-EV-charging-dataset/blob/680bc3bb751f86a47db32a5641f09dcfa079caae/Measurement_data.xlsx) to `data/field-epfl/`. Its SHA-256 is `a0a489e2897ec79235ed914376ab7751ab21c68418543234a60042eaee73a89c`. The adapter uses the optional `openpyxl` package. Phase 0 is the primary replay. Repeat with phases 1–4 for sampling sensitivity.

```sh
python -m pip install openpyxl
python scripts/prepare_epfl_shadow.py data/field-epfl/Measurement_data.xlsx data/field-epfl
python -m detection.shadow --recording data/field-epfl/phase-0.csv --out data/field-epfl/alerts-0.json
```
