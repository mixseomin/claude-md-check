#!/usr/bin/env python3
"""claude-md-check: find the lies in CLAUDE.md / AGENTS.md before your coding agent reads them.
Standard library only, Python 3.9+.

  python3 claude_md_check.py [repo]           drift check: commands, paths, size, leftover TODOs
  python3 claude_md_check.py [repo] --json    same, as JSON
  python3 claude_md_check.py scan [repo]      facts found in the repo, as JSON

Exit codes: 0 ok, 1 errors found by check, 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".next",
             ".nuxt", "target", ".tox", ".mypy_cache", ".pytest_cache", "coverage", ".idea", ".vscode",
             "vendor", ".turbo", ".cache"}
CONTEXT_FILES = ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md")
TODO_MARK = "TODO(ctx)"
# Rough budget: CLAUDE.md is loaded into every session, so every line costs context.
WARN_LINES, ERROR_LINES = 200, 400

LANG_BY_EXT = {".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
               ".jsx": "JavaScript", ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".java": "Java",
               ".kt": "Kotlin", ".cs": "C#", ".php": "PHP", ".swift": "Swift", ".sql": "SQL"}


# ---------------------------------------------------------------- scan

def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def make_targets(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)", line)
        if m and not m.group(1).startswith("."):
            out.append(m.group(1))
    return sorted(set(out))


def pyproject_scripts(text: str) -> dict:
    """[project.scripts] and [tool.poetry.scripts] names, without a TOML parser (3.9 has none)."""
    out, cur = {}, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            cur = s.strip("[]").strip()
            continue
        if cur in ("project.scripts", "tool.poetry.scripts"):
            m = re.match(r'^"?([A-Za-z0-9_.-]+)"?\s*=\s*"([^"]+)"', s)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def walk(repo: Path, max_files: int = 20000):
    n = 0
    for p in repo.rglob("*"):
        rel = p.relative_to(repo)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        n += 1
        if n > max_files:
            break
        yield p, rel


def scan(repo: Path) -> dict:
    if not repo.is_dir():
        raise ValueError(f"{repo}: not a directory")
    facts: dict = {"repo": repo.name, "languages": {}, "package_managers": [], "commands": {},
                   "top_dirs": [], "entry_points": [], "tests": [], "ci": [], "config": [],
                   "env_example": [], "context_files": []}
    langs: dict = {}
    for p, rel in walk(repo):
        if p.is_file():
            lang = LANG_BY_EXT.get(p.suffix.lower())
            if lang:
                langs[lang] = langs.get(lang, 0) + 1
            name = p.name
            if len(rel.parts) <= 3 and re.match(r"^(test_.*\.py|.*_test\.(py|go)|.*\.(test|spec)\.[jt]sx?)$", name):
                facts["tests"].append(str(rel))
    facts["languages"] = dict(sorted(langs.items(), key=lambda kv: -kv[1]))
    facts["tests"] = sorted(facts["tests"])[:15]

    for d in sorted(repo.iterdir()):
        if d.is_dir() and d.name not in SKIP_DIRS and not d.name.startswith("."):
            facts["top_dirs"].append(d.name)

    pkg = _read_json(repo / "package.json")
    if isinstance(pkg, dict):
        pm = "pnpm" if (repo / "pnpm-lock.yaml").exists() else "yarn" if (repo / "yarn.lock").exists() \
            else "bun" if (repo / "bun.lockb").exists() else "npm"
        facts["package_managers"].append(pm)
        run = "npm run" if pm == "npm" else pm + (" run" if pm == "bun" else "")
        for k, v in (pkg.get("scripts") or {}).items():
            facts["commands"][f"{run} {k}"] = v
        for k in ("main", "module", "bin"):
            v = pkg.get(k)
            if isinstance(v, str):
                facts["entry_points"].append(v)
            elif isinstance(v, dict):
                facts["entry_points"] += [str(x) for x in v.values()]
    if (repo / "Makefile").exists():
        for t in make_targets((repo / "Makefile").read_text(encoding="utf-8", errors="replace")):
            facts["commands"][f"make {t}"] = "(Makefile target)"
    py = repo / "pyproject.toml"
    if py.exists():
        text = py.read_text(encoding="utf-8", errors="replace")
        facts["package_managers"].append("uv" if (repo / "uv.lock").exists() else
                                         "poetry" if "[tool.poetry]" in text else "pip")
        for k, v in pyproject_scripts(text).items():
            facts["commands"][k] = v
            facts["entry_points"].append(v)
        if "pytest" in text or facts["tests"]:
            facts["commands"].setdefault("python -m pytest", "(tests)")
    elif (repo / "requirements.txt").exists():
        facts["package_managers"].append("pip")
    if (repo / "go.mod").exists():
        facts["package_managers"].append("go")
        facts["commands"].setdefault("go test ./...", "(tests)")
    if (repo / "Cargo.toml").exists():
        facts["package_managers"].append("cargo")
        facts["commands"].setdefault("cargo test", "(tests)")
    for cand in ("main.py", "app.py", "manage.py", "src/main.py", "src/index.ts", "src/main.ts",
                 "index.js", "src/index.js", "cmd", "main.go", "src/main.rs", "server.py"):
        if (repo / cand).exists():
            facts["entry_points"].append(cand)
    facts["entry_points"] = sorted(set(facts["entry_points"]))

    wf = repo / ".github" / "workflows"
    if wf.is_dir():
        facts["ci"] = sorted(str(p.relative_to(repo)) for p in wf.glob("*.y*ml"))
    for cand in (".gitlab-ci.yml", ".circleci/config.yml", "Jenkinsfile"):
        if (repo / cand).exists():
            facts["ci"].append(cand)
    for cand in (".eslintrc", ".eslintrc.json", ".eslintrc.js", "eslint.config.js", "eslint.config.mjs",
                 ".prettierrc", "prettier.config.js", "ruff.toml", ".ruff.toml", "setup.cfg", "tox.ini",
                 ".editorconfig", "tsconfig.json", "biome.json", ".pre-commit-config.yaml", "Dockerfile",
                 "docker-compose.yml", "compose.yaml"):
        if (repo / cand).exists():
            facts["config"].append(cand)
    for cand in (".env.example", ".env.sample", ".env.template"):
        f = repo / cand
        if f.exists():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=", line)
                if m:
                    facts["env_example"].append(m.group(1))
    facts["context_files"] = [c for c in CONTEXT_FILES if (repo / c).exists()]
    return facts


# ---------------------------------------------------------------- check

CMD_RE = re.compile(r"`([^`\n]{2,200})`")


def check(repo: Path) -> list[tuple[str, str, str]]:
    """Return (level, file, message). level is ERROR or WARN."""
    facts = scan(repo)
    out = []
    files = [repo / c for c in CONTEXT_FILES if (repo / c).exists()]
    if not files:
        return [("ERROR", "-", "no CLAUDE.md or AGENTS.md found")]
    pkg = _read_json(repo / "package.json") or {}
    scripts = set((pkg.get("scripts") or {}) if isinstance(pkg, dict) else {})
    make = set(make_targets((repo / "Makefile").read_text(encoding="utf-8", errors="replace"))) \
        if (repo / "Makefile").exists() else set()
    for f in files:
        rel = str(f.relative_to(repo))
        text = f.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        if len(lines) > ERROR_LINES:
            out.append(("ERROR", rel, f"{len(lines)} lines; over {ERROR_LINES} the important rules get lost, split it"))
        elif len(lines) > WARN_LINES:
            out.append(("WARN", rel, f"{len(lines)} lines; aim for under {WARN_LINES}"))
        todos = sum(1 for l in lines if TODO_MARK in l)
        if todos:
            out.append(("WARN", rel, f"{todos} {TODO_MARK} line(s) still to fill in"))
        in_fence = False
        for i, line in enumerate(lines, 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            for raw in ([line.strip()] if in_fence else CMD_RE.findall(line)):
                tok = raw.strip()
                m = re.match(r"^(npm run|pnpm|yarn|bun run)\s+([A-Za-z0-9:_.-]+)", tok)
                if m and pkg and m.group(2) not in scripts and m.group(2) not in {"install", "add", "dlx", "exec", "test"}:
                    out.append(("ERROR", f"{rel}:{i}", f"`{tok}`: no script '{m.group(2)}' in package.json"))
                    continue
                m = re.match(r"^make\s+([A-Za-z0-9_.-]+)", tok)
                if m and m.group(1) not in make:
                    out.append(("ERROR", f"{rel}:{i}", f"`{tok}`: no target '{m.group(1)}' in Makefile"))
                    continue
                if in_fence:
                    continue
                # A path-looking token: has a slash or a known file extension, no spaces, not a URL.
                if " " not in tok and "://" not in tok and not tok.startswith(("$", "-", "@", "~")) and \
                        ("/" in tok or re.search(r"\.(py|ts|tsx|js|mjs|json|md|toml|ya?ml|sql|go|rs|sh)$", tok)):
                    path = tok.rstrip("/").split(":")[0]
                    if any(ch in path for ch in "*<>{}|") or path in ("", "."):
                        continue
                    if not (repo / path).exists():
                        out.append(("ERROR", f"{rel}:{i}", f"`{tok}`: path does not exist"))
    names = [str(f.relative_to(repo)) for f in files]
    if "CLAUDE.md" in names and "AGENTS.md" in names:
        c = (repo / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
        if "@AGENTS.md" not in c:
            out.append(("WARN", "CLAUDE.md", "both CLAUDE.md and AGENTS.md exist; import one from the other "
                                             "(`@AGENTS.md`) so they cannot drift apart"))
    missing = [cmd for cmd in facts["commands"] if cmd.split()[-1] in ("test", "lint", "build", "typecheck")
               and not any(cmd in f.read_text(encoding="utf-8", errors="replace") for f in files)]
    for cmd in missing[:5]:
        out.append(("WARN", names[0], f"repo has `{cmd}` but the context file never mentions it"))
    return out


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "scan":
        repo = Path(argv[1] if len(argv) > 1 else ".").resolve()
        print(json.dumps(scan(repo), indent=2))
        return 0
    ap = argparse.ArgumentParser(prog="claude-md-check", description=__doc__.split("\n")[0])
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    if not repo.is_dir():
        print(f"error: {repo} is not a directory", file=sys.stderr)
        return 2
    res = check(repo)
    if a.json:
        print(json.dumps([{"level": l, "where": w, "message": m} for l, w, m in res], indent=2))
    else:
        for l, w, m in res:
            print(f"{l:5} {w}: {m}")
        e = sum(1 for r in res if r[0] == "ERROR")
        print(f"{e} error(s), {len(res) - e} warning(s)")
    return 1 if any(r[0] == "ERROR" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
