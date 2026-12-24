"""Unit tests for read-only CAM inspection (no Fusion installation needed)."""
import importlib.util
import json
import pathlib
import unittest
from types import SimpleNamespace as NS

MODULE = pathlib.Path(__file__).resolve().parents[1] / "addin/tools/cam_inspection.py"
spec = importlib.util.spec_from_file_location("cam_inspection_for_test", MODULE)
cam_inspection = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cam_inspection)
inspect_cam = cam_inspection.inspect_cam
validate = cam_inspection.validate_snapshot


class Parameters:
    def __init__(self, **values):
        self.values = {
            name: NS(value=NS(value=v), expression=str(v), isEnabled=True)
            for name, v in values.items()
        }

    def itemByName(self, name):
        return self.values.get(name)


def body(name):
    return NS(name=name, objectType="BRepBody",
              boundingBox=NS(minPoint=NS(x=0., y=0., z=-2.),
                             maxPoint=NS(x=10., y=5., z=0.)))


def make_setup(name="A", stock_mode=0):
    return NS(name=name, operationId=1, isSuppressed=False, isOptional=False,
              operationType=0, stockMode=stock_mode,
              hasError=False, hasWarning=False, error="", warning="",
              parameters=Parameters(job_stockFixedX=10., job_stockFixedY=5.,
                                    job_stockFixedZ=2.),
              models=[body("part")], stockSolids=[body("stock")],
              fixtureEnabled=True, fixtures=[body("clamp")],
              machine=NS(vendor="Example", model="Router", hasSimulationModel=True),
              workCoordinateSystem=NS(asArray=lambda: (
                  1, 0, 0, 100, 0, 1, 0, 50, 0, 0, 1, 20, 0, 0, 0, 1)),
              allOperations=[])


def make_operation(setup, **overrides):
    data = dict(name="Rough", operationId=len(setup.allOperations) + 2,
                parent=setup, strategy="pocket",
                isSuppressed=False, isOptional=False, isGenerating=False,
                hasToolpath=True, isToolpathValid=True,
                hasWarning=False, warning="", hasError=False, error="",
                parameters=Parameters(tool_feedCutting=1800.,
                                      maximumStepdown=.4, maximumStepover=.5),
                tool=NS(description="End mill", parameters=Parameters(tool_number=1,
                        tool_diameter=1.27, tool_fluteLength=3.175),
                        toJson=lambda: json.dumps({"holder": {"segments": [{}]}})))
    data.update(overrides)
    op = NS(**data)
    setup.allOperations.append(op)
    return op


class FakeCAM:
    def __init__(self, setups):
        self.setups = setups
        self.calls = []

    def checkToolpath(self, operation):
        self.calls.append(("check", operation.name))
        return operation.isToolpathValid

    def getMachiningTime(self, obj, scale, rapid, change):
        self.calls.append(("estimate", obj.name, scale, rapid, change))
        return NS(machiningTime=30., totalFeedTime=20., totalRapidTime=10.,
                  feedDistance=15., rapidDistance=50.)


class TestCAMInspection(unittest.TestCase):
    def test_capture_units_and_native_time(self):
        s = make_setup()
        make_operation(s)
        cam = FakeCAM([s])
        snapshot = inspect_cam(cam, rapid_feed_mm_min=3000)
        setup = snapshot["setups"][0]
        op = setup["operations"][0]
        self.assertEqual(setup["wcs"]["originMm"], [100, 50, 20])
        self.assertEqual(setup["models"][0]["boundingBoxMm"]["max"], [100, 50, 0])
        self.assertEqual(setup["setupParameters"]["job_stockFixedX"]["value"], 100)
        self.assertEqual(op["tool"]["parameters"]["tool_diameter"]["value"], 12.7)
        self.assertEqual(op["cuttingParameters"]["maximumStepdown"]["value"], 4)
        self.assertEqual(op["cuttingParameters"]["tool_feedCutting"]["value"], 1800)
        self.assertEqual(op["estimate"]["effectiveRapidMmMin"], 3000)
        self.assertIn(("estimate", "Rough", 100., 5., 0.), cam.calls)
        self.assertIn(("estimate", "A", 100., 5., 0.), cam.calls)
        self.assertFalse(snapshot["simulationPerformed"])

    def test_valid_path_is_not_machine_ready(self):
        s = make_setup()
        make_operation(s)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "preflight_passed")
        self.assertEqual(result["operationCounts"]["active"], 1)
        self.assertFalse(result["machineReady"])
        self.assertFalse(result["simulationPerformed"])
        self.assertIn("material_removal_and_remaining_stock", result["unverified"])

    def test_warning_is_not_silent_pass(self):
        s = make_setup()
        make_operation(s, hasWarning=True, warning="Pocket too small for ramp")
        report = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual([f["code"] for f in report["findings"]], ["OPERATION_WARNING"])
        self.assertEqual(report["findings"][0]["detail"], "Pocket too small for ramp")

    def test_invalid_and_missing_paths(self):
        s = make_setup()
        make_operation(s, hasToolpath=False, isToolpathValid=False)
        make_operation(s, name="Finish", isToolpathValid=False)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "failed")
        self.assertEqual({x["code"] for x in result["findings"]},
                         {"MISSING_TOOLPATH", "STALE_OR_INVALID_TOOLPATH"})

    def test_check_toolpath_disagrees_with_cached_status(self):
        s = make_setup()
        make_operation(s)
        cam = FakeCAM([s])
        cam.checkToolpath = lambda op: False
        result = validate(inspect_cam(cam))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["findings"][0]["code"], "STALE_OR_INVALID_TOOLPATH")

    def test_suppressed_nested_folder_skips_path_validation(self):
        s = make_setup()
        make_operation(s)
        folder = NS(operationId=12, isSuppressed=True, isOptional=False, parent=s)
        make_operation(s, name="Suppressed", parent=folder, hasToolpath=False,
                       isToolpathValid=False, hasError=True)
        cam = FakeCAM([s])
        result = validate(inspect_cam(cam, rapid_feed_mm_min=3000))
        self.assertEqual(result["operationCounts"], {
            "active": 1, "suppressed": 1, "unknownSuppression": 0})
        self.assertEqual(result["status"], "preflight_passed")
        self.assertNotIn(("check", "Suppressed"), cam.calls)
        self.assertFalse(any(c[1] == "Suppressed" for c in cam.calls))

    def test_only_suppressed_operations_not_passed(self):
        s = make_setup()
        make_operation(s, isSuppressed=True)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["operationCounts"]["suppressed"], 1)

    def test_optional_and_generating_are_review(self):
        s = make_setup()
        make_operation(s, isOptional=True, isGenerating=True, hasToolpath=False)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("GENERATION_IN_PROGRESS", {x["code"] for x in result["findings"]})
        self.assertNotIn("MISSING_TOOLPATH", {x["code"] for x in result["findings"]})

    def test_unknown_is_not_false(self):
        s = make_setup()
        op = make_operation(s)
        del op.hasWarning
        op.parent = None
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["operationCounts"]["unknownSuppression"], 1)

    def test_missing_workholding_and_holder(self):
        s = make_setup(stock_mode=6)
        s.fixtures = []
        s.machine = None
        o = make_operation(s)
        o.tool.toJson = lambda: "{}"
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual({f["code"] for f in result["findings"]}, {
            "FIXTURE_GEOMETRY_UNVERIFIED", "MACHINE_SIMULATION_MODEL_UNVERIFIED",
            "HOLDER_GEOMETRY_UNVERIFIED"})

    def test_model_outside_solid_stock_envelope_is_review(self):
        s = make_setup(stock_mode=6)
        s.models[0].boundingBox.maxPoint.x = 12.
        make_operation(s)
        report = inspect_cam(FakeCAM([s]))
        self.assertEqual(report["setups"][0]["stockWorldEnvelopeMm"]["size"], [100, 50, 20])
        self.assertTrue(report["setups"][0]["modelOutsideSolidStockEnvelope"])
        result = validate(report)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["findings"][0]["code"], "MODEL_OUTSIDE_SOLID_STOCK_ENVELOPE")

    def test_setup_warnings_are_visible(self):
        s = make_setup()
        s.hasWarning = True
        s.warning = "Check stock"
        make_operation(s)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["findings"][0]["code"], "SETUP_WARNING")

    def test_missing_solid_stock_is_error(self):
        s = make_setup(stock_mode=6)
        s.stockSolids = []
        make_operation(s)
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["findings"][0]["code"], "SOLID_STOCK_MISSING_OR_UNKNOWN")

    def test_empty_or_non_milling_setup_not_a_pass(self):
        self.assertEqual(validate(inspect_cam(FakeCAM([])))["status"], "failed")
        s = make_setup()
        s.operationType = 1
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["findings"][0]["code"], "UNSUPPORTED_SETUP_TYPE")

    def test_setup_selection_avoids_unrelated_reads(self):
        a, b = make_setup("A"), make_setup("B")
        make_operation(a, name="A rough")
        make_operation(b, name="B rough")
        cam = FakeCAM([a, b])
        result = inspect_cam(cam, setup_name="B")
        self.assertEqual([s["name"] for s in result["setups"]], ["B"])
        self.assertEqual(cam.calls, [("check", "B rough")])
        with self.assertRaises(ValueError):
            inspect_cam(cam, setup_name="Not a setup")

    def test_invalid_speed_fails_before_reads(self):
        cam = FakeCAM([make_setup()])
        for v in (0, -1, float("inf"), float("nan"), True, "5000"):
            with self.subTest(v=v), self.assertRaises(ValueError):
                inspect_cam(cam, rapid_feed_mm_min=v)
        self.assertEqual(cam.calls, [])

    def test_unknown_setup_flags_require_review(self):
        for flag in ("hasError", "hasWarning"):
            with self.subTest(flag=flag):
                s = make_setup()
                make_operation(s)
                delattr(s, flag)
                result = validate(inspect_cam(FakeCAM([s])))
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["findings"][0]["code"], "SETUP_STATE_UNVERIFIED")

    def test_one_fixture_without_bounds_requires_review(self):
        s = make_setup()
        make_operation(s)
        s.fixtures.append(NS(name="second clamp"))
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["findings"][0]["code"], "FIXTURE_BOUNDS_UNAVAILABLE")

    def test_stock_error_despite_positive_dimension(self):
        s = make_setup()
        make_operation(s)
        s.parameters.itemByName("job_stockFixedX").error = "Invalid stock"
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["findings"][0]["detail"]["parameter"], "job_stockFixedX")

    def test_tool_error_despite_positive_diameter(self):
        s = make_setup()
        op = make_operation(s)
        op.tool.parameters.itemByName("tool_diameter").error = "Invalid tool"
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["findings"][0]["detail"]["parameter"], "tool_diameter")

    def test_operation_override_does_not_hide_tool_error(self):
        s = make_setup()
        op = make_operation(s)
        op.tool.parameters.itemByName("tool_diameter").error = "Invalid tool"
        op.parameters = Parameters(tool_diameter=0.6)
        report = inspect_cam(FakeCAM([s]))
        tool = report["setups"][0]["operations"][0]["tool"]
        self.assertEqual(tool["parameters"]["tool_diameter"]["value"], 6)
        self.assertEqual(validate(report)["status"], "failed")

    def test_parameter_diagnostic_with_unknown_enabled_state(self):
        s = make_setup()
        op = make_operation(s)
        param = op.parameters.itemByName("maximumStepdown")
        del param.isEnabled
        param.error = "Invalid depth"
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "needs_review")
        finding = result["findings"][0]
        self.assertEqual(finding["code"], "PARAMETER_ENABLEMENT_UNKNOWN")
        self.assertEqual(finding["detail"]["message"], "Invalid depth")

    def test_disabled_parameter_diagnostic_is_not_active_error(self):
        s = make_setup()
        op = make_operation(s)
        param = op.parameters.itemByName("maximumStepover")
        param.isEnabled = False
        param.error = "irrelevant"
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "preflight_passed")
        param.isEnabled = True
        result = validate(inspect_cam(FakeCAM([s])))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["findings"][0]["code"], "PARAMETER_ERROR")


if __name__ == "__main__":
    unittest.main()
