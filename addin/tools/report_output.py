"""Optional compact presentation of already-computed inspection results.

No Fusion calls, no filesystem access, no changes to validation semantics.
A bounded process-local cache retains full snapshots for explicit diffs.
"""
from collections import OrderedDict
import json
from uuid import uuid4

MODES = {"summary", "diff", "full"}
_MODE_SCHEMA = {"type": "string", "enum": ["summary", "diff", "full"],
                "description": "summary: current status and all findings; diff: summary plus changes against baseline_id; full: detailed report. Omit for legacy full output."}
_BASELINE_SCHEMA = {"type": "string",
                    "description": "Snapshot ID returned by a previous explicit mode call on the same document, session, tool and options. Required for diff."}


def add_output_options(tool):
    return (tool.add_input_property("mode", dict(_MODE_SCHEMA))
                .add_input_property("baseline_id", dict(_BASELINE_SCHEMA)))


def design_summary(result):
    """Keep every diagnostic; omit only routine successful contact details."""
    c = result["connectivity"]
    compact = {"passed": result["passed"],
               "connectivity": {k: c[k] for k in
                                ("connected", "clusterCount", "structuralBodyCount", "weakConnections")},
               "interference": result["interference"],
               "featureImpact": result["featureImpact"]}
    compact["connectivity"]["connectionCount"] = len(c["connections"])
    if not c["connected"]:
        compact["connectivity"]["clusters"] = c["clusters"]
    # Dependency output is intentionally retained verbatim: it can contain
    # advisory notes or skipped checks even when the overall gate passes.
    for key in ("deps", "replication", "detail_replication"):
        if key in result:
            compact[key] = result[key]
    return compact


def cam_summary(snapshot, validation):
    """All findings remain current, even if unchanged from a diff baseline."""
    setups = []
    for s in snapshot["setups"]:
        ops = s.get("operations")
        entry = {"id": s["id"], "name": s["name"], "supported": s["supported"],
                 "suppressed": s["suppressed"], "operationCount": len(ops) if ops is not None else None}
        if s.get("estimate") is not None:
            entry["estimate"] = s["estimate"]
        setups.append(entry)
    return {**validation, "document": snapshot["document"],
            "selectedSetup": snapshot["selectedSetup"],
            "estimationAssumptions": snapshot["estimationAssumptions"],
            "setups": setups}


def _keyed(items):
    if not isinstance(items, list) or not all(isinstance(x, dict) and
            isinstance(x.get("id"), (str, int)) and not isinstance(x.get("id"), bool)
            for x in items):
        return None
    result = {x["id"]: x for x in items}
    return result if len(result) == len(items) else None


def changes_between(before, after):
    """Diff fields, using unique CAM entity IDs rather than array positions.

    Other lists are compared as whole values. Path components with {"id": ...}
    identify keyed rows; {"order": true} records reordering independently.
    Missing versus null is expressed by add/remove/replace, not a null sentinel.
    """
    changes = []
    def note(path, kind, old=None, new=None):
        change = {"path": path, "kind": kind}
        if kind != "added":
            change["before"] = old
        if kind != "removed":
            change["after"] = new
        changes.append(change)

    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(a.keys() | b.keys()):
                p = path + [k]
                if k not in a:
                    note(p, "added", new=b[k])
                elif k not in b:
                    note(p, "removed", old=a[k])
                else:
                    walk(a[k], b[k], p)
            return
        ka, kb = _keyed(a), _keyed(b)
        if ka is not None and kb is not None:
            order_a, order_b = list(ka), list(kb)
            if order_a != order_b:
                note(path + [{"order": True}], "replaced", order_a, order_b)
            for i in order_a:
                p = path + [{"id": i}]
                if i in kb:
                    walk(ka[i], kb[i], p)
                else:
                    note(p, "removed", old=ka[i])
            for i in order_b:
                if i not in ka:
                    note(path + [{"id": i}], "added", new=kb[i])
            return
        # JSON distinguishes booleans from numbers (Python bool is an int).
        # A primitive or unkeyed list comparison must preserve that distinction.
        if json.dumps(a, sort_keys=True, separators=(",", ":")) != json.dumps(b, sort_keys=True, separators=(",", ":")):
            note(path, "replaced", a, b)
    walk(before, after, [])
    return changes


class SnapshotCache:
    """Bounded in-memory LRU; never accept a path or expose another document.

    Keep the native document reference, not a name/cloud version (unsaved
    documents may share names; saving another version must not break a diff).
    The server serializes these handlers on the Fusion main thread.
    """
    def __init__(self, max_entries=12, max_bytes=8 * 1024 * 1024):
        self._entries = OrderedDict()
        self._bytes = 0
        self.max_entries = max_entries
        self.max_bytes = max_bytes

    def save(self, document, session, scope, report):
        data = json.dumps(report, separators=(",", ":"), ensure_ascii=False)
        size = len(data.encode("utf-8"))
        if size > self.max_bytes or self.max_entries < 1:
            return None
        while self._entries and (len(self._entries) >= self.max_entries
                                 or self._bytes + size > self.max_bytes):
            _, (_, _, _, _, n) = self._entries.popitem(last=False)
            self._bytes -= n
        snapshot_id = uuid4().hex
        self._entries[snapshot_id] = (document, session, scope, data, size)
        self._bytes += size
        return snapshot_id

    def load(self, snapshot_id, document, session, scope):
        entry = self._entries.get(snapshot_id)
        if entry is not None:
            doc, owner, options, data, _ = entry
            try:
                same = doc.isValid and document.isValid and doc == document
            except (AttributeError, RuntimeError, TypeError):
                same = False
            if same and owner == session and options == scope:
                self._entries.move_to_end(snapshot_id)
                return json.loads(data)
        raise ValueError("Baseline unavailable or belongs to a different document, session or tool options. Capture a new summary.")

    def format(self, report, summary, *, mode, baseline_id=None, document=None,
               session=None, scope=None):
        if mode is None and baseline_id is None:
            return report  # preserve legacy wire format exactly
        if mode not in MODES:
            raise ValueError("mode must be summary, diff or full")
        if mode == "diff":
            if not isinstance(baseline_id, str) or not baseline_id:
                raise ValueError("diff requires baseline_id from a previous explicit mode call")
            old = self.load(baseline_id, document, session, scope)
            changes = changes_between(old, report)
            result = {"outputMode": "diff", "baselineId": baseline_id,
                      "changeCount": len(changes), "current": summary, "changes": changes}
        else:
            if baseline_id is not None:
                raise ValueError("baseline_id is only used with diff")
            result = {"outputMode": mode, **(report if mode == "full" else summary)}
        result["snapshotId"] = self.save(document, session, scope, report)
        if result["snapshotId"] is None:
            result["snapshotNote"] = "Report exceeds the bounded snapshot cache; no diff baseline was retained."
        return result


_CACHE = SnapshotCache()


def format_report(report, summary, *, mode, baseline_id, document, scope):
    """Bridge to the existing session identity without creating document tags."""
    if mode is None and baseline_id is None:
        return report
    from server.session_manager import SessionManager
    session = SessionManager.instance().current_session_id
    return _CACHE.format(report, summary, mode=mode, baseline_id=baseline_id,
                         document=document, session=session, scope=scope)
