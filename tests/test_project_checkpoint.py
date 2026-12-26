"""Offline checkpoint and cross-session comparison tests."""
import importlib
import json
import pathlib
import sys
import subprocess
import types
import unittest
from types import SimpleNamespace as NS
from tests.test_cam_inspection import make_setup, make_operation, FakeCAM

# Load the pure module without running the Fusion-only tools package registry.
PACKAGE = "_checkpoint_test_tools"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(pathlib.Path(__file__).resolve().parents[1] / "addin/tools")]
sys.modules[PACKAGE] = package
capture = importlib.import_module(PACKAGE + ".project_checkpoint").capture_checkpoint


def make_doc(**kwargs):
    data = dict(name="Example design", isSaved=True, isModified=False, isUpToDate=True,
                allDocumentReferences=[],
                dataFile=NS(id="urn:example:design", name="Example design",
                            versionNumber=3, latestVersionNumber=3, isComplete=True))
    data.update(kwargs)
    return NS(**data)


def point(x=0, y=0, z=0):
    return NS(x=x, y=y, z=z)


def body(name="Seat"):
    return NS(name=name, isSolid=True, volume=100.,
              boundingBox=NS(minPoint=point(), maxPoint=point(20, 10, 3)))


def feature(name="Extrude", health=0, message=""):
    return NS(name=name, healthState=health, isGroup=False, isSuppressed=False,
              isRolledBack=False, errorOrWarningMessage=message)


class Collection(list):
    @property
    def count(self):
        return len(self)

    def item(self, index):
        return self[index]


class Timeline(Collection):
    @property
    def markerPosition(self):
        return len(self)


class Group(Collection):
    isGroup = True

    @property
    def isCollapsed(self):
        return True

    @isCollapsed.setter
    def isCollapsed(self, value):
        raise AssertionError("must not expand group")


def make_design():
    return NS(designType=1,
              userParameters=[NS(name="Width", expression="400 mm", unit="mm", value=40.),
                              NS(name="Height", expression="450 mm", unit="mm", value=45.)],
              timeline=Timeline([feature()]),
              rootComponent=NS(bRepBodies=[body()], allOccurrences=[],
                               features=NS(deriveFeatures=[])))


def make_cam():
    setup = make_setup()
    make_operation(setup)
    return FakeCAM([setup])


class Tests(unittest.TestCase):
    def test_saved_project_and_selected_parameter(self):
        r = capture(make_doc(), make_design(), parameter_names=["Width"],
                    handoff={"next_steps": ["Confirm fit"], "evidence": ["review.json"]})
        self.assertEqual(r["document"]["file"]["version"], 3)
        self.assertEqual(r["design"]["userParameterCount"], 2)
        self.assertEqual(r["design"]["selectedParameters"][0]["expression"], "400 mm")
        self.assertEqual(r["callerReportedHandoff"]["evidence"], ["review.json"])
        self.assertTrue(r["resumeKey"]["portable"])
        self.assertFalse(r["machineReady"])
        self.assertFalse(r["cam"]["available"])

    def test_independent_reconstructed_objects_match(self):
        first = capture(make_doc(), make_design(), make_cam())
        # Entirely new objects + JSON round-trip, no process-local snapshot ID.
        key = json.loads(json.dumps(first["resumeKey"]))
        nxt = capture(make_doc(), make_design(), make_cam(), expected=key)
        self.assertEqual(nxt["comparison"]["status"], "observations_match")
        self.assertFalse(nxt["machineReady"])

    def test_revision_or_document_identity_mismatch(self):
        doc = make_doc()
        first = capture(doc, make_design())["resumeKey"]
        doc.dataFile.id = "urn:example:different"
        other = capture(doc, make_design(), expected=first)
        self.assertIn("identity", other["comparison"]["changedSections"])
        doc.dataFile.id = first["documentId"]
        doc.dataFile.versionNumber = doc.dataFile.latestVersionNumber = 4
        self.assertIn("identity", capture(doc, make_design(), expected=first)["comparison"]["changedSections"])

    def test_wrong_document_does_not_inspect_other_products(self):
        key = capture(make_doc(), make_design())["resumeKey"]
        wrong = make_doc()
        wrong.dataFile.id = "urn:example:other"
        class UnsafeToRead:
            @property
            def userParameters(self):
                raise AssertionError("other document was inspected")
        r = capture(wrong, UnsafeToRead(), expected=key)
        self.assertIsNone(r["resumeKey"])
        self.assertEqual(r["comparison"]["changedSections"], ["identity"])

    def test_mcp_wrapper_registration_and_read_only_dispatch(self):
        # Separate interpreter avoids polluting adsk/primitives mocks used by
        # the repository's other unit tests.
        script = r"""
import sys, types, importlib, json, pathlib
from types import SimpleNamespace as NS
from tests.test_project_checkpoint import make_doc, make_design, make_cam
base = pathlib.Path.cwd() / "addin"
sys.path.insert(0, str(base))
pkg = types.ModuleType("_native_boundary")
pkg.__path__ = [str(base / "tools")]
sys.modules[pkg.__name__] = pkg
doc = make_doc()
design, cam = make_design(), make_cam()
design.productType = "DesignProductType"
cam.productType = "CAMProductType"
doc.products = [design, cam]
app = NS(activeDocument=doc)
adsk = types.ModuleType("adsk")
adsk.core = types.ModuleType("adsk.core")
adsk.fusion = types.ModuleType("adsk.fusion")
adsk.cam = types.ModuleType("adsk.cam")
adsk.core.Application = NS(get=lambda: app)
adsk.fusion.Design = NS(cast=lambda p: p)
adsk.cam.CAM = NS(cast=lambda p: p)
for mod in (adsk, adsk.core, adsk.fusion, adsk.cam):
    sys.modules[mod.__name__] = mod
wrapper = importlib.import_module("_native_boundary.capture_project_checkpoint")
from primitives.registry import get_registry
# The wrapper must have registered the actual tool, not just a pure helper.
registry = get_registry()
item = registry.get_tool("capture_project_checkpoint")
assert item.run_on_main_thread
schema = item.primitive.to_dict()["inputSchema"]
assert schema["additionalProperties"] is False
first = item.handler(parameter_names=["Width"])
assert not first["isError"], first
key = json.loads(first["content"][0]["text"])["resumeKey"]
assert key["portable"]
next_result = item.handler(expected=key)
assert json.loads(next_result["content"][0]["text"])["comparison"]["status"] == "observations_match"
doc.products = [design]
assert not item.handler()["isError"]  # missing CAM product is normal
assert json.loads(item.handler()["content"][0]["text"])["cam"]["available"] is False
doc.products = None
assert item.handler()["isError"]  # unreadable product collection is not absence
app.activeDocument = None
assert item.handler()["isError"]
"""
        r = subprocess.run([sys.executable, "-c", script], cwd=pathlib.Path(__file__).resolve().parents[1],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_hidden_parameter_change_detected(self):
        design = make_design()
        key = capture(make_doc(), design, parameter_names=["Width"])["resumeKey"]
        design.userParameters[1].expression = "500 mm"
        r = capture(make_doc(), design, parameter_names=["Width"], expected=key)
        self.assertEqual(r["comparison"]["changedSections"], ["design"])

    def test_body_volume_change_detected_despite_same_bounds(self):
        design = make_design()
        key = capture(make_doc(), design)["resumeKey"]
        design.rootComponent.bRepBodies[0].volume += 1
        self.assertEqual(capture(make_doc(), design, expected=key)["comparison"]["changedSections"], ["design"])

    def test_assembly_occurrence_bodies(self):
        design = make_design()
        design.rootComponent.allOccurrences = [NS(fullPathName="Leg:1", bRepBodies=[body("Leg")],
                                                         component=NS(features=NS(deriveFeatures=[])))]
        r = capture(make_doc(), design)
        self.assertEqual(r["design"]["bodyCount"], 2)
        self.assertEqual(r["design"]["solidBodyCount"], 2)

    def test_order_and_cutting_parameters_change(self):
        cam = make_cam()
        setup = cam.setups[0]
        make_operation(setup, name="Finish")
        key = capture(make_doc(), make_design(), cam)["resumeKey"]
        setup.allOperations.reverse()
        r = capture(make_doc(), make_design(), cam, expected=key)
        self.assertEqual(r["comparison"]["changedSections"], ["cam"])
        self.assertEqual(r["cam"]["setups"][0]["operations"][0]["name"], "Finish")
        setup.allOperations.reverse()
        setup.allOperations[0].parameters.values["tool_feedCutting"].value.value = 1900.
        self.assertEqual(capture(make_doc(), make_design(), cam, expected=key)["comparison"]["changedSections"], ["cam"])

    def test_preserves_all_cam_findings_and_simulation_limitations(self):
        cam = make_cam()
        op = cam.setups[0].allOperations[0]
        op.hasWarning, op.warning, op.hasToolpath = True, "Review", False
        r = capture(make_doc(), make_design(), cam)
        findings = r["cam"]["preflight"]["findings"]
        self.assertIn("OPERATION_WARNING", [f["code"] for f in findings])
        self.assertIn("MISSING_TOOLPATH", [f["code"] for f in findings])
        self.assertFalse(r["cam"]["preflight"]["simulationPerformed"])
        self.assertIn("material_removal_and_remaining_stock", r["cam"]["preflight"]["unverified"])
        self.assertFalse(r["machineReady"])

    def test_outdated_reference_and_unknown_reference(self):
        f = NS(id="urn:linked", name="Leg", versionNumber=1, latestVersionNumber=2, isComplete=True)
        ref = NS(dataFile=f, outOfDate=True, isOutOfDate=True, isValid=True)
        doc = make_doc(allDocumentReferences=[ref])
        r = capture(doc, make_design())
        self.assertEqual(r["references"]["items"][0]["file"]["version"], 1)
        self.assertIn("REFERENCES_OUTDATED_OR_UNKNOWN", r["reviewItems"])
        self.assertFalse(r["resumeKey"]["portable"])
        doc.allDocumentReferences = None
        r = capture(doc, make_design())
        self.assertIn("REFERENCES_OUTDATED_OR_UNKNOWN", r["reviewItems"])

    def test_derive_dependency_not_in_document_references(self):
        design = make_design()
        f = NS(id="urn:derived", name="Source", versionNumber=2, latestVersionNumber=2, isComplete=True)
        ref = NS(dataFile=f, isOutOfDate=False, isValid=True, version=2)
        design.rootComponent.features.deriveFeatures = [NS(name="Derive1", documentReference=ref)]
        first = capture(make_doc(), design)
        self.assertEqual(first["references"]["items"], [])
        self.assertEqual(first["references"]["deriveItems"][0]["reference"]["file"]["version"], 2)
        self.assertTrue(first["resumeKey"]["portable"])
        ref.isOutOfDate = True
        r = capture(make_doc(), design, expected=first["resumeKey"])
        self.assertEqual(r["comparison"]["changedSections"], ["references"])
        self.assertFalse(r["resumeKey"]["portable"])

    def test_unreadable_derive_not_treated_as_no_references(self):
        design = make_design()
        class Derive:
            name = "Derive1"
            @property
            def documentReference(self):
                raise RuntimeError("unavailable reference")
        design.rootComponent.features.deriveFeatures = [Derive()]
        r = capture(make_doc(), design)
        self.assertIn("REFERENCES_OUTDATED_OR_UNKNOWN", r["reviewItems"])
        self.assertFalse(r["resumeKey"]["portable"])
        self.assertEqual(len(r["references"]["deriveItems"]), 1)

    def test_unsaved_and_dirty_cannot_resume_as_match(self):
        for doc in (make_doc(isModified=True), make_doc(isSaved=False, dataFile=None)):
            key = capture(doc, make_design())["resumeKey"]
            self.assertFalse(key["portable"])
            self.assertEqual(capture(doc, make_design(), expected=key)["comparison"]["status"], "review_required")

    def test_error_and_warning_in_collapsed_group(self):
        design = make_design()
        design.timeline = Timeline([Group([feature("A", 1, "warning"), feature("B", 2, "failure")])])
        r = capture(make_doc(), design)
        self.assertEqual([x["message"] for x in r["design"]["timeline"]["findings"]], ["warning", "failure"])
        self.assertIn("TIMELINE_REVIEW_REQUIRED", r["reviewItems"])

    def test_rolled_timeline_and_missing_parameter(self):
        design = make_design()
        design.timeline = NS(count=1, item=lambda i: feature(), markerPosition=0)
        r = capture(make_doc(), design, parameter_names=["Missing"])
        self.assertIn("TIMELINE_NOT_AT_END_OR_UNKNOWN", r["reviewItems"])
        self.assertEqual(r["design"]["missingParameters"], ["Missing"])

    def test_failed_capture_does_not_claim_complete(self):
        design = make_design()
        design.rootComponent.bRepBodies[0].boundingBox = None
        r = capture(make_doc(), design)
        self.assertIn("BODY_METADATA_INCOMPLETE", r["reviewItems"])
        self.assertFalse(r["resumeKey"]["portable"])

    def test_direct_design_no_timeline(self):
        design = make_design()
        design.designType = 0
        design.timeline = None
        r = capture(make_doc(), design)
        self.assertNotIn("TIMELINE_UNAVAILABLE", r["reviewItems"])
        self.assertTrue(r["resumeKey"]["portable"])

    def test_validation_and_schema_rejection(self):
        for kwargs in ({"parameter_names": ["Width", "Width"]},
                       {"parameter_names": ["A"] * 33},
                       {"handoff": {"next_steps": ["X" * 513]}},
                       {"handoff": {"arbitrary": []}},
                       {"expected": {"schemaVersion": 99}},
                       {"expected": {}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                capture(make_doc(), make_design(), **kwargs)

    def test_no_cam_write_or_time_estimate(self):
        cam = make_cam()
        capture(make_doc(), make_design(), cam)
        self.assertEqual(cam.calls, [("check", "Rough")])


if __name__ == "__main__":
    unittest.main()
