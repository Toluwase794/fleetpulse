# Station Pulse shadow pilot

Start with one participating station and keep the current operator alert policy during the pilot. The pilot runner reads two CSVs and writes a local review report.

## Input files

Export five-minute charging heartbeats with measured delivered power and the vehicle request and site limit applicable to that connector. Use the original UTC timestamp from each target source. Include idle or faulted heartbeats where available and leave missing values blank. Use the same connector ID in both files.

```csv
station_id,event_ts,power_kw,status,vehicle_request_kw,site_limit_kw,vehicle_request_ts,site_limit_ts
```

Export charger status or service intervals with a source event code and incident reference. Use the interval during which the event was active. If an operator has reviewed it, use `confirmed_power_fault` or `expected_behavior` in the assessment column. Leave unreviewed intervals blank.

```csv
station_id,start_ts,end_ts,event_code,assessment,reference
```

Keep field files in an ignored local data directory and preserve the target timestamp provenance. A pair of coincident timestamps alone says little about how the collector recorded them.

## Run and review

```sh
python -m detection.pilot --recording data/pilot/heartbeats.csv --service-log data/pilot/service.csv --out data/pilot/review.json
```

Use the report to check three things before enabling notifications.

1. Review usable target coverage during charging by connector. Investigate missing, stale, or future timestamps before interpreting a quiet period.
2. Review the candidate alerts alongside their overlapping operator records. A time overlap is a lead for review. Leave candidates without matching evidence unresolved until an operator checks them.
3. Investigate confirmed power-fault intervals within the recording that had no candidate alert. Compare input availability during each interval with the source logs.
