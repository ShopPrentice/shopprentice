"""Synthetic checkpoint report size comparison; not an LLM token benchmark."""
import json
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests.test_project_checkpoint import capture, make_design, make_doc
from tests.test_cam_inspection import make_setup, make_operation, FakeCAM, inspect_cam, validate

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

setup = make_setup()
for index in range(100):
    make_operation(setup, name=f"Operation {index}", hasWarning=index % 10 == 0,
                   warning="Review tool entry" if index % 10 == 0 else "")
cam = FakeCAM([setup])
raw = inspect_cam(cam)
validation = validate(raw)
checkpoint = capture(make_doc(), make_design(), cam)
assert checkpoint["cam"]["preflight"] == validation
full_size = len(encode(raw)) + len(encode(validation))
checkpoint_size = len(encode(checkpoint))
print(f"100 operations, {len(validation['findings'])} findings retained")
print(f"Full CAM capture + preflight: {full_size:,} bytes")
print(f"Checkpoint (including design/identity): {checkpoint_size:,} bytes")
print(f"Reduction: {(1-checkpoint_size/full_size)*100:.1f}%")
