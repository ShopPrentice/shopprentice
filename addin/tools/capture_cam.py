"""Read-only MCP tools for inspecting and preflighting Fusion CAM."""

import json

import adsk.core
import adsk.cam

from primitives.tool import Tool
from primitives.item import Item
from primitives.registry import register
from .cam_inspection import inspect_cam, validate_snapshot
from .report_output import add_output_options, cam_summary, format_report


def _snapshot(setup_name=None, rapid_feed_mm_min=None):
    app = adsk.core.Application.get()
    doc = app.activeDocument
    if doc is None:
        raise RuntimeError("No active document")
    # Works even when the Design workspace is active. Do not activate
    # Manufacture or create a CAM product in a design-only document.
    product = doc.products.itemByProductType("CAMProductType")
    cam = adsk.cam.CAM.cast(product) if product is not None else None
    if cam is None:
        raise RuntimeError("The active document has no existing CAM product")
    report = inspect_cam(cam, setup_name, rapid_feed_mm_min)
    report["document"] = {"name": doc.name, "modified": doc.isModified}
    try:
        if doc.dataFile is not None:
            report["document"].update({"id": doc.dataFile.id,
                                       "version": doc.dataFile.versionNumber})
    except (AttributeError, RuntimeError):
        pass  # Unsaved documents have no cloud data file.
    return report


def _response(action, setup_name=None, rapid_feed_mm_min=None, mode=None, baseline_id=None):
    try:
        snapshot = _snapshot(setup_name, rapid_feed_mm_min)
        report = snapshot if action == "capture" else validate_snapshot(snapshot)
        report["document"] = snapshot["document"]
        message = "CAM snapshot" if action == "capture" else report["status"]
        if mode is not None or baseline_id is not None:
            if action == "capture" and mode in ("summary", "diff"):
                summary = cam_summary(snapshot, validate_snapshot(snapshot))
            else:
                summary = report
            report = format_report(report, summary, mode=mode, baseline_id=baseline_id,
                                   document=adsk.core.Application.get().activeDocument,
                                   scope=("cam", action, setup_name, rapid_feed_mm_min))
        content = (json.dumps(report, separators=(",", ":"))
                   if mode in ("summary", "diff") else json.dumps(report, indent=2))
        return {"content": [{"type": "text", "text": content}],
                "isError": False,
                "message": message}
    except Exception as exc:
        return {"content": [{"type": "text", "text": str(exc)}],
                "isError": True, "message": "CAM inspection unavailable"}


def capture_handler(setup_name=None, rapid_feed_mm_min=None, mode=None, baseline_id=None):
    return _response("capture", setup_name, rapid_feed_mm_min, mode, baseline_id)


def validate_handler(setup_name=None, mode=None, baseline_id=None):
    return _response("validate", setup_name, mode=mode, baseline_id=baseline_id)


def _tool(name, description, include_estimate=False):
    tool = Tool.create_simple(name=name, description=description).add_input_property(
        "setup_name", {"type": "string", "description": "Exact setup name; omit for all setups."})
    if include_estimate:
        tool.add_input_property("rapid_feed_mm_min", {
            "type": "number", "exclusiveMinimum": 0,
            "description": "Optional explicit rapid feed in mm/min for native time estimates. "
                           "Omit to skip time estimation. Feed scale 100%, tool change time 0."})
    return add_output_options(tool).strict_schema()


register(Item.create_tool_item(
    tool=_tool("capture_cam",
        "Read existing Fusion milling setups, models, stock, WCS, fixtures, tools, "
        "operation states, warnings and selected cutting parameters. Optionally estimate "
        "machining times. No edits, generation, simulation, or post-processing.", True),
    handler=capture_handler))
register(Item.create_tool_item(
    tool=_tool("validate_cam",
        "Read-only milling preflight. Report missing/stale paths, warnings and unresolved "
        "stock, WCS, tool, holder, fixture and machine metadata. Never performs material "
        "removal or collision simulation and never declares a job machine-ready."),
    handler=validate_handler))
