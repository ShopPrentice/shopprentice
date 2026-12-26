"""Read-only inspection of existing Fusion milling setups.

Keep collection/assessment independent of the MCP wrapper so it can be
tested without Fusion. No generation, post-processing, or document edits.
"""

import json
import math


# Internal Fusion names, not localized UI titles. Float parameter lengths
# are cm; linear velocities are mm/min; spindle speeds are rpm.
CUTTING_PARAMETERS = {
    "tool_feedCutting": ("mm/min", 1),
    "tool_feedEntry": ("mm/min", 1),
    "tool_feedExit": ("mm/min", 1),
    "tool_feedRamp": ("mm/min", 1),
    "tool_feedPlunge": ("mm/min", 1),
    "tool_spindleSpeed": ("rpm", 1),
    "maximumStepdown": ("mm", 10),
    "maximumStepover": ("mm", 10),
    "stepover": ("mm", 10),
    "tolerance": ("mm", 10),
    "useStockToLeave": (None, 1),
    "stockToLeave": ("mm", 10),
    "verticalStockToLeave": ("mm", 10),
    "rampType": (None, 1),
    "group_tabs": (None, 1),
    "tabWidth": ("mm", 10),
    "tabHeight": ("mm", 10),
}
TOOL_PARAMETERS = {
    "tool_number": (None, 1),
    "tool_type": (None, 1),
    "tool_diameter": ("mm", 10),
    "tool_fluteLength": ("mm", 10),
    "tool_bodyLength": ("mm", 10),
    "tool_shaftDiameter": ("mm", 10),
    "tool_overallLength": ("mm", 10),
    "tool_cornerRadius": ("mm", 10),
}
SETUP_PARAMETERS = {
    "job_stockFixedX": ("mm", 10),
    "job_stockFixedY": ("mm", 10),
    "job_stockFixedZ": ("mm", 10),
    "job_stockFixedXOffset": ("mm", 10),
    "job_stockFixedYOffset": ("mm", 10),
    "job_stockFixedZOffset": ("mm", 10),
    "job_stockOffsetSides": ("mm", 10),
    "job_stockOffsetTop": ("mm", 10),
    "job_stockOffsetBottom": ("mm", 10),
    "wcs_origin_mode": (None, 1),
    "wcs_origin_boxPoint": (None, 1),
    "wcs_orientation_mode": (None, 1),
    "job_wcsOffset": (None, 1),
}
STOCK_MODES = {
    0: "fixed_box", 1: "relative_box", 2: "fixed_cylinder",
    3: "relative_cylinder", 4: "fixed_tube", 5: "relative_tube",
    6: "solid", 7: "previous_setup",
}
# These cannot be established merely from a generated toolpath.
UNVERIFIED = [
    "material_removal_and_remaining_stock",
    "gouges_and_overcuts",
    "rapid_cutter_shank_holder_fixture_and_machine_collisions",
    "machine_travel_and_real_workholding",
    "tab_connectivity_and_flip_registration",
    "physical_tool_and_stock_dimensions",
]


def _get(obj, name):
    """A missing/throwing optional API field is unknown, not False."""
    try:
        return getattr(obj, name)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None


def _collection(obj):
    if obj is None:
        return None
    try:
        return list(obj)
    except (TypeError, RuntimeError, AttributeError):
        try:
            return [obj.item(i) for i in range(obj.count)]
        except (TypeError, RuntimeError, AttributeError):
            return None


def _finite(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _parameters(parameters, specs):
    result = {}
    if parameters is None:
        return result
    for name, (unit, scale) in specs.items():
        try:
            p = parameters.itemByName(name)
        except (AttributeError, RuntimeError, TypeError):
            continue
        if p is None:
            continue
        val = _get(_get(p, "value"), "value")
        entry = {"expression": _get(p, "expression"),
                 "enabled": _get(p, "isEnabled")}
        if _finite(val):
            entry["value"] = round(val * scale, 6)
            if unit:
                entry["unit"] = unit
        elif isinstance(val, (str, bool)):
            entry["value"] = val
        else:
            entry["value"] = None
        for field in ("warning", "error"):
            message = _get(p, field)
            if isinstance(message, str) and message:
                entry[field] = message
        result[name] = entry
    return result


def _point_mm(point):
    if point is None:
        return None
    vals = [_get(point, axis) for axis in ("x", "y", "z")]
    return [round(v * 10, 6) for v in vals] if all(map(_finite, vals)) else None


def _entities(collection):
    items = _collection(collection)
    if items is None:
        return None
    out = []
    for obj in items:
        box = _get(obj, "boundingBox")
        low, high = _point_mm(_get(box, "minPoint")), _point_mm(_get(box, "maxPoint"))
        out.append({"name": _get(obj, "name"),
                    "type": _get(obj, "objectType"),
                    "boundingBoxMm": {"min": low, "max": high} if low is not None and high is not None else None})
    return out


def _envelope(entities):
    """Union of world-axis-aligned BRep bounds; not a stock simulation."""
    if not entities or any(x["boundingBoxMm"] is None for x in entities):
        return None
    boxes = [x["boundingBoxMm"] for x in entities]
    low = [min(b["min"][i] for b in boxes) for i in range(3)]
    high = [max(b["max"][i] for b in boxes) for i in range(3)]
    return {"min": low, "max": high, "size": [round(b-a, 6) for a, b in zip(low, high)]}


def _outside_envelope(model_bounds, stock_bounds, tolerance=0.05):
    if model_bounds is None or stock_bounds is None:
        return None
    return any(a < b - tolerance or c > d + tolerance for a, b, c, d in zip(
        model_bounds["min"], stock_bounds["min"], model_bounds["max"], stock_bounds["max"]))


def _wcs(setup):
    matrix = _get(setup, "workCoordinateSystem")
    if matrix is None:
        return None
    try:
        a = list(matrix.asArray())
    except (AttributeError, RuntimeError, TypeError):
        return None
    if len(a) != 16 or not all(map(_finite, a)):
        return None
    # CAM Setup.workCoordinateSystem is row-major with translations in mm
    # (unlike Design BRep bounding boxes, whose coordinates are cm).
    return {"matrixRowMajor": [round(v, 8) for v in a],
            "originMm": [round(a[i], 6) for i in (3, 7, 11)],
            "translationUnit": "mm"}


def _ancestor_flags(op, setup):
    """Folder/pattern suppression and optional state may be inherited."""
    suppressed = _get(op, "isSuppressed")
    optional = _get(op, "isOptional")
    complete = isinstance(suppressed, bool) and isinstance(optional, bool)
    parent = _get(op, "parent")
    visited = set()
    setup_id = _get(setup, "operationId")
    while parent is not None:
        parent_id = _get(parent, "operationId")
        if parent_id in visited or parent_id is None:
            complete = False
            break
        visited.add(parent_id)
        s, o = _get(parent, "isSuppressed"), _get(parent, "isOptional")
        if not isinstance(s, bool) or not isinstance(o, bool):
            complete = False
        suppressed = True if s is True else suppressed
        optional = True if o is True else optional
        if parent_id == setup_id:
            return (suppressed if suppressed is True or complete else None,
                    optional if optional is True or complete else None)
        parent = _get(parent, "parent")
    return (True if suppressed is True else None, True if optional is True else None)


def _tool(op):
    tool = _get(op, "tool")
    if tool is None:
        return None
    params = _parameters(_get(tool, "parameters"), TOOL_PARAMETERS)
    # The operation's tool parameter values are also used by Fusion's own
    # parameter expressions. Prefer them when present.
    overrides = _parameters(_get(op, "parameters"), TOOL_PARAMETERS)
    # Prefer the operation value without losing diagnostics on the tool itself.
    shadowed = {k: params[k] for k in overrides if k in params
                and (params[k].get("error") or params[k].get("warning"))
                and params[k] != overrides[k]}
    params.update(overrides)
    holder = None
    try:
        data = json.loads(tool.toJson())
        if not isinstance(data, dict):
            raise ValueError("Expected tool JSON object")
        h = data.get("holder")
        if isinstance(data, dict) and h is None:
            holder = False
        elif isinstance(h, dict):
            segments = h.get("segments")
            if isinstance(segments, list):
                holder = bool(segments)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass
    return {"description": _get(tool, "description"),
            "parameters": params, "holderSegmentsPresent": holder,
            "overriddenParameterDiagnostics": shadowed}


def _time(cam, target, rapid_feed_mm_min):
    if rapid_feed_mm_min is None:
        return None
    try:
        # Fusion getMachiningTime rapidFeed is cm/s, not mm/min.
        result = cam.getMachiningTime(target, 100.0, rapid_feed_mm_min / 600.0, 0.0)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None
    values = {k: _get(result, k) for k in (
        "machiningTime", "totalFeedTime", "totalRapidTime",
        "feedDistance", "rapidDistance")}
    if not all(_finite(v) and v >= 0 for v in values.values()):
        return None
    # Some Fusion builds use native machine settings instead of the
    # supplied override. Keep the returned times and disclose the
    # effective rapid speed inferred from them, not an assumed speed.
    rapid_secs = values["totalRapidTime"]
    effective = (values["rapidDistance"] * 600 / rapid_secs if rapid_secs > 0 else None)
    return {"seconds": round(values["machiningTime"], 3),
            "effectiveRapidMmMin": round(effective, 3) if effective is not None else None,
            "otherSeconds": round(values["machiningTime"] - values["totalFeedTime"] - rapid_secs, 3),
            "feedSeconds": round(values["totalFeedTime"], 3),
            "rapidSeconds": round(values["totalRapidTime"], 3),
            "feedDistanceMm": round(values["feedDistance"] * 10, 3),
            "rapidDistanceMm": round(values["rapidDistance"] * 10, 3)}


def _operation(cam, setup, op, rapid_feed_mm_min):
    suppressed, optional = _ancestor_flags(op, setup)
    data = {"name": _get(op, "name"), "id": _get(op, "operationId"),
            "strategy": _get(op, "strategy"), "suppressed": suppressed,
            "optional": optional, "generating": _get(op, "isGenerating"),
            "hasToolpath": _get(op, "hasToolpath"),
            "isToolpathValid": _get(op, "isToolpathValid"),
            "hasWarning": _get(op, "hasWarning"), "warning": _get(op, "warning"),
            "hasError": _get(op, "hasError"), "error": _get(op, "error")}
    verified = None
    if (suppressed is False and data["generating"] is False
            and data["hasToolpath"] is True):
        try:
            verified = cam.checkToolpath(op)
        except (AttributeError, RuntimeError, TypeError):
            pass
    data["checkToolpath"] = verified
    data["tool"] = _tool(op)
    data["cuttingParameters"] = _parameters(_get(op, "parameters"), CUTTING_PARAMETERS)
    data["estimate"] = (_time(cam, op, rapid_feed_mm_min)
                        if verified is True and data["hasError"] is False
                        and data["isToolpathValid"] is True else None)
    return data


def inspect_cam(cam, setup_name=None, rapid_feed_mm_min=None):
    """Return a serializable snapshot of current, existing milling data.

    Unsupported setups are reported but not subjected to milling checks.
    """
    if rapid_feed_mm_min is not None and (not _finite(rapid_feed_mm_min)
                                         or rapid_feed_mm_min <= 0):
        raise ValueError("rapid_feed_mm_min must be positive and finite")
    setups = _collection(_get(cam, "setups"))
    if setups is None:
        raise RuntimeError("CAM setup collection is unavailable")
    if setup_name is not None:
        setups = [s for s in setups if _get(s, "name") == setup_name]
        if len(setups) != 1:
            raise ValueError("setup_name must identify exactly one setup")
    report = {"scope": "milling", "selectedSetup": setup_name,
              "simulationPerformed": False, "unverified": list(UNVERIFIED),
              "estimationAssumptions": ({"feedScalePercent": 100,
                "requestedRapidFeedMmMin": rapid_feed_mm_min, "requestedToolChangeSeconds": 0,
                "nativeOverridesMayBeIgnored": True,
                "includesManualSetupTime": False} if rapid_feed_mm_min is not None else None),
              "setups": []}
    for setup in setups:
        setup_data = {"name": _get(setup, "name"), "id": _get(setup, "operationId"),
                      "suppressed": _get(setup, "isSuppressed"),
                      "operationType": _get(setup, "operationType"),
                      "hasWarning": _get(setup, "hasWarning"),
                      "warning": _get(setup, "warning"),
                      "hasError": _get(setup, "hasError"),
                      "error": _get(setup, "error")}
        report["setups"].append(setup_data)
        if setup_data["operationType"] != 0:  # MillingOperation
            setup_data["supported"] = False
            continue
        mode = _get(setup, "stockMode")
        machine = _get(setup, "machine")
        setup_data.update({
            "supported": True,
            "stockMode": STOCK_MODES.get(mode, "unknown"),
            "setupParameters": _parameters(_get(setup, "parameters"), SETUP_PARAMETERS),
            "stockSolids": _entities(_get(setup, "stockSolids")) if mode == 6 else None,
            "models": _entities(_get(setup, "models")),
            "fixturesEnabled": _get(setup, "fixtureEnabled"),
            "fixtures": _entities(_get(setup, "fixtures")),
            "machine": ({"vendor": _get(machine, "vendor"),
                         "model": _get(machine, "model"),
                         "simulationModelPresent": _get(machine, "hasSimulationModel")}
                        if machine is not None else None),
            "wcs": _wcs(setup),
            "operations": None,
        })
        setup_data["modelWorldEnvelopeMm"] = _envelope(setup_data["models"])
        setup_data["stockWorldEnvelopeMm"] = _envelope(setup_data["stockSolids"])
        setup_data["modelOutsideSolidStockEnvelope"] = _outside_envelope(
            setup_data["modelWorldEnvelopeMm"], setup_data["stockWorldEnvelopeMm"])
        ops = _collection(_get(setup, "allOperations"))
        if ops is not None:
            setup_data["operations"] = [_operation(cam, setup, op, rapid_feed_mm_min) for op in ops]
        # Native aggregate handles patterns rather than summing individual
        # estimates. Omit if any non-suppressed path is not valid.
        active = [op for op in (setup_data["operations"] or []) if op["suppressed"] is not True]
        ready = (active and all(op["suppressed"] is False and
                 op["optional"] is False and op["isToolpathValid"] is True and
                 op["checkToolpath"] is True and op["hasError"] is False for op in active))
        setup_data["estimate"] = _time(cam, setup, rapid_feed_mm_min) if ready else None
    return report


def validate_snapshot(report):
    """Assess observable preflight conditions; never authorize machining."""
    findings = []
    counts = {"active": 0, "suppressed": 0, "unknownSuppression": 0}

    def add(level, code, setup=None, operation=None, detail=None):
        findings.append({"severity": level, "code": code,
                         "setup": setup, "operation": operation, "detail": detail})

    def check_parameters(parameters, setup, operation=None):
        for param, info in parameters.items():
            if info["enabled"] is False:
                continue
            for field in ("error", "warning"):
                if not info.get(field):
                    continue
                detail = {"parameter": param, "message": info[field]}
                if info["enabled"] is True:
                    add(field, "PARAMETER_" + field.upper(), setup, operation, detail)
                else:
                    detail["diagnostic"] = field
                    add("review", "PARAMETER_ENABLEMENT_UNKNOWN", setup, operation, detail)

    if not report["setups"]:
        add("error", "NO_SETUPS")
    for setup in report["setups"]:
        name = setup["name"]
        if setup["suppressed"] is True:
            counts["suppressed"] += len(setup.get("operations") or [])
            continue
        if setup["suppressed"] is None:
            add("review", "SETUP_SUPPRESSION_UNKNOWN", name)
        if not setup["supported"]:
            add("review", "UNSUPPORTED_SETUP_TYPE", name)
            continue
        if setup["hasError"] is True or setup["error"]:
            add("error", "SETUP_ERROR", name, detail=setup["error"])
        if setup["hasWarning"] is True or setup["warning"]:
            add("warning", "SETUP_WARNING", name, detail=setup["warning"])
        if not all(isinstance(setup[k], bool) for k in ("hasError", "hasWarning")):
            add("review", "SETUP_STATE_UNVERIFIED", name)
        check_parameters(setup["setupParameters"], name)
        if not setup["models"]:
            add("error" if setup["models"] == [] else "review", "MODELS_MISSING_OR_UNKNOWN", name)
        if setup["models"] and any(x["boundingBoxMm"] is None for x in setup["models"]):
            add("review", "MODEL_BOUNDS_UNAVAILABLE", name)
        if not setup["wcs"]:
            add("review", "WCS_UNAVAILABLE", name)
        if setup["stockMode"] == "unknown":
            add("review", "STOCK_MODE_UNKNOWN", name)
        elif setup["stockMode"] == "solid":
            if not setup["stockSolids"]:
                add("error" if setup["stockSolids"] == [] else "review", "SOLID_STOCK_MISSING_OR_UNKNOWN", name)
            elif any(x["boundingBoxMm"] is None for x in setup["stockSolids"]):
                add("review", "SOLID_STOCK_BOUNDS_UNAVAILABLE", name)
            elif setup["modelOutsideSolidStockEnvelope"] is True:
                # Precut or partially machined stock may intentionally not
                # enclose the entire design. Flag, not a collision claim.
                add("review", "MODEL_OUTSIDE_SOLID_STOCK_ENVELOPE", name)
        elif setup["stockMode"] == "fixed_box":
            dims = [setup["setupParameters"].get("job_stockFixed" + a, {}).get("value") for a in "XYZ"]
            if not all(_finite(v) and v > 0 for v in dims):
                add("review", "FIXED_STOCK_DIMENSIONS_UNAVAILABLE_OR_INVALID", name)
        else:
            # No calculated stock envelope is available for these modes.
            add("review", "CALCULATED_STOCK_ENVELOPE_UNVERIFIED", name)
        if setup["fixturesEnabled"] is not True or not setup["fixtures"]:
            add("review", "FIXTURE_GEOMETRY_UNVERIFIED", name)
        elif any(f["boundingBoxMm"] is None for f in setup["fixtures"]):
            add("review", "FIXTURE_BOUNDS_UNAVAILABLE", name)
        if not setup["machine"] or setup["machine"]["simulationModelPresent"] is not True:
            add("review", "MACHINE_SIMULATION_MODEL_UNVERIFIED", name)
        if setup["operations"] is None:
            add("review", "OPERATIONS_UNAVAILABLE", name)
            continue
        for op in setup["operations"]:
            label = {"id": op["id"], "name": op["name"]}
            if op["suppressed"] is True:
                counts["suppressed"] += 1
                continue
            if op["suppressed"] is None:
                counts["unknownSuppression"] += 1
                add("review", "OPERATION_SUPPRESSION_UNKNOWN", name, label)
            else:
                counts["active"] += 1
            if op["optional"] is not False:
                add("review", "OPTIONAL_STATE_REQUIRES_REVIEW", name, label)
            if op["hasError"] is True or op["error"]:
                add("error", "OPERATION_ERROR", name, label, op["error"])
            if op["hasWarning"] is True or op["warning"]:
                add("warning", "OPERATION_WARNING", name, label, op["warning"])
            if op["generating"] is True:
                add("review", "GENERATION_IN_PROGRESS", name, label)
            elif op["hasToolpath"] is False:
                add("error", "MISSING_TOOLPATH", name, label)
            elif op["isToolpathValid"] is False or op["checkToolpath"] is False:
                add("error", "STALE_OR_INVALID_TOOLPATH", name, label)
            elif (op["hasToolpath"] is not True or op["isToolpathValid"] is not True
                  or op["checkToolpath"] is not True or op["generating"] is not False
                  or not isinstance(op["hasError"], bool) or not isinstance(op["hasWarning"], bool)):
                add("review", "TOOLPATH_STATE_UNVERIFIED", name, label)
            check_parameters(op["cuttingParameters"], name, label)
            tool = op["tool"]
            if tool is not None:
                check_parameters(tool["parameters"], name, label)
                check_parameters(tool.get("overriddenParameterDiagnostics", {}), name, label)
            diameter = (tool or {}).get("parameters", {}).get("tool_diameter", {}).get("value")
            if tool is None:
                add("error", "TOOL_MISSING_OR_UNAVAILABLE", name, label)
            elif not _finite(diameter) or diameter <= 0:
                add("review", "TOOL_DIAMETER_UNVERIFIED", name, label)
            if tool is None or tool["holderSegmentsPresent"] is not True:
                add("review", "HOLDER_GEOMETRY_UNVERIFIED", name, label)
    if not counts["active"]:
        add("review", "NO_CONFIRMED_ACTIVE_MILLING_OPERATIONS")
    return {"status": ("failed" if any(f["severity"] == "error" for f in findings)
                       else "needs_review" if findings else "preflight_passed"),
            "operationCounts": counts, "findings": findings,
            "simulationPerformed": False,
            "machineReady": False,
            "unverified": report["unverified"]}
