"""Emit a public Fusion script for an idle execute_script(sandbox=True) test.

The scratch document is never saved; no local installed add-in is replaced.
The test exercises the candidate's actual Fusion API observations, not the
installed MCP registration (covered separately by the offline boundary test).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
def run(context):
    import adsk.core, adsk.fusion, importlib, json, sys, types
    app = adsk.core.Application.get()
    doc = app.activeDocument
    design = adsk.fusion.Design.cast(app.activeProduct)
    vp = adsk.core.ValueInput
    param = design.userParameters.add("DemoWidth", vp.createByString("100 mm"), "mm", "")
    root = design.rootComponent
    sk = root.sketches.add(root.xYConstructionPlane)
    sk.sketchCurves.sketchLines.addTwoPointRectangle(adsk.core.Point3D.create(0, 0, 0),
                                                    adsk.core.Point3D.create(10, 5, 0))
    root.features.extrudeFeatures.addSimple(sk.profiles.item(0), vp.createByReal(2),
                                            adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    design.computeAll()
    group = design.timeline.timelineGroups.add(0, design.timeline.count - 1)
    group.isCollapsed = True
    # Load only the candidate's pure modules, not the installed registration.
    package = types.ModuleType("_checkpoint_native_fixture")
    package.__path__ = [__TOOLS_DIR__]
    sys.modules[package.__name__] = package
    module = importlib.import_module(package.__name__ + ".project_checkpoint")
    try:
        products = module.find_products(doc)
        assert "DesignProductType" in products
        marker = design.timeline.markerPosition
        modified = doc.isModified
        first = module.capture_checkpoint(doc, design, parameter_names=["DemoWidth"])
        second = module.capture_checkpoint(doc, design, expected=first["resumeKey"])
        assert group.isCollapsed and marker == design.timeline.markerPosition
        assert doc.isModified == modified
        assert first["design"]["userParameterCount"] == 1
        assert first["design"]["bodyCount"] == 1
        assert first["design"]["timeline"]["healthCounts"]["healthy"] == 2
        assert not first["resumeKey"]["portable"]  # unsaved scratch is not portable
        assert second["comparison"]["status"] == "review_required"
        assert not second["comparison"]["changedSections"]
        param.expression = "110 mm"
        design.computeAll()
        third = module.capture_checkpoint(doc, design, expected=first["resumeKey"])
        assert "design" in third["comparison"]["changedSections"]
        print("CHECKPOINT_SMOKE " + json.dumps({
            "passed": True, "bodyCount": first["design"]["bodyCount"],
            "healthCounts": first["design"]["timeline"]["healthCounts"],
            "unsavedPortable": first["resumeKey"]["portable"],
            "unchangedComparison": second["comparison"]["status"],
            "changedSections": third["comparison"]["changedSections"],
            "timelineUnchanged": True
        }))
    finally:
        for key in list(sys.modules):
            if key == package.__name__ or key.startswith(package.__name__ + "."):
                del sys.modules[key]
'''

if __name__ == "__main__":
    print(SOURCE.replace("__TOOLS_DIR__", repr(str(ROOT / "addin/tools"))))
