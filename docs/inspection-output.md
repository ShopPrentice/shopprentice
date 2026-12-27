# Compact inspection output

An agent should not repeatedly send every successful contact, operation,
tool parameter and stock bound back through its context. Use these optional
output modes on **`validate_design`**, **`capture_cam`** and **`validate_cam`**.
The same underlying design checks / CAM snapshot run in every mode; modes
only change presentation. The existing no-mode call retains its original
full response for backward compatibility.

- `{"mode":"summary"}` — current result and all reported failures, warnings,
  review findings and advisories. Design summaries omit the routine contact
  list and the membership of a single connected cluster, not weak
  connections or disconnected clusters. The dependency report is preserved
  verbatim (even a pass can contain notes). CAM capture summaries include
  the full preflight findings for current active operations, counts and
  requested setup estimates; no existing state is certified machine-ready.
- `{"mode":"diff","baseline_id":"<snapshotId>"}` — fresh current summary
  (including unchanged findings) and all changed fields relative to that
  explicit baseline. A green or unchanged diff is not a substitute for
  verification. CAM setup and operation arrays are matched by unique
  operation ID, not by list position; reordering and addition/removal are
  represented explicitly. Other changed lists are returned as lists.
- `{"mode":"full"}` — full current report with a snapshot ID for later
  comparison. Use full when investigating a failing finding or reviewing
  details that are not present in the summary.

## Typical agent calls

```json
{"mode":"summary","rapid_feed_mm_min":5000}
```

Send to `capture_cam`, then retain its `snapshotId`. After an authorized
feed or tooling adjustment, compare using the **same** tool and options:

```json
{"mode":"diff","baseline_id":"<snapshotId>","rapid_feed_mm_min":5000}
```

For example, a changed feed is represented by a path into the setup ID and
operation ID, with `before` and `after` values. If the output contains an
unchanged warning, it remains in `current.findings`. A resolved warning is
absent from current findings and appears as a changed field in the diff.
To compare design parameter or sketch edits, use the existing `get_changes`
tool (with its cursor), and `capture_design` for geometric bounds. A
`validate_design` diff compares **validation reports**, not the complete
design geometry.

Explicit-mode calls keep bounded full reports in a process-local cache
(max 12 entries / 8 MiB), scoped to the current live document identity,
session and tool options. No arbitrary paths are accepted or documents
tagged. Baselines expire on eviction, close/reopen, or add-in restart.
If a baseline is invalid, take a new summary rather than interpreting it
as zero changes. If a snapshot is too large to retain, `snapshotId:null`
and an explicit note are returned. Every diff returns a newly captured
snapshot ID for the next turn. A diff with many edits can be larger than a
summary.

Compact summary/diff JSON uses fewer formatting characters. Legacy full
output retains the original format. No validation checks are bypassed,
no product is created, no paths are regenerated and no NC is posted.
The measurement of output bytes is a proxy for context size, not token
billing, model runtime or proof of machining safety.

## Checks

```sh
python -m unittest tests.test_report_output tests.test_cam_inspection -v
python tests/test_replication_check.py
python tests/test_detail_after_replicate.py
python -m tests.benchmark_report_output
```

The report tests exercise full/summary/diff equivalence, warning retention,
parameter changes, ordered operation identity, null vs missing values, cache
bounds/eviction, and rejection of a baseline from another live document,
session or tool scope.
