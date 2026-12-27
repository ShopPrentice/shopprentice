# Existing milling CAM: read-only preflight

The Fusion Manufacture workspace's valid-toolpath indicator is not an
acceptance test for a woodworking job. A generated toolpath can still skip
a small pocket, leave material that overloads the finishing cutter, or
collide with a real fixture that was never modeled.

Two MCP tools inspect existing milling setups in the session's document,
including from the Design workspace. They do not create a CAM product,
change parameters, regenerate or clear paths, activate a setup, save,
simulate, or post-process.

## Inspect

`capture_cam()` returns a snapshot of existing setups:

- operation ID, strategy, generation, effective suppression and optional
  state (including parent folders/patterns);
- existing path validity, Fusion's `checkToolpath` result, errors and warnings;
- selected tool geometry and cutting parameters, including whether each
  parameter is enabled, its expression and evaluated value;
- setup stock mode, selected stock parameters, model/solid-stock and fixture
  entries, machine/simulation-model metadata, WCS matrix;
- world-axis-aligned envelopes of model and solid-stock entities.

Specify an exact `setup_name` to limit the query to one setup. For native
machining estimates use, for example:

```json
{"setup_name": "A", "rapid_feed_mm_min": 5000}
```

Estimates use the Fusion API with 100% feed scale, the requested rapid rate
(converted from mm/min to the documented API input cm/s) and zero requested
tool-change time. Native Fusion versions can ignore these settings; the
actual effective rapid rate inferred from reported distance/time and other
reported time are provided. Setup estimates are native aggregates, not a
sum of individual operation times (which could undercount patterns). They
are not returned for an incompletely validated or optional-operation setup.
They exclude manual clamping, flipping and glue curing. Without an explicit
rapid rate, no time estimate is requested.

Lengths from CAM float parameters and BRep bounding boxes are converted
from cm to mm; CAM linear velocities are already mm/min. Fusion
`Setup.workCoordinateSystem.asArray()` translations are in mm in the
tested API version (checked against actual BRep stock coordinates); the
matrix is row-major. WCS refers to the CAD/CAM document coordinates, not a
machine's physically probed G54. Fixed stock dimensions are the configured
dimensions; solid stock bounds are world-axis-aligned, not a transformed
stock mesh. Relative, cylinder, tube, and previous-setup stock envelopes
are not computed.

## Validate

`validate_cam()` (or `{"setup_name": "A"}`) returns a compact list of
findings, operation counts and explicitly unverified checks.

- `failed`: observed error such as a missing/stale path, operation error,
  missing selected solid stock/model, or tool missing/unavailable.
- `needs_review`: warnings (including generated paths that skip pockets),
  unsupported setup types, missing fixture/holder/simulation metadata,
  unknown state or other unresolved conditions.
- `preflight_passed`: supported metadata and existing-path checks passed.
  **This never means machine-ready.** The result always has
  `simulationPerformed: false` and `machineReady: false`.

Enabled setup, tool and cutting parameter errors fail preflight even when
the numeric value looks valid. Warnings require review. Disabled parameters
are skipped. A diagnostic with unknown parameter enablement, an unreadable
setup error or warning flag, or a selected fixture without bounds requires
review.

Suppressed operations are excluded from active path validation. Optional
operations are explicitly marked for review. In-progress generation and
unknown fields are not treated as successful verification. A model extending
outside the union bounding box of selected solid stock is flagged for review,
but a model inside that envelope does **not** prove all required material is
present (e.g. a hollow, precut or glued-up blank).

## Compact output

Use `mode: "summary"` for all current preflight findings and setup counts,
or `mode: "diff"` with a previous `snapshotId` as `baseline_id` after changes.
Use `mode: "full"` for detailed inspection. See
[compact inspection output](inspection-output.md).

## Before machining

A read-only preflight neither measures remaining material nor checks
gouges, tool/holder/clamp/machine collisions, axis travel, bridge connectivity,
or workpiece registration across flips. Run Fusion's actual simulation and
review real stock, machine, tools, fixtures and work offsets separately.
The public CAM scripting interfaces used here do not perform that simulation.
Do not substitute a valid path or metadata-only report for it.

## Regression tests

```sh
python -m unittest tests.test_cam_inspection -v
```

The tests exercise units, warning paths, stale/missing paths, nested
suppression, unknown/optional states, missing stock/holder/fixtures, setup
selection and native estimate inputs using mocks without Fusion.
