"""Three equal rectangular rails crossing at 120 degrees in the root XY plane."""
import math

import adsk.core
import adsk.fusion

from helpers import sp

METADATA = {
    "name": "three_way_lap",
    "category": "joinery",
    "description": "Flush three-way lap for a radial star of three rails",
    "best_for": ["stool stretchers", "radial table bases"],
    "requires": ["root component", "equal stock", "120 degree spacing"],
    "params": {"width": "Rail width", "thickness": "Vertical stock thickness",
               "reach": "Centre to long end", "tail": "Centre to short end"},
}


def build(root, *, width, thickness, reach, tail, ev, prefix="Star"):
    """Return bottom, middle and top rails. Supply positive length expressions.

    Bottom faces start at Z=0. Long ends point along +X, 120 and 240 degrees.
    Both ends must extend beyond every crossing. Cut end joinery afterwards.
    """
    w, t, front, back = map(ev, (width, thickness, reach, tail))
    if root != root.parentDesign.rootComponent:
        raise ValueError("Use the root component for origin-based rail sketches")
    if not all(math.isfinite(x) and x > 0 for x in (w, t, front, back)):
        raise ValueError("Rail dimensions must be positive finite lengths")
    if min(front, back) <= math.sqrt(3) * w / 2:
        raise ValueError("Both rail ends must extend beyond the crossing")

    third = f"({thickness}) / 3"
    planes = [root.xYConstructionPlane]
    for level in (1, 2):
        plane = sp.off_plane(root, planes[0], f"{level} * ({third})",
                             f"{prefix}_Level_{level}")
        plane.isLightBulbOn = False
        planes.append(plane)

    def strip(index, low, high, name):
        z = f"{low} * ({third})"
        sketch, profile = sp.sketch_rect_model(
            root, planes[low], (f"-({tail})", f"-({width}) / 2", z),
            {"x": f"({reach}) + ({tail})", "y": width}, name + "_Sketch", ev)
        sketch.isVisible = False
        feature = sp.ext_new(root, profile, f"{high-low} * ({third})", name)
        body = feature.bodies.item(0)
        if index:
            matrix = adsk.core.Matrix3D.create()
            matrix.setToRotation(index * 2 * math.pi / 3,
                                 adsk.core.Vector3D.create(0, 0, 1),
                                 adsk.core.Point3D.create(0, 0, 0))
            objects = adsk.core.ObjectCollection.create()
            objects.add(body)
            moves = root.features.moveFeatures
            move = moves.createInput2(objects)
            move.defineAsFreeMove(matrix)
            moves.add(move).name = name + "_Rotate"
        body.name = name
        return body

    rails = [strip(i, 0, 3, f"{prefix}_{i+1}") for i in range(3)]
    # Each pair shares one interface. Outside the triple intersection, the
    # top rail fills the middle tier wherever only bottom and top cross.
    for lower, upper, split in ((0, 1, 1), (0, 2, 1), (1, 2, 2)):
        label = f"{prefix}_{lower+1}_{upper+1}"
        for target, source, lo, hi in ((lower, upper, split, 3),
                                       (upper, lower, 0, split)):
            name = f"{label}_Cut_{target+1}"
            cutter = strip(source, lo, hi, name + "_Tool")
            sp.combine(rails[target], cutter,
                       adsk.fusion.FeatureOperations.CutFeatureOperation, False, name)
    return tuple(rails)
