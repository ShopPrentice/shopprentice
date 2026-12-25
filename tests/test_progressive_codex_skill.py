"""Offline verification of the optional Codex install and lossless routing."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "codex/woodworking/build_progressive.py"
spec = importlib.util.spec_from_file_location("build_progressive", GENERATOR)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ProgressiveGuideTests(unittest.TestCase):
    def setUp(self):
        self.full = (ROOT / "commands/woodworking.md").read_text()

    def test_lossless_canonical_sections(self):
        intro, sections, core = module.render(self.full)
        self.assertEqual(intro + "".join(sections.values()), self.full)
        for key in module.CORE:
            self.assertIn(sections[key], core)
        for key in sections.keys() - set(module.CORE):
            self.assertIn(f"sections/{key}.md", core)
        self.assertLess(len(core.encode()), len(self.full.encode()) / 3)

    def test_fenced_heading_is_not_a_section(self):
        body = self.full.replace("## Parameter Planning", "~~~python\n## Not a section\n~~~\n\n## Parameter Planning", 1)
        intro, sections = module.split_sections(body)
        self.assertEqual(intro + "".join(sections.values()), body)

    def test_unknown_section_fails_closed(self):
        with self.assertRaises(ValueError):
            module.render(self.full + "\n## New section\nMust not vanish.\n")

    def test_changed_heading_fails_closed(self):
        with self.assertRaises(ValueError):
            module.render(self.full.replace("## Parameter Planning", "## Other Planning"))

    def test_missing_screenshot_mode_fails_closed(self):
        with self.assertRaises(ValueError):
            module.render(self.full.replace("<!-- SHOPPRENTICE_SCREENSHOT_MODE:", "<!-- Missing:"))

    def test_installer_falls_back_on_unknown_canonical_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            repo, home = temp / "repo", temp / "home"
            repo.mkdir()
            home.mkdir()
            shutil.copy(ROOT / "install.sh", repo)
            shutil.copytree(ROOT / "commands", repo / "commands")
            shutil.copytree(ROOT / "codex", repo / "codex")
            with (repo / "commands/woodworking.md").open("a") as f:
                f.write("\n## New heading\nMust remain visible.\n")
            result = subprocess.run(
                ["bash", str(repo / "install.sh"), "--codex-progressive", "--no-mcp"],
                env={**os.environ, "HOME": str(home)}, cwd=repo,
                check=True, capture_output=True, text=True
            )
            installed = home / ".codex/skills/woodworking"
            self.assertIn("retaining full guide", result.stdout)
            self.assertNotIn("CORE.md", (installed / "SKILL.md").read_text())
            self.assertIn("Must remain visible.", (installed / "WOODWORKING.md").read_text())

    def test_installer_opt_in_and_revert_all_screenshot_modes(self):
        for mode in ("none", "every-step", "final-only"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                config = home / ".shopprentice/config.json"
                config.parent.mkdir()
                config.write_text(json.dumps({"screenshots": mode}))
                env = {**os.environ, "HOME": str(home)}
                def install(flag):
                    return subprocess.run(
                        ["bash", str(ROOT / "install.sh"), flag, "--no-mcp"],
                        env=env, cwd=ROOT, check=True, capture_output=True, text=True
                    ).stdout
                installed = home / ".codex/skills/woodworking"
                install("--codex")
                old_full = (installed / "WOODWORKING.md").read_text()
                old_skill = (installed / "SKILL.md").read_text()
                self.assertFalse((installed / "CORE.md").exists())
                self.assertNotIn("CORE.md", old_skill)
                install("--codex-progressive")
                core = (installed / "CORE.md").read_text()
                self.assertEqual((installed / "WOODWORKING.md").read_text(), old_full)
                self.assertIn("CORE.md", (installed / "SKILL.md").read_text())
                self.assertIn(f"SHOPPRENTICE_SCREENSHOT_MODE: {mode}", core)
                intro, sections = module.split_sections(old_full)
                rebuilt = intro
                for key, section in sections.items():
                    copied = (installed / "sections" / f"{key}.md").read_text()
                    self.assertEqual(copied, section)
                    rebuilt += copied
                self.assertEqual(rebuilt, old_full)
                for path in re.findall(r"\]\((sections/[^)]+)\)", core):
                    self.assertTrue((installed / path).is_file())
                self.assertEqual(json.loads(config.read_text()), {"screenshots": mode})
                self.assertTrue((home / ".codex/skills/woodworking-planner/SKILL.md").exists())
                install("--codex")
                self.assertFalse((installed / "CORE.md").exists())
                self.assertEqual((installed / "SKILL.md").read_text(), old_skill)
                self.assertEqual((installed / "WOODWORKING.md").read_text(), old_full)


if __name__ == "__main__":
    unittest.main()
