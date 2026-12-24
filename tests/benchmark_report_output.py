"""Compare serialized byte counts with identical mock CAM/validation findings.

Run from the repository root: python -m tests.benchmark_report_output
Counts use compact JSON for *all* variants, intentionally excluding any
serialization-whitespace advantage. Bytes are not model tokens or billing.
"""
import copy
import json

from tests.test_report_output import (Document, cam_report, design_report,
                                      output, validate)


def size(value):
    return len(json.dumps(value, separators=(",", ":")).encode("utf-8"))


def benchmark():
    print("CAM ops | full bytes | summary bytes | one-feed diff bytes")
    for count in (1, 10, 30, 100):
        report = cam_report(count, warning=True)
        cache = output.SnapshotCache()
        scope = ("cam", "capture")
        doc = Document()
        before = cache.format(report, output.cam_summary(report, validate(report)),
                              mode="summary", document=doc, scope=scope)
        after = copy.deepcopy(report)
        after["setups"][0]["operations"][-1]["cuttingParameters"]["tool_feedCutting"]["value"] = 1900
        diff = cache.format(after, output.cam_summary(after, validate(after)),
                            mode="diff", baseline_id=before["snapshotId"],
                            document=doc, scope=scope)
        assert diff["current"]["findings"] == validate(after)["findings"]
        print(f"{count:7} | {size(report):10} | {size(before):13} | {size(diff):19}")
    print("Design bodies | full bytes | summary bytes")
    for count in (4, 200):
        report = design_report(count)
        concise = output.SnapshotCache().format(report, output.design_summary(report),
                                                mode="summary", document=Document(), scope=("design",))
        print(f"{count:13} | {size(report):10} | {size(concise):13}")


if __name__ == "__main__":
    benchmark()
