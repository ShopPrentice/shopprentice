"""MCP entry point for portable Fusion project checkpoints."""
import json

import adsk.core
import adsk.fusion
import adsk.cam

from primitives.tool import Tool
from primitives.item import Item
from primitives.registry import register
from .project_checkpoint import capture_checkpoint, find_products, HANDOFF_FIELDS, SCHEMA_VERSION


def handler(parameter_names=None, handoff=None, expected=None):
    try:
        app = adsk.core.Application.get()
        doc = app.activeDocument
        if doc is None:
            raise RuntimeError("No active document")
        products = find_products(doc)
        design_product = products.get("DesignProductType")
        cam_product = products.get("CAMProductType")
        design = adsk.fusion.Design.cast(design_product) if design_product is not None else None
        cam = adsk.cam.CAM.cast(cam_product) if cam_product is not None else None
        if (design_product is not None and design is None) or (cam_product is not None and cam is None):
            raise RuntimeError("An existing product could not be cast")
        result = capture_checkpoint(doc, design, cam, parameter_names, handoff, expected)
        if app.activeDocument != doc:
            raise RuntimeError("Active document changed during inspection; capture again")
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False,
                                                               separators=(",", ":"))}],
                "isError": False, "message": "Project checkpoint (read-only observations)"}
    except Exception as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True,
                "message": "Project checkpoint unavailable"}


tool = Tool.create_simple(
    name="capture_project_checkpoint",
    description="Capture compact read-only metadata from the active Fusion document for a "
                "cross-session handoff: saved document/version, linked references, user parameter "
                "fingerprint and selected values, body/timeline observations, CAM operation order "
                "and preflight. Return JSON for the client to save. Optionally compare the saved "
                "resumeKey against current observations. No save, activation, recompute, timeline "
                "change, simulation, post-processing, or geometry/production certification."
).add_input_property("parameter_names", {
    "type": "array", "maxItems": 32, "uniqueItems": True,
    "items": {"type": "string", "minLength": 1, "maxLength": 256},
    "description": "Exact user parameter names whose expressions/values should be displayed; "
                   "all available user parameters contribute to the fingerprint."
}).add_input_property("handoff", {
    "type": "object", "additionalProperties": False,
    "properties": {key: {"type": "array", "maxItems": 8,
                         "items": {"type": "string", "maxLength": 512}}
                   for key in HANDOFF_FIELDS},
    "description": "Optional short, caller-reported goal, decisions, evidence, remaining checks and "
                   "next steps. Not verified by this tool; total maximum 8192 UTF-8 bytes."
}).add_input_property("expected", {
    "type": "object", "additionalProperties": False,
    "properties": {
        "schemaVersion": {"type": "integer", "enum": [SCHEMA_VERSION]},
        "documentId": {"type": ["string", "null"]},
        "version": {"type": ["integer", "null"]},
        "portable": {"type": "boolean"},
        "fingerprints": {"type": "object", "additionalProperties": False,
                         "properties": {key: {"type": ["string", "null"]}
                                        for key in ("document", "references", "design", "cam")},
                         "required": ["document", "references", "design", "cam"]},
    },
    "required": ["schemaVersion", "documentId", "version", "portable", "fingerprints"],
    "description": "Unchanged resumeKey returned by an earlier checkpoint; compare observed metadata, "
                   "not a proof of full geometric equivalence or machine readiness."
}).strict_schema()

register(Item.create_tool_item(tool=tool, handler=handler))
