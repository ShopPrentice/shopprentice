"""Portable, read-only observations for resuming a Fusion project.

No Fusion add-in session IDs, filesystem paths, or server-side cache is needed
to compare a checkpoint. This is not a geometry or manufacturing certificate.
"""
import hashlib
import json
from datetime import datetime, timezone

from .cam_inspection import _collection, _get, _finite, inspect_cam, validate_snapshot

SCHEMA_VERSION = 1
MAX_SELECTED_PARAMETERS = 32
HANDOFF_FIELDS = ("goal", "decisions", "evidence", "remaining", "next_steps")
HEALTH = {0: "healthy", 1: "warning", 2: "error", 3: "suppressed",
          4: "rolled_back", 5: "unknown"}
LIMITATIONS = [
    "Fingerprints compare observed metadata, not full BRep geometry, parameter dependencies or toolpath coordinates.",
    "Design connectivity, interference, fit and strength are not validated by checkpoint capture.",
    "CAM preflight does not establish stock removal, collisions, workholding or machine readiness.",
    "Caller-reported decisions and evidence are not verified by this tool.",
]


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _number(value):
    return (round(float(value), 8) or 0.0) if _finite(value) else None


def find_products(doc):
    """Enumerate existing products without relying on a missing-type lookup.

    Some Fusion builds raise RuntimeError for itemByProductType on an absent
    product. An unreadable collection is not evidence that CAM is absent.
    """
    products = _collection(_get(doc, "products"))
    if products is None:
        raise RuntimeError("Document product collection is unavailable")
    found = {}
    for product in products:
        kind = _get(product, "productType")
        if not isinstance(kind, str) or not kind:
            raise RuntimeError("Document product type is unavailable")
        if kind in ("DesignProductType", "CAMProductType"):
            if kind in found:
                raise RuntimeError("Ambiguous document product: " + kind)
            found[kind] = product
    return found


def _file(data_file):
    return {"id": _get(data_file, "id"), "name": _get(data_file, "name"),
            "version": _get(data_file, "versionNumber"),
            "latestVersion": _get(data_file, "latestVersionNumber"),
            "complete": _get(data_file, "isComplete")}


def _identity(doc):
    return {"name": _get(doc, "name"), "saved": _get(doc, "isSaved"),
            "modified": _get(doc, "isModified"), "upToDate": _get(doc, "isUpToDate"),
            "file": _file(_get(doc, "dataFile"))}


def _reference_row(ref):
    return {"file": _file(_get(ref, "dataFile")), "outOfDate": _get(ref, "isOutOfDate"),
            "valid": _get(ref, "isValid"), "referencedVersion": _get(ref, "version")}


def _reference_incomplete(row):
    f = row["file"]
    return (row["outOfDate"] is not False or row["valid"] is not True
            or f["id"] is None or f["version"] is None
            or (f["latestVersion"] is not None and f["version"] != f["latestVersion"])
            or (row["referencedVersion"] is not None and row["referencedVersion"] != f["version"]))


def _references(doc, design):
    # allDocumentReferences includes nested assemblies but may not expose
    # every derive dependency. Also inspect existing DeriveFeature references
    # explicitly; a throwing/unavailable property is unknown, not no link.
    refs = _collection(_get(doc, "allDocumentReferences"))
    items = None if refs is None else sorted(
        [_reference_row(ref) for ref in refs], key=lambda value: json.dumps(value, sort_keys=True))
    derive_items = []
    coverage = "not_applicable" if design is None else "observed"
    if design is not None:
        root = _get(design, "rootComponent")
        occurrences = _collection(_get(root, "allOccurrences"))
        if root is None or occurrences is None:
            coverage = "unknown"
        else:
            components = [(None, root)] + [(_get(o, "fullPathName"), _get(o, "component"))
                                           for o in occurrences]
            for path, comp in components:
                features = _collection(_get(_get(comp, "features"), "deriveFeatures"))
                if features is None:
                    coverage = "unknown"
                    continue
                for feature in features:
                    ref = _get(feature, "documentReference")
                    row = _reference_row(ref)
                    derive_items.append({"occurrence": path, "feature": _get(feature, "name"),
                                         "reference": row})
    return {"scope": "all_document_references_plus_derive",
            "items": items, "deriveCoverage": coverage,
            "deriveItems": sorted(derive_items, key=lambda value: json.dumps(value, sort_keys=True))}


def _point(point):
    if point is None:
        return None
    coords = [_number(_get(point, axis)) for axis in ("x", "y", "z")]
    return [round(x * 10, 6) for x in coords] if None not in coords else None


def _body_rows(design):
    root = _get(design, "rootComponent")
    occurrences = _collection(_get(root, "allOccurrences"))
    if root is None or occurrences is None:
        return None
    rows = []
    for path, component in [(None, root)] + [(_get(o, "fullPathName"), o) for o in occurrences]:
        bodies = _collection(_get(component, "bRepBodies"))
        if bodies is None:
            return None
        for body in bodies:
            bb = _get(body, "boundingBox")
            rows.append({"occurrence": path, "name": _get(body, "name"),
                         "solid": _get(body, "isSolid"),
                         "volumeCm3": _number(_get(body, "volume")),
                         "minMm": _point(_get(bb, "minPoint")),
                         "maxMm": _point(_get(bb, "maxPoint"))})
    return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))


def _timeline_rows(timeline):
    # Traverse collapsed groups via their collection, never expand or roll.
    rows = []
    def visit(collection, path):
        items = _collection(collection)
        if items is None:
            return False
        for index, item in enumerate(items):
            location = path + [index]
            if _get(item, "isGroup") is True:
                if not visit(item, location):
                    return False
                continue
            health = _get(item, "healthState")
            rows.append({"path": location, "name": _get(item, "name"),
                         "health": HEALTH.get(health, "unknown"),
                         "suppressed": _get(item, "isSuppressed"),
                         "rolledBack": _get(item, "isRolledBack"),
                         "message": _get(item, "errorOrWarningMessage")})
        return True
    return rows if visit(timeline, []) else None


def _design(design, selected):
    if design is None:
        return {"available": False}, None, ["DESIGN_NOT_AVAILABLE"]
    params = _collection(_get(design, "userParameters"))
    param_rows = None if params is None else sorted([
        {"name": _get(p, "name"), "expression": _get(p, "expression"),
         "unit": _get(p, "unit"), "valueInternal": _number(_get(p, "value"))}
        for p in params], key=lambda p: str(p["name"]))
    timeline = _get(design, "timeline")
    design_type = _get(design, "designType")
    # Direct designs have no parametric history; do not invent a timeline.
    direct = design_type == 0
    rows = [] if direct else _timeline_rows(timeline)
    marker = _get(timeline, "markerPosition")
    count = _get(timeline, "count")
    bodies = _body_rows(design)
    issues = []
    if param_rows is None or any(p["name"] is None or p["expression"] is None
                                for p in param_rows):
        issues.append("USER_PARAMETERS_INCOMPLETE")
    if bodies is None or any(b["minMm"] is None or b["maxMm"] is None
                             or b["solid"] is None or b["volumeCm3"] is None for b in bodies):
        issues.append("BODY_METADATA_INCOMPLETE")
    if rows is None:
        issues.append("TIMELINE_UNAVAILABLE")
    if not direct and (marker is None or count is None or marker != count):
        issues.append("TIMELINE_NOT_AT_END_OR_UNKNOWN")
    by_name = {p["name"]: p for p in (param_rows or [])}
    missing = [name for name in selected if name not in by_name]
    if missing:
        issues.append("SELECTED_PARAMETERS_MISSING")
    health = {name: sum(r["health"] == name for r in (rows or []))
              for name in HEALTH.values()}
    findings = [r for r in (rows or []) if r["health"] in ("warning", "error", "rolled_back")]
    if findings:
        issues.append("TIMELINE_REVIEW_REQUIRED")
    if health["unknown"]:
        issues.append("TIMELINE_HEALTH_PARTLY_UNKNOWN")
    detail = {"designType": design_type, "parameters": param_rows,
              "timeline": {"marker": marker, "count": count, "rows": rows}, "bodies": bodies}
    summary = {"available": True, "designType": design_type,
               "userParameterCount": None if param_rows is None else len(param_rows),
               "selectedParameters": [by_name[n] for n in selected if n in by_name],
               "missingParameters": missing, "bodyCount": None if bodies is None else len(bodies),
               "solidBodyCount": None if bodies is None else sum(b["solid"] is True for b in bodies),
               "timeline": {"marker": marker, "count": count, "healthCounts": health,
                            "findings": findings}}
    return summary, _digest(detail), issues


def _param_value(parameters, key):
    return (parameters or {}).get(key, {}).get("value")


def _cam(cam):
    if cam is None:
        return {"available": False}, None, []
    snapshot = inspect_cam(cam)
    validation = validate_snapshot(snapshot)
    summaries = []
    for setup in snapshot["setups"]:
        operations = setup.get("operations")
        summaries.append({"id": setup.get("id"), "name": setup.get("name"),
                          "supported": setup.get("supported"), "suppressed": setup.get("suppressed"),
                          "stockMode": setup.get("stockMode"),
                          "stockEnvelopeMm": setup.get("stockWorldEnvelopeMm"),
                          "fixedStockMm": [_param_value(setup.get("setupParameters"), "job_stockFixed" + a)
                                           for a in "XYZ"],
                          "wcs": setup.get("wcs"),
                          "wcsOffset": _param_value(setup.get("setupParameters"), "job_wcsOffset"),
                          "operations": None if operations is None else [
                              {"id": op["id"], "name": op["name"], "strategy": op["strategy"],
                               "suppressed": op["suppressed"], "optional": op["optional"],
                               "generating": op["generating"], "hasToolpath": op["hasToolpath"],
                               "valid": op["isToolpathValid"], "checked": op["checkToolpath"],
                               "toolNumber": _param_value((op.get("tool") or {}).get("parameters"), "tool_number")}
                              for op in operations]})
    # Full selected CAM inspection state (including operation order, diagnostics,
    # setup geometry and cutting parameters), without returning large tool reports.
    return {"available": True, "setups": summaries, "preflight": validation}, _digest(snapshot), (
        ["CAM_PREFLIGHT_REVIEW_REQUIRED"] if validation["status"] != "preflight_passed" else [])


def _validate_inputs(selected, handoff, expected):
    if selected is None:
        selected = []
    if (not isinstance(selected, list) or len(selected) > MAX_SELECTED_PARAMETERS
            or any(not isinstance(x, str) or not x or len(x) > 256 for x in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("parameter_names must contain at most 32 unique nonempty strings")
    if handoff is None:
        handoff = {}
    if not isinstance(handoff, dict) or set(handoff) - set(HANDOFF_FIELDS):
        raise ValueError("handoff must use only documented fields")
    for key, value in handoff.items():
        if not isinstance(value, list) or len(value) > 8 or any(
                not isinstance(x, str) or len(x) > 512 for x in value):
            raise ValueError("handoff fields must be lists of at most 8 short strings")
    if len(json.dumps(handoff, ensure_ascii=False).encode("utf-8")) > 8192:
        raise ValueError("handoff exceeds 8192 UTF-8 bytes")
    if expected is not None:
        if (not isinstance(expected, dict)
                or set(expected) != {"schemaVersion", "documentId", "version", "fingerprints", "portable"}
                or type(expected["schemaVersion"]) is not int
                or expected["schemaVersion"] != SCHEMA_VERSION
                or not isinstance(expected["documentId"], (str, type(None)))
                or type(expected["version"]) not in (int, type(None))
                or not isinstance(expected["portable"], bool)
                or not isinstance(expected["fingerprints"], dict)
                or set(expected["fingerprints"]) != {"document", "references", "design", "cam"}
                or any(v is not None and (not isinstance(v, str) or len(v) != 64
                                         or any(c not in "0123456789abcdef" for c in v))
                       for v in expected["fingerprints"].values())):
            raise ValueError("expected must be an unchanged resumeKey from schema version 1")
    return selected, handoff


def capture_checkpoint(doc, design=None, cam=None, parameter_names=None, handoff=None, expected=None):
    """Build a compact checkpoint and optionally compare an older resumeKey."""
    selected, handoff = _validate_inputs(parameter_names, handoff, expected)
    identity = _identity(doc)
    # Do not inspect the contents of a different saved document by mistake.
    if expected is not None and expected["documentId"] != identity["file"]["id"]:
        return {"schemaVersion": SCHEMA_VERSION,
                "capturedAtUtc": datetime.now(timezone.utc).isoformat(),
                "document": identity, "references": None, "design": None, "cam": None,
                "reviewItems": ["DOCUMENT_IDENTITY_MISMATCH"], "resumeKey": None,
                "comparison": {"status": "observations_changed",
                               "changedSections": ["identity"], "requiresReview": True},
                "callerReportedHandoff": handoff, "limitations": LIMITATIONS,
                "machineReady": False}
    refs = _references(doc, design)
    design_summary, design_hash, design_issues = _design(design, selected)
    cam_summary, cam_hash, cam_issues = _cam(cam)
    if _identity(doc) != identity:
        raise RuntimeError("Document version or modification state changed during capture; retry")
    issues = []
    if identity["saved"] is not True or identity["modified"] is not False:
        issues.append("UNSAVED_OR_MODIFIED_DOCUMENT")
    file = identity["file"]
    if (not file["id"] or type(file["version"]) is not int
            or file["complete"] is not True or file["version"] != file["latestVersion"]):
        issues.append("DOCUMENT_VERSION_NOT_CURRENT_OR_UNKNOWN")
    if (identity["upToDate"] is not True or refs["items"] is None
            or any(_reference_incomplete(r) for r in refs["items"] or [])
            or refs["deriveCoverage"] == "unknown"
            or any(_reference_incomplete(r["reference"]) for r in refs["deriveItems"])):
        issues.append("REFERENCES_OUTDATED_OR_UNKNOWN")
    issues.extend(design_issues)
    issues.extend(cam_issues)
    if design is None and cam is None:
        issues.append("NO_SUPPORTED_PRODUCT")
    # Even a clean document may have unverified CNC or geometry conditions.
    # Portable means saved/current and inspectable, not accepted for machining.
    nonportable = {"UNSAVED_OR_MODIFIED_DOCUMENT", "DOCUMENT_VERSION_NOT_CURRENT_OR_UNKNOWN",
                   "REFERENCES_OUTDATED_OR_UNKNOWN", "USER_PARAMETERS_INCOMPLETE",
                   "BODY_METADATA_INCOMPLETE", "TIMELINE_UNAVAILABLE",
                   "TIMELINE_NOT_AT_END_OR_UNKNOWN", "NO_SUPPORTED_PRODUCT"}
    key = {"schemaVersion": SCHEMA_VERSION, "documentId": file["id"], "version": file["version"],
           "fingerprints": {"document": _digest(identity), "references": _digest(refs),
                            "design": design_hash, "cam": cam_hash},
           "portable": not bool(nonportable.intersection(issues))}
    comparison = None
    if expected is not None:
        changed = [name for name, value in key["fingerprints"].items()
                   if expected["fingerprints"][name] != value]
        if expected["documentId"] != key["documentId"] or expected["version"] != key["version"]:
            changed = ["identity"] + changed
        status = ("observations_changed" if changed else
                  "review_required" if not expected["portable"] or not key["portable"] or issues else
                  "observations_match")
        comparison = {"status": status, "changedSections": changed,
                      "requiresReview": status != "observations_match"}
    return {"schemaVersion": SCHEMA_VERSION,
            "capturedAtUtc": datetime.now(timezone.utc).isoformat(),
            "document": identity, "references": refs, "design": design_summary,
            "cam": cam_summary, "reviewItems": issues,
            "resumeKey": key, "comparison": comparison,
            "callerReportedHandoff": handoff, "limitations": LIMITATIONS,
            "machineReady": False}
