"""Compare document bytes for explicit route profiles; not a token estimator."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "codex/woodworking"))
from build_progressive import render, CORE

full = (ROOT / "commands/woodworking.md").read_text(encoding="utf-8")
_, sections, core = render(full)
old_wrapper = (ROOT / "codex/woodworking/SKILL.md").stat().st_size
new_wrapper = (ROOT / "codex/woodworking/SKILL-progressive.md").stat().st_size

# Common supporting docs are included equally on both sides. These are
# illustrative profiles, not automatic trace data from a model.
profiles = {
    "read-only inspection": ([], []),
    "parameter-only edit": (
        ["parameter-planning", "incremental-build"],
        ["incremental-updates.md"],
    ),
    "existing feature edit": (
        ["incremental-build", "fusion-api-rules", "standard-helpers",
         "component-structure", "construction-planes", "naming"],
        ["mcp-advanced.md"],
    ),
    "full new furniture build": (
        list(sections.keys() - set(CORE)),
        ["types/stool.md", "joinery.md", "joinery/grain-and-strength.md"],
    ),
}
for label, (loads, refs) in profiles.items():
    external = sum((ROOT / "docs" / doc).stat().st_size for doc in set(refs))
    old = old_wrapper + len(full.encode()) + external
    new = new_wrapper + len(core.encode()) + external + sum(
        len(sections[s].encode()) for s in set(loads) - set(CORE)
    )
    print(f"{label:27} {old:7,} -> {new:7,} bytes ({(1-new/old)*100:+.1f}%)")
