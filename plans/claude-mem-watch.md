# z13-claude-mem-watch: warn before Claude Desktop runs the machine out of memory

Branch: `claude-mem-watch` (from `main`). New package `linux/z13-claude-mem-watch/`.

## Problem

Claude Desktop can grow for a day or more until `systemd-oomd` kills it (seen once: 41 GB of swap after about 27 hours). The kill loses open sessions without warning.

## Behaviour

- A user timer runs a one-shot check every 5 minutes (first run 5 minutes after login).
- The check finds every cgroup matching `app-com.anthropic.Claude-*.scope` under `/sys/fs/cgroup/user.slice/user-<uid>.slice/user@<uid>.service/app.slice/` and adds `memory.current` and `memory.swap.current` (a missing or unreadable swap file counts as 0).
- At or above the threshold (default 15 GiB, `--threshold-gib`), it sends a desktop notification with `notify-send` (urgency critical, app name "Claude memory"): the amount in GB, and advice to restart Claude Desktop soon to avoid an out-of-memory kill.
- No repeat spam: it warns once per scope per 5 GiB step (15, 20, 25 ...). State in `$XDG_STATE_HOME/z13-claude-mem-watch/state.json` (default `~/.local/state`), keyed by scope name; scopes that no longer exist are dropped. A failed state read or write never stops the warning.
- `--dry-run` prints what it would send; `--status` prints each Claude scope with RAM, swap and total.
- One log line per run only when it warns. Never raises; exit 0 unless arguments are invalid (2).

## Files

- `z13-claude-mem-watch.py` (standard library only), `z13-claude-mem-watch.service` (oneshot), `z13-claude-mem-watch.timer`, `install.sh` (`--uninstall`, same style as `z13-claude-idle-sleep/install.sh`: binary to `~/.local/bin/z13-claude-mem-watch`, units to `~/.config/systemd/user/`, enable the timer), `README.md`, `test_z13_claude_mem_watch.py`.
- The repo is public: no personal names, hostnames or paths beyond `~`.

## Tests (hermetic: temp cgroup root and state dir, fake notifier, never the real `/sys/fs/cgroup`, `notify-send` or systemd)

- Sums RAM and swap across scopes; missing swap file is 0; non-Claude scopes ignored.
- Below threshold: no notification. At threshold: one. Same step again: none. Next 5 GiB step: one more. New scope name: warns again. Gone scopes dropped from state.
- Corrupt state file: still warns, state rewritten.
- `--threshold-gib` and `--dry-run` work.

Run: `python3 -I -m unittest discover -v -s linux/z13-claude-mem-watch -p 'test_*.py'`.
