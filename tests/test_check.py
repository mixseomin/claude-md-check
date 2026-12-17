"""Run: python3 -m unittest discover -s tests   (from the repo root)"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample-app"
sys.path.insert(0, str(ROOT))
import claude_md_check as cmc  # noqa: E402


def cli(*args):
    r = subprocess.run([sys.executable, str(ROOT / "claude_md_check.py"), *args],
                       capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


class Scan(unittest.TestCase):
    def test_sample_facts(self):
        f = cmc.scan(SAMPLE)
        self.assertEqual(f["package_managers"], ["npm"])
        self.assertIn("npm run test", f["commands"])
        self.assertIn("make seed", f["commands"])
        self.assertEqual(f["tests"], ["tests/index.test.ts"])

    def test_skips_vendor_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "node_modules" / "x").mkdir(parents=True)
            (Path(d) / "node_modules" / "x" / "a.js").write_text("1")
            (Path(d) / "app.py").write_text("print(1)")
            self.assertEqual(cmc.scan(Path(d))["languages"], {"Python": 1})

    def test_pyproject_scripts_without_toml_parser(self):
        text = '[project]\nname="x"\n[project.scripts]\nmytool = "pkg.cli:main"\n[tool.ruff]\nline-length=100\n'
        self.assertEqual(cmc.pyproject_scripts(text), {"mytool": "pkg.cli:main"})


class Check(unittest.TestCase):
    def test_stale_sample_has_exactly_three_errors(self):
        errors = sorted(m for l, _, m in cmc.check(SAMPLE) if l == "ERROR")
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("typecheck" in e for e in errors))
        self.assertTrue(any("db-reset" in e for e in errors))
        self.assertTrue(any("src/routes/" in e for e in errors))

    def test_fixed_file_has_no_errors(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "app"
            shutil.copytree(SAMPLE, repo)
            c = repo / "CLAUDE.md"
            c.write_text(c.read_text().replace("npm run typecheck", "npm run lint")
                         .replace("make db-reset", "make seed").replace("src/routes/", "src/api/"))
            self.assertFalse([r for r in cmc.check(repo) if r[0] == "ERROR"])

    def test_size_budget_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(cmc.check(Path(d))[0][0], "ERROR")
            (Path(d) / "CLAUDE.md").write_text("# x\n" + "- rule\n" * 450)
            self.assertTrue(any(l == "ERROR" and "lines" in m for l, _, m in cmc.check(Path(d))))

    def test_claude_and_agents_must_import(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "AGENTS.md").write_text("# rules\n")
            (Path(d) / "CLAUDE.md").write_text("# rules\n")
            self.assertTrue(any("@AGENTS.md" in m for _, _, m in cmc.check(Path(d))))
            (Path(d) / "CLAUDE.md").write_text("@AGENTS.md\n")
            self.assertFalse(any("@AGENTS.md" in m for _, _, m in cmc.check(Path(d))))


class Cli(unittest.TestCase):
    def test_exit_codes_and_json(self):
        code, out, _ = cli(str(SAMPLE))
        self.assertEqual(code, 1)
        self.assertIn("3 error(s)", out)
        code, out, _ = cli(str(SAMPLE), "--json")
        self.assertEqual(len([x for x in json.loads(out) if x["level"] == "ERROR"]), 3)
        code, _, err = cli("/definitely/not/here")
        self.assertEqual(code, 2)
        self.assertIn("not a directory", err)


if __name__ == "__main__":
    unittest.main()
