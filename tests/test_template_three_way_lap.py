"""Run in an empty Fusion design. Check the crossing before and after a resize."""
import math

import adsk.core
import adsk.fusion
from helpers import sp
from woodworking.templates import three_way_lap


def run(context):
    design = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
    root = design.rootComponent
    assert root.bRepBodies.count == 0
    width = design.userParameters.add(
        "star_width", adsk.core.ValueInput.createByString("20 mm"), "mm", "")
    thickness = design.userParameters.add(
        "star_thick", adsk.core.ValueInput.createByString("18 mm"), "mm", "")
    args = dict(width="star_width", thickness="star_thick", reach="140 mm",
                tail="40 mm", ev=sp.DesignContext(design).ev)
    for invalid in ({"tail": "16 mm"}, {"thickness": "0 mm"}):
        try:
            three_way_lap.build(root, **{**args, **invalid})
        except ValueError:
            continue
        raise AssertionError("Invalid stock was accepted")

    rails = three_way_lap.build(root, **args)
    for w, t in ((2.0, 1.8), (2.5, 1.8), (2.54, 2.54)):
        thickness.value = t
        width.value = w
        design.computeAll()
        assert root.bRepBodies.count == 3
        assert all(b.isSolid and b.lumps.count == 1 for b in rails)
        # Inclusion-exclusion: three rectangles, three rhombi, one hexagon.
        area = 3 * 18 * w - 3 * w*w / math.sin(math.pi/3) + math.sqrt(3)*w*w/2
        assert math.isclose(sum(b.volume for b in rails), area * t, rel_tol=1e-6)
        objects = adsk.core.ObjectCollection.create()
        for i, body in enumerate(rails):
            objects.add(body)
            for j in range(3):
                point = adsk.core.Point3D.create(0, 0, (j + 0.5) * t / 3)
                inside = adsk.fusion.PointContainment.PointInsidePointContainment
                assert (body.pointContainment(point) == inside) == (i == j)
        # At x=0.7w the upper two strips no longer reach the X axis.
        # Step off it into the top strip, clear of the middle strip.
        for sign, owner in ((1, 2), (-1, 1)):
            p = adsk.core.Point3D.create(0.7*w, sign*0.4*w, t/2)
            assert rails[owner].pointContainment(p) == inside
        check = design.createInterferenceInput(objects)
        check.areCoincidentFacesIncluded = False
        assert design.analyzeInterference(check).count == 0
        print("Three-way lap PASS, width and thickness (cm):", w, t)
