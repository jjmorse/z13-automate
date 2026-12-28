# 022 - Brightness profile sync

## Problem

KDE PowerDevil sets the built-in screen's brightness only when its power profile changes (AC, Battery, LowBattery). After a login or a wake from sleep, the screen keeps whatever level it had, so a level from another profile can stick: on 2026-12-08 the battery dropped below 10%, the LowBattery profile set 30%, and the screen stayed at 30% after the charger was plugged in and the machine slept and woke.

## Decision (owner, 2026-12-09)

- Per-profile levels in `~/.config/powerdevilrc` (set by hand, not by this tool): `[AC][Display]` and `[Battery][Display]` have `UseProfileSpecificDisplayBrightness=true` with `DisplayBrightness=100` and `40`. LowBattery keeps KDE's default.
- New: after login and after every wake, set the built-in screen to the current profile's level.

## Design

`linux/z13-brightness-sync/`, modelled on `linux/z13-headset-autoconnect/` (Python stdlib, user service, `gdbus monitor` for logind `PrepareForSleep`).

- Script `z13-brightness-sync.py`:
  - `once`: read the current profile from PowerDevil (`org.kde.Solid.PowerManagement` `/org/kde/Solid/PowerManagement` `currentProfile`, returns `AC`, `Battery` or `LowBattery`), read that profile's `[<profile>][Display]` `UseProfileSpecificDisplayBrightness` and `DisplayBrightness` from `powerdevilrc` (parse the file as text with configparser-like handling of KDE nested groups `[AC][Display]`; or `kreadconfig6`). If the profile does not set a level, do nothing and log it. For `LowBattery` with no explicit keys in the file, do nothing (do not guess KDE's default).
  - Find the internal display under `org.kde.ScreenBrightness` (`/org/kde/ScreenBrightness` property `DisplaysDBusNames`, each `/org/kde/ScreenBrightness/<name>` has `IsInternal`, `Brightness`, `MaxBrightness`), compute `round(level/100 * MaxBrightness)`, and if it differs from `Brightness`, call its `SetBrightness(i, u)` method (flags 0; check the introspection for the exact signature). External monitors are never touched.
  - `watch` (service mode): run `once` at start (login), then after each `PrepareForSleep` false signal from logind, wait a few seconds for PowerDevil and the display to settle (configurable, default 3 s), then run `once`. Retry a few times if PowerDevil or ScreenBrightness is not on the bus yet.
  - One log line per action.
- User service `z13-brightness-sync.service`, wanted by `graphical-session.target`, same pattern as the headset service.
- `install.sh` with `--dry-run` and `--uninstall`, no root.
- Hermetic tests with stubbed D-Bus calls (inject a command runner), a temp `powerdevilrc`, and fake signal input; never change the real brightness.
- README; add to the linux tools list in the repo README if there is one.
- Public repo: no names, hostnames, MACs, emails or personal paths.

## Test plan

1. Tests pass.
2. Install, check the service is active and the log shows the login pass.
3. Set brightness by hand to 50% on AC, sleep and wake: it returns to 100%.
