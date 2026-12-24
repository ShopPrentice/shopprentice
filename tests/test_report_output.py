"""Offline mode, delta, cache isolation, and completeness checks."""
import copy
import importlib.util
import pathlib
import unittest
import json
from types import SimpleNamespace as NS

from tests.test_cam_inspection import FakeCAM, make_setup, make_operation, inspect_cam, validate

MODULE = pathlib.Path(__file__).resolve().parents[1] / "addin/tools/report_output.py"
spec = importlib.util.spec_from_file_location("report_output_for_test", MODULE)
output = importlib.util.module_from_spec(spec)
spec.loader.exec_module(output)


class Document:
    isValid = True


def cam_report(count=1, warning=False):
    s = make_setup()
    for i in range(count):
        make_operation(s, name=f"Operation {i+1}",
                       hasWarning=warning and i == 0,
                       warning="Small pocket skipped" if warning and i == 0 else "")
    snapshot = inspect_cam(FakeCAM([s]), rapid_feed_mm_min=3000)
    snapshot["document"] = {"name": "Example", "modified": False, "id": "example", "version": 1}
    return snapshot


def design_report(count=4, unhealthy=False, disconnected=False):
    connections = [{"bodyA": f"board-{i}", "bodyB": f"board-{i+1}", "contactArea": 12.4}
                   for i in range(count-1)]
    c = {"connected": not disconnected, "clusterCount": 2 if disconnected else 1,
         "structuralBodyCount": count, "connections": connections,
         "weakConnections": [],
         "clusters": [{"bodyCount": count, "bodies": [f"board-{i}" for i in range(count)]}]}
    return {"passed": not disconnected, "connectivity": c,
            "interference": {"interferenceCount": 0, "realCount": 0, "interferences": []},
            "featureImpact": {"passed": True, "zeroImpactFeatures": [],
                              "unhealthyFeatures": [{"feature": "Sketch 8", "state": "warning", "message": "Retain warning"}] if unhealthy else []},
            "deps": {"skipped": True, "note": "model.json missing"},
            "replication": {"advisory": True, "groups": [{"names": ["A", "B"], "suggest": "Mirror"}]}}


class Tests(unittest.TestCase):
    def setUp(self):
        self.cache = output.SnapshotCache()
        self.doc = Document()
        self.scope = ("cam", "capture", "A", 3000)

    def fmt(self, report, mode, baseline_id=None, **overrides):
        kwargs = dict(document=self.doc, session="session1", scope=self.scope)
        kwargs.update(overrides)
        return self.cache.format(report, output.cam_summary(report, validate(report)),
                                 mode=mode, baseline_id=baseline_id, **kwargs)

    def test_legacy_full_wire_format(self):
        report = cam_report()
        self.assertEqual(self.fmt(report, None), report)

    def test_summary_and_full_current_findings(self):
        report = cam_report(30, True)
        summary = self.fmt(report, "summary")
        full = self.fmt(report, "full")
        self.assertEqual(summary["findings"], validate(report)["findings"])
        self.assertEqual(summary["operationCounts"], validate(report)["operationCounts"])
        self.assertTrue(any(f["code"] == "OPERATION_WARNING" for f in summary["findings"]))
        self.assertFalse(summary["machineReady"])
        self.assertFalse(summary["simulationPerformed"])
        self.assertEqual({k:v for k,v in full.items() if k not in ("snapshotId", "outputMode")}, report)
        self.assertLess(len(json.dumps(summary)), len(json.dumps(report)))

    def test_diff_reports_precise_parameter_and_retains_unchanged_warning(self):
        before = cam_report(8, True)
        base = self.fmt(before, "summary")
        after = copy.deepcopy(before)
        op=after["setups"][0]["operations"][2]
        op["cuttingParameters"]["tool_feedCutting"]["value"] = 1900.
        result=self.fmt(after,"diff",base["snapshotId"])
        self.assertEqual(result["changeCount"], 1)
        c=result["changes"][0]
        self.assertIn({"id": op["id"]}, c["path"])
        self.assertEqual((c["before"],c["after"]),(1800.,1900.))
        self.assertEqual(result["current"]["findings"],validate(after)["findings"])
        self.assertFalse(result["current"]["machineReady"])

    def test_unchanged_diff_and_resolved_warning(self):
        before=cam_report(3,True); base=self.fmt(before,"summary")
        self.assertEqual(self.fmt(before,"diff",base["snapshotId"])["changeCount"],0)
        after=cam_report(3,False); d=self.fmt(after,"diff",base["snapshotId"])
        self.assertFalse(any(f["code"]=="OPERATION_WARNING" for f in d["current"]["findings"]))
        self.assertTrue(d["changes"])

    def test_keyed_insertion_removal_reordering(self):
        a={"ops":[{"id":1,"x":1},{"id":2,"x":2}]}
        b={"ops":[{"id":3,"x":3},{"id":2,"x":2},{"id":1,"x":1}]}
        d=output.changes_between(a,b)
        self.assertEqual([x["kind"] for x in d],["replaced","added"])
        self.assertEqual(d[0]["path"],["ops",{"order":True}])
        self.assertEqual(d[1]["path"],["ops",{"id":3}])
        d=output.changes_between(b,a)
        self.assertEqual([x["kind"] for x in d],["replaced","removed"])

    def test_duplicate_ids_and_null_missing(self):
        a={"ops":[{"id":1,"x":1},{"id":1,"x":2}],"a":None}
        b={"ops":[{"id":1,"x":3},{"id":1,"x":2}],"b":None}
        d=output.changes_between(a,b)
        self.assertEqual(d[0],{"path":["a"],"kind":"removed","before":None})
        self.assertEqual(d[1],{"path":["b"],"kind":"added","after":None})
        self.assertEqual(d[2]["path"],["ops"])

    def test_boolean_and_number_remain_distinct(self):
        self.assertEqual(output.changes_between({"x":False},{"x":0}),
                         [{"path":["x"],"kind":"replaced","before":False,"after":0}])

    def test_scope_and_session_isolation(self):
        r=cam_report(); base=self.fmt(r,"summary")["snapshotId"]
        for kwargs in ({"document":Document()},{"session":"session2"},{"scope":("cam","capture","B",3000)}):
            with self.assertRaisesRegex(ValueError,"Baseline unavailable"):
                self.fmt(r,"diff",base,**kwargs)
        self.doc.isValid=False
        with self.assertRaisesRegex(ValueError,"Baseline unavailable"):
            self.fmt(r,"diff",base)

    def test_cache_eviction_oversize_and_invalid_mode(self):
        self.cache=output.SnapshotCache(max_entries=1,max_bytes=100000)
        r=cam_report(); base=self.fmt(r,"summary")["snapshotId"]
        self.fmt(r,"summary")
        with self.assertRaisesRegex(ValueError,"Baseline unavailable"):
            self.fmt(r,"diff",base)
        self.cache=output.SnapshotCache(max_bytes=1)
        s=self.fmt(r,"summary")
        self.assertIsNone(s["snapshotId"]);self.assertIn("snapshotNote",s)
        for mode,baseline in (("diff",None),("invalid",None),("summary","x"),(None,"x")):
            with self.assertRaises(ValueError):
                self.fmt(r,mode,baseline)

    def test_design_keeps_every_problem_and_advisory(self):
        r=design_report(200,True,True)
        r["connectivity"]["weakConnections"]=[{"bodyA":"A","bodyB":"B","contactArea":.1}]
        r["interference"]["interferences"]=[{"body1":"A","body2":"B","volume":.2}]
        r["interference"]["realCount"]=1
        r["featureImpact"]["zeroImpactFeatures"]=[{"feature":"Cut","reason":"No impact"}]
        s=output.design_summary(r)
        self.assertEqual(s["passed"],r["passed"])
        for key in ("interference","featureImpact","deps","replication"):
            self.assertEqual(s[key],r[key])
        self.assertEqual(s["connectivity"]["clusters"],r["connectivity"]["clusters"])
        self.assertEqual(s["connectivity"]["weakConnections"],r["connectivity"]["weakConnections"])
        self.assertNotIn("connections",s["connectivity"])
        self.assertEqual(s["connectivity"]["connectionCount"],199)

    def test_snapshot_preserves_previous_report_not_mutable_objects(self):
        r=cam_report(3);base=self.fmt(r,"summary")["snapshotId"]
        r["document"]["modified"]=True
        d=self.fmt(r,"diff",base)
        self.assertEqual(d["changes"],[{"path":["document","modified"],"kind":"replaced","before":False,"after":True}])


if __name__=="__main__":
    unittest.main()
