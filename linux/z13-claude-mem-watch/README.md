# z13-claude-mem-watch

This package warns you with a desktop notification when Claude Desktop's RAM plus swap use passes a threshold, so you can restart it before `systemd-oomd` kills it. Claude Desktop can grow for a day or more, and the kill loses open sessions without any warning. It is written for an ASUS ROG Flow Z13 (GZ302EA) running KDE Plasma on Wayland; other setups are untested.

## How it works

A user timer runs a one-shot check 5 minutes after login and then every 5 minutes.

Each check finds every cgroup under `/sys/fs/cgroup/user.slice/user-<uid>.slice/user@<uid>.service/app.slice/` whose name matches `app-com.anthropic.Claude-*.scope`. For each one it adds `memory.current` (RAM) and `memory.swap.current` (swap). A missing or unreadable swap file counts as 0. A scope whose `memory.current` cannot be read is skipped.

Each scope is checked on its own, because `systemd-oomd` also acts on one cgroup at a time.

When a scope reaches the threshold (15 GiB by default), the check sends one critical notification. Its title is the scope's figure, for example `Claude Desktop is using 15.0 GiB`, and its body is `RAM + swap. Restart Claude Desktop soon to avoid an out-of-memory kill.`

After that it warns again only at each further 5 GiB step (20, 25, and so on) for the same scope. It does not repeat a warning at a step it has already sent.

The state is kept in `$XDG_STATE_HOME/z13-claude-mem-watch/state.json`, or `~/.local/state/z13-claude-mem-watch/state.json` when `XDG_STATE_HOME` is unset. It maps each scope name to the highest step warned so far. A scope that no longer exists is removed from the state. When Claude Desktop restarts it gets a new scope name, so the warnings start again.

A run prints one log line only when it sends a warning. The line goes to the journal through the service.

The check never fails loudly. It exits 0 in every case except invalid arguments, which exit 2.

## Requirements

It needs Python 3 and `notify-send`, which comes from `libnotify`. Install it first if it is missing:

```bash
sudo pacman -S --needed libnotify
```

## Install

Preview the installer from the repository root. It changes nothing:

```bash
bash linux/z13-claude-mem-watch/install.sh --dry-run
```

Install, as your normal user. The installer refuses to run as root:

```bash
bash linux/z13-claude-mem-watch/install.sh
```

The installer copies the script to `~/.local/bin/z13-claude-mem-watch`, copies the service and timer to `~/.config/systemd/user/`, and enables the timer now and at login.

## Check it works

Print each Claude Desktop scope with its RAM, swap and total. This sends nothing and changes no state:

```bash
~/.local/bin/z13-claude-mem-watch --status
```

Show what a check would send at the current use, without sending it or changing state:

```bash
~/.local/bin/z13-claude-mem-watch --dry-run
```

Show the timer's next run, and the service's recent log lines:

```bash
systemctl --user list-timers z13-claude-mem-watch.timer
journalctl --user -u z13-claude-mem-watch.service -n 20
```

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--threshold-gib N` | 15 | Warn at N GiB of RAM plus swap for a scope; must be a positive number |
| `--dry-run` | off | Print what would be sent; send nothing and change no state |
| `--status` | off | Print each Claude Desktop scope with RAM, swap and total, then exit |

To change the threshold the timer uses, run `systemctl --user edit z13-claude-mem-watch.service` and add these lines, then save and close the editor:

```ini
[Service]
ExecStart=
ExecStart=%h/.local/bin/z13-claude-mem-watch --threshold-gib 20
```

## Uninstall

Run this from the repository root:

```bash
bash linux/z13-claude-mem-watch/install.sh --uninstall
```

The uninstall stops and disables the timer, and removes the script, the service and the timer. It keeps the state file. Delete `~/.local/state/z13-claude-mem-watch/` by hand if you want it gone.

## Known limits

- Each scope is measured against the same threshold on its own. The total across scopes is shown only by `--status`.
- Memory can fall back under the threshold without a restart. The warning state is kept until the scope disappears, so a later rise to a step already warned about does not warn again.
- If the state file cannot be written, the check still sends its warning, but the same warning repeats on each run until the file can be written.
- If `notify-send` fails, for example because there is no session bus, the step is not recorded, so the next run tries again.
- The check does not restart or change Claude Desktop.
