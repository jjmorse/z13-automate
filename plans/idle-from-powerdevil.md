# z13-claude-idle-sleep: take the idle timeout from PowerDevil

Branch: `idle-from-powerdevil` (from `main`). Files: `linux/z13-claude-idle-sleep/z13-claude-idle-sleep.py`, `linux/z13-claude-idle-sleep/test_z13_claude_idle_sleep.py`, `linux/z13-claude-idle-sleep/README.md`.

## Problem

The helper has a fixed 3600 s idle timeout. When the PowerDevil AC sleep timer is longer (for example 180 minutes), the helper suspends the machine earlier than the user set in System Settings.

## Change

- New function `read_powerdevil_timeout(path)` reads `~/.config/powerdevilrc` (respect `XDG_CONFIG_HOME`) with `configparser` (interpolation off, keys case-sensitive via `optionxform = str`). Section `[AC][SuspendAndShutdown]`. Returns:
  - `None` when `AutoSuspendAction` is present and not `1` (PowerDevil does not suspend on AC, so the helper must not either).
  - the integer `AutoSuspendIdleTimeoutSec` when present and at least 1.
  - `IDLE_SECONDS` (3600, kept as the fallback) when the file, section or key is missing or unreadable or invalid.
  - Never raises.
- Timeout source: `--idle-seconds` still overrides when given (default becomes `None` in argparse, meaning "use PowerDevil"). Otherwise use `read_powerdevil_timeout`.
- PowerDevil suspend off (`None`): log one line "PowerDevil does not suspend on AC; not suspending" and keep running without spawning swayidle. Check the setting again every poll; when it changes, exit with status 3 so systemd restarts the service (see below).
- Watching for changes: in the serve loop (each poll, so about every 60 s), when `--idle-seconds` was not given, re-read the PowerDevil value. If it differs from the one in use, log "PowerDevil sleep timeout changed from X to Y; restarting" and return exit status 3. The unit already has `Restart=on-failure`, so systemd starts it again with the new value. Keep `RestartPreventExitStatus=2` as is.
- Startup log line: "idle timeout: N s (from PowerDevil)" or "(from --idle-seconds)".
- `--explain` prints the timeout in use and where it came from.
- Inject the file reader / path through the existing deps pattern so tests never read the real file.

## Tests (hermetic: temp dirs, fake deps, no real powerdevilrc, swayidle or busctl)

- Parse: timeout present; `AutoSuspendAction=0` gives None; missing file, missing section, missing key, non-numeric and 0 give 3600; only the `[AC]` section is used, not `[Battery]`.
- `--idle-seconds` overrides PowerDevil.
- A changed value during serve returns status 3; an unchanged value keeps running; with `--idle-seconds` given, changes are ignored.
- Suspend off: swayidle is not spawned and nothing suspends.
- All existing tests keep passing.

Run: `python3 -I -m unittest discover -v -s linux/z13-claude-idle-sleep -p 'test_*.py'`.

## README

Replace "default 3600 seconds" with: the timeout follows the AC "Suspend session" timer in System Settings → Power Management (3600 s if it cannot be read), and the helper restarts itself within a minute when that setting changes. Update the options table default for `--idle-seconds` to "PowerDevil AC timer". One line per point, never hard-wrapped.
