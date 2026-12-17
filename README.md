# claude-md-check

Find the lies in your `CLAUDE.md` and `AGENTS.md` before your coding agent reads them.

Your context file says `npm run typecheck`. That script was renamed two months ago. The agent runs it anyway, gets an error, and starts "fixing" something that was never broken. This tool catches that kind of drift in under a second.

One Python file, standard library only, Python 3.9 or newer. No install, no dependencies.

## What it checks

- **Scripts that don't exist.** `npm run x`, `pnpm x`, `yarn x`, `bun run x` named in the file but missing from `package.json`.
- **Make targets that don't exist.** `make db-reset` when the Makefile has no `db-reset`.
- **Dead paths.** Any backticked path like `src/routes/` that isn't in the repo anymore.
- **Size.** Warning over 200 lines, error over 400. Long context files bury the rules that matter.
- **Leftover `TODO(ctx)` lines.**
- **Two files drifting apart.** Both `CLAUDE.md` and `AGENTS.md` exist and neither imports the other (`@AGENTS.md`).
- **Commands the file never mentions.** The repo has `npm run test` or `make lint` but the context file never tells the agent about it.

Exit code is `1` when there are errors, so it works as a CI or pre-commit gate.

## Try it

```
git clone https://github.com/mixseomin/claude-md-check
cd claude-md-check
python3 claude_md_check.py examples/sample-app
```

The sample repo ships with a stale `CLAUDE.md` with three planted mistakes. You should see:

```
ERROR CLAUDE.md:8: `npm run typecheck`: no script 'typecheck' in package.json
ERROR CLAUDE.md:9: `make db-reset`: no target 'db-reset' in Makefile
ERROR CLAUDE.md:13: `src/routes/`: path does not exist
WARN  CLAUDE.md: repo has `npm run build` but the context file never mentions it
WARN  CLAUDE.md: repo has `npm run test` but the context file never mentions it
WARN  CLAUDE.md: repo has `npm run lint` but the context file never mentions it
3 error(s), 3 warning(s)
```

Then point it at your own project:

```
python3 claude_md_check.py /path/to/your/repo
python3 claude_md_check.py /path/to/your/repo --json
```

`python3 claude_md_check.py scan /path/to/repo` prints the facts it found (scripts, make targets, test files, CI files, `.env.example` names) as JSON.

## Limits

- It reads `package.json` scripts and Makefile targets. Other task runners (just, Taskfile, Poetry scripts in commands) aren't checked for missing names yet.
- Paths are only checked when they're in backticks.
- It tells you what's wrong. It doesn't rewrite the file.

## Want the rest?

This repo is the free checker from the [Project Context Kit](https://codecratekits.itch.io/project-context-kit). The kit adds:

- `init`, which drafts `CLAUDE.md` / `AGENTS.md` from what's really in the repo and never overwrites your file.
- Four Claude Code hooks that carry git state, your last requests and edited files through new sessions and compaction.
- An installer that keeps your other hooks.

There's a write-up of how the hooks work here: [Claude Code keeps forgetting your project](https://codecrate.substack.com/p/claude-code-keeps-forgetting-your).

## Tests

```
python3 -m unittest discover -s tests
```

## License

MIT
