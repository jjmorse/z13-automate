# Bluetooth headset auto-connect

Goal: make Linux reach out to a chosen Bluetooth headset the way Windows and macOS do, so it connects without opening the Bluetooth menu. BlueZ only reconnects after a dropped link; otherwise it waits for the headset, and a multipoint headset only calls the last one or two hosts it used.

## Design

- Folder `linux/z13-headset-autoconnect/`, same layout and style as the other `linux/` tools (script, user unit, install.sh, README, tests).
- Config: `~/.config/z13-headset-autoconnect.conf` with `DEVICE=<MAC>` (one or more, space separated). `install.sh --device <MAC>` writes it; without it the installer lists paired audio devices (`bluetoothctl devices Paired` + `info` Icon `audio-*`) and asks the user to rerun with one. No MAC in the repo.
- Long-running user service `z13-headset-autoconnect.service` (Python 3 stdlib only, or bash with `gdbus monitor`; pick the simpler that stays reliable): one connect pass at start (login), then one pass on each of:
  - resume: logind `PrepareForSleep(false)` on the system bus;
  - adapter powered on: BlueZ `org.bluez.Adapter1` `Powered` changing to true.
- A connect pass, per device: skip if `Connected: yes`; skip if the adapter is off; otherwise `bluetoothctl connect <MAC>` up to 3 times, 5 s apart, each with a 10 s timeout; stop at the first success. Log each outcome to the journal. Never run two passes at once; events that arrive during a pass trigger one follow-up pass after it.
- Wait about 5 s after resume or adapter power-on before the first try so the adapter settles.
- `--once` (one pass and exit), `--status` (config, adapter state, each device's Connected/Trusted), `--dry-run` (print what it would do).
- Tests: hermetic, fake `bluetoothctl` and fake event source; no real Bluetooth calls.
- README (never hard-wrap prose): why, install, choose device, check, undo. Row in the top-level README table.
