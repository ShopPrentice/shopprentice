# Fusion project checkpoints

Long-running furniture sessions build up conversation history that is not
needed for every follow-up. A checkpoint captures the current **observable**
Fusion state into one compact JSON response and optionally compares it with a
checkpoint saved by a previous client. It is a handoff aid; it does not replace
design validation or manufacturing safety checks.

## Capture

After completing and saving a coherent design or CAM stage, call
`capture_project_checkpoint` on the intended document. The normal MCP
document binding/claim rules apply. If the project uses separate design and
CAM documents, capture each separately and keep their checkpoints together.
Do not take ownership from an active writer.

Example arguments (all optional):

```json
{
  "parameter_names": ["Width", "Height", "TenonDiameter"],
  "handoff": {
    "goal": ["Review the existing stool design"],
    "decisions": ["Keep the current seat shape"],
    "evidence": ["Design validation report for the saved revision: review.json"],
    "remaining": ["Verify joint fit on a physical sample"],
    "next_steps": ["Confirm the linked CAM references the saved design"]
  }
}
```

The result contains:

- Identity: active document name, saved/modified status, cloud lineage ID,
  current and latest version, and cloud processing status; all available
  direct and nested external document references with version/staleness, plus
  observable Derive feature references (which can be omitted from the document
  reference collection). Unavailable derive coverage is explicitly flagged.
- Design: user parameter count, exact requested expressions, unit and native
  internal value, missing names, BRep body and solid counts, timeline marker,
  health counts and all warning/error/rolled-back rows. A deterministic
  fingerprint includes all available user parameter expressions and values,
  BRep names, occurrence paths, world bounding boxes and volumes, and
  observable timeline rows. Groups are traversed without expanding or moving
  the timeline; mesh and other non-BRep geometry are not fingerprinted.
- CAM: if an existing CAM product is present, ordered setup/operation metadata,
  stock/WCS observations, tool numbers, path validity, and the complete existing
  `validate_cam` preflight findings and unverified categories. Its fingerprint
  covers the existing milling inspection snapshot, including selected cutting
  parameters, not actual toolpath coordinates. Unsupported setups are reported
  according to the existing preflight.
- `callerReportedHandoff`: supplied short notes, explicitly unverified.
- `reviewItems`: unsaved/currentness/reference issues, partial observations,
  timeline issues or CAM preflight requiring review.
- `resumeKey`: versioned, self-contained identity and SHA-256 fingerprints.
  `portable` means the document was saved/current and required metadata was
  observable, not structurally valid or approved for production.

Save the JSON locally in your project (e.g. `checkpoint-design.json` and
`checkpoint-cam.json`). The MCP handler does not create/read arbitrary files,
save or alter a Fusion document, claim it, generate toolpaths, simulate, or
post-process. It has no process-local cache dependency or server-side persistence.
Tool dispatch may activate an already bound document as for other tools.

Keep the authoritative CAD files, full validation reports, exact machining
setup and operator approvals separately; reference those artifacts in
`handoff.evidence` rather than pasting their contents. The checkpoint is not
an authorization to perform actions.

## Resume in a new session

Open/claim the intended existing document through the normal workflow; never
make a clean rebuild just because an old session ID is gone. Read the saved
checkpoint and call `capture_project_checkpoint` with the unchanged
`resumeKey` object as the `expected` argument. You can also supply the same
`parameter_names` to display them again. No old server-side session is needed.

`comparison.status`:
- `observations_match`: identity/revision and the observed fingerprints match,
  no review flags. Continue with the relevant, previously documented checks.
- `observations_changed`: identity, version, references, design or CAM
  fingerprint differed; inspect the named sections before proceeding. A different
  lineage ID returns only the mismatch and document identity (no new resumeKey),
  rather than inspecting the wrong document.
- `review_required`: observed metadata matches but either checkpoint is not
  portable or there are known review flags. Inspect the reasons; do not trust
  a prior validation blindly.

A matching fingerprint **does not prove** BRep equality, actual parametric
behavior, joint strength, remaining stock, machine clearance or tooling fit.
The version is the primary identity; fingerprints are conservative metadata
change indicators. Unsaved/modified, outdated or inaccessible data cannot be
treated as a clean portable checkpoint. A renamed document, changed timeline
group presentation or numerical change may result in a conservative mismatch.
If any capture fails, retry only after identifying the cause; never fabricate a
matching key or silently drop findings. A checkpoint should not be used as a
security signature or a substitute for the live inspection/commit workflow.

## Tests

```sh
python3 -m unittest tests.test_project_checkpoint tests.test_cam_inspection -v
python3 tests/benchmark_checkpoint.py
```

Optional native smoke: emit `python3 tests/live_checkpoint_smoke.py` and send
the resulting public fixture script to `execute_script(sandbox=true)` in an
idle Fusion instance. It creates a disposable one-solid parametric fixture,
captures a collapsed timeline group without expanding it, verifies unsaved
state cannot be resumed as clean, detects a changed parameter and checks the
original timeline state. Do not run the test while another session is editing
Fusion. No actual CAM simulation is performed.

The benchmark compares the compact JSON result to an existing full CAM
inspection plus its verification report on a synthetic fixture, not token
counts or subscription costs. Checkpoint capture deliberately does not call
the full design capture (which can move the timeline) or the full design
validation (which can be expensive). Existing validation tools remain the
source of acceptance evidence.

API references: [Document](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Document.htm),
[DocumentReference](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_DocumentReference.htm),
[DeriveFeature](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_DeriveFeature.htm),
[TimelineGroup](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_TimelineGroup.htm),
[Occurrence bodies](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Occurrence_bRepBodies.htm).
