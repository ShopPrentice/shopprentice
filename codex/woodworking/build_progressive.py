#!/usr/bin/env python3
"""Build an opt-in progressive view of the already-patched canonical command.

No runtime dependency, no Fusion calls. Keep WOODWORKING.md intact as the full
fallback; copy complete sections without rewriting their instructions.
"""
import argparse
from pathlib import Path
import re

# Exact headings deliberately fail closed when the canonical guide changes.
SECTIONS = {
    "Before You Start: Pick the Mode": "mode",
    "Design Philosophy: Think Like a Furniture Maker at the Fusion 360 UI": "design-philosophy",
    "Topic Reference": "topic-reference",
    "Parameter Planning": "parameter-planning",
    "Design-First Planning": "design-first-planning",
    "Fusion 360 API Rules": "fusion-api-rules",
    "Standard Helpers": "standard-helpers",
    "Joinery Rules": "joinery-rules",
    "Incremental Build Strategy": "incremental-build",
    "MCP Live Execution": "live-execution",
    "Component Structure Template": "component-structure",
    "Construction Planes": "construction-planes",
    "Naming Convention": "naming",
    "Verification Checklist": "verification",
}

ROUTING = """# Progressive woodworking guide

The full installed [WOODWORKING.md](WOODWORKING.md) remains authoritative.
Do not load it by default in progressive mode. The sections below are generated
verbatim from that same file; load the applicable sections before the relevant
decision or operation. Once loaded, do not reread an unchanged section in the
same context. If a task changes scope, load the newly relevant sections. If unsure
which rules apply, read the full guide rather than guessing. Paths beginning
with `docs/` in these sections refer to the ShopPrentice repository, not the
installed skill directory.

## Always apply

- Match the requested scope. Review/analysis/script-only requests do not
  authorize editing the live document. Never clean, overwrite, save, transfer
  ownership, or post-process unrelated work; preserve unsaved UI edits.
- Parametric features and named components are the default. Derive fit and
  positions from shared parameters, not baked coordinates. Build one template
  then mirror/pattern where appropriate; verify body counts. Per-corner
  participant-body exceptions must be handled independently.
- Use mechanical interlock and grain-aware joinery; make matching voids by
  CUT using the fitting body, then JOIN to its owning body. No positive-volume
  overlaps across valid parameter changes. Account for cross-grain movement.
- Plan before code; validate each phase, never suppress or disregard failures.
  For new builds create model.json before the script and never accept
  DEPS SKIPPED as a clean pass. Verify intended geometry as well as tool status.
- For actual model changes, read the exact routing below. Do not treat this
  short summary as a replacement for the applicable authoritative rules.
- Work in the project folder, never edit the installed repo. Resume from the
  project README and update it after work. Follow the configured screenshot
  policy in the live-execution section below.

## Load by task and phase

| When | Read these generated sections before proceeding |
|---|---|
| Read-only inspection or question | Core only; then targeted reference for the question. No model edits. |
| Existing model inspection before an additive edit | [Incremental build](sections/incremental-build.md), repository `docs/mcp-advanced.md` (Approach 2). |
| Change an existing parameter/expression | [Parameter planning](sections/parameter-planning.md); [Incremental build](sections/incremental-build.md) for modification/resume, `docs/incremental-updates.md` parameter robustness section for validation. For size variations, read its Size Variations section. |
| New furniture or structural redesign, before planning | [Design philosophy](sections/design-philosophy.md), [Design-first planning](sections/design-first-planning.md), [Parameter planning](sections/parameter-planning.md), [Topic reference](sections/topic-reference.md) for matching type/style/technique, [Incremental build](sections/incremental-build.md). |
| Before creating or modifying Fusion features (not a parameter-only edit) | [Fusion API rules](sections/fusion-api-rules.md), [Standard helpers](sections/standard-helpers.md), [Component structure](sections/component-structure.md), [Construction planes](sections/construction-planes.md), [Naming](sections/naming.md). For existing geometry also use the additive route above. |
| Joinery or structural connections | [Design philosophy](sections/design-philosophy.md), [Joinery rules](sections/joinery-rules.md), [Topic reference](sections/topic-reference.md) for specific joint guides; repository `docs/joinery.md` and the exact joint guide; read `docs/joinery/grain-and-strength.md` before any mortise and tenon. |
| Angled/organic geometry, hardware, finish, replication or API error | [Topic reference](sections/topic-reference.md) to select the applicable repository docs, and the relevant feature-edit sections above when writing code. |
| Final/change validation | Follow the complete live-execution and verification sections below. Use [Parameter planning](sections/parameter-planning.md) and relevant technique references as needed to resolve failures. |

Multiple rows can apply: take their union. Do not read all reference files just
because one route applies. Search large topic docs by heading for the relevant
procedure; read any required prerequisites and warnings, not an arbitrary token
cutoff. Escalate to the full canonical guide on ambiguous or multi-stage work.

"""

CORE = ("mode", "live-execution", "verification")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def split_sections(text):
    """Return intro and ordered heading sections, ignoring fenced code."""
    intro = []
    chunks = {}
    current = intro
    fence = None
    for line in text.splitlines(keepends=True):
        marker = FENCE.match(line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                fence = None
        elif fence is None and line.startswith("## "):
            heading = line[3:].strip()
            if heading not in SECTIONS or heading in chunks:
                raise ValueError(f"Unexpected or repeated canonical heading: {heading}")
            current = chunks[heading] = []
        current.append(line)
    if fence is not None or tuple(chunks) != tuple(SECTIONS):
        raise ValueError("Canonical section layout changed; use the full guide until updated")
    return "".join(intro), {SECTIONS[h]: "".join(lines) for h, lines in chunks.items()}


def render(text):
    intro, sections = split_sections(text)
    if "<!-- SHOPPRENTICE_SCREENSHOT_MODE:" not in sections["live-execution"]:
        raise ValueError("Screenshot policy missing from live execution")
    core = ROUTING + "\n".join(sections[key] for key in CORE)
    return intro, sections, core


def generate(installed):
    text = (installed / "WOODWORKING.md").read_text(encoding="utf-8")
    _, sections, core = render(text)
    folder = installed / "sections"
    folder.mkdir(exist_ok=True)
    for slug, content in sections.items():
        (folder / f"{slug}.md").write_text(content, encoding="utf-8")
    (installed / "CORE.md").write_text(core, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installed", type=Path)
    args = parser.parse_args()
    generate(args.installed)
