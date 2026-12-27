"""Print an existing public example plus native Fusion smoke checks.

Send the emitted source to execute_script with sandbox=True in an idle Fusion
session. This is a CAD smoke test, not a test of agent prompting or end-to-end
validation; no project is saved. Read the DD_SMOKE JSON in the response.
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {
    "coffee-table": ("coffee_table.py", 6),
    "mirror-frame": ("mirror_frame.py", 5),
    "bench": ("bench.py", 11),
}


def make_script(sample):
    filename, expected = SAMPLES[sample]
    source = (ROOT / "examples" / sample / filename).read_text()
    return source + f"""

_original_run = run
def run(context):
    _original_run(context)
    import json
    import adsk.core, adsk.fusion
    app = adsk.core.Application.get()
    d = adsk.fusion.Design.cast(app.activeProduct)
    computed = d.computeAll()
    root = d.rootComponent
    bodies = [b for b in root.bRepBodies if b.isSolid]
    for occ in root.allOccurrences:
        bodies += [b for b in occ.bRepBodies if b.isSolid]
    real = [b for b in bodies if not b.name.startswith('DM_')]
    coll = adsk.core.ObjectCollection.create()
    for b in real:
        coll.add(b)
    result = d.analyzeInterference(d.createInterferenceInput(coll))
    errors = []
    for i in range(d.timeline.count):
        e = d.timeline.item(i).entity
        if hasattr(e, 'healthState') and e.healthState == adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState:
            errors.append(e.name)
    report = dict(computeAll=computed, solid_names=[b.name for b in real],
                  solid_count=len(real), expected_count={expected},
                  interference_count=result.count, feature_errors=errors)
    report['passed'] = bool(computed and len(real) == {expected} and result.count == 0 and not errors)
    print('DD_SMOKE: ' + json.dumps(report))
    if not report['passed']:
        raise RuntimeError('Native Fusion smoke checks failed')
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", choices=SAMPLES)
    print(make_script(parser.parse_args().sample))
