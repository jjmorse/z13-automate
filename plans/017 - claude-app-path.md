# z13-claude-idle-sleep: accept Claude Desktop's real install path

Branch: `claude-app-path` (from `main` at 823aeae). Files: `linux/z13-claude-idle-sleep/z13-claude-idle-sleep.py`, `linux/z13-claude-idle-sleep/test_z13_claude_idle_sleep.py`, and the README if it names the path.

## Problem

The helper only treats an inhibition as Claude's when its app is exactly `/usr/bin/claude-desktop`. Since the 2026-11-22 package update, `/usr/bin/claude-desktop` is a symlink to `/usr/lib/claude-desktop/claude-desktop`, and logind lists the inhibition under the real path. Every rotation claim is now read as a foreign blocker ("blocked by /usr/lib/claude-desktop/claude-desktop"), so the helper never suspends and the machine stayed awake all night.

## Change

- Replace the single `CLAUDE_APP` check with a set `CLAUDE_APPS` holding both `/usr/bin/claude-desktop` and `/usr/lib/claude-desktop/claude-desktop`. Keep `CLAUDE_APP` as the first entry if the tests rely on it.
- Use membership in `CLAUDE_APPS` in `decide()` and in the `evaluate()` check that currently uses `all(r.app == CLAUDE_APP ...)`.
- Tests: an inhibition from `/usr/lib/claude-desktop/claude-desktop` counts as Claude (decide reaches the Claude checks and can suspend); a mix of both paths counts as Claude; another app still blocks.
- Run: `python3 -I -m unittest discover -v -s linux/z13-claude-idle-sleep -p 'test_*.py'`.

## Install and verify

The owner runs the folder's `install.sh` (it restarts the service). Then `~/.local/bin/z13-claude-idle-sleep --explain` should no longer say "blocked by /usr/lib/claude-desktop/claude-desktop".
