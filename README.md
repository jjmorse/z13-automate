# Z13 Automate

Windows automation and maintenance scripts for the **ASUS ROG Flow Z13 (GZ302EA)** — Ryzen AI Max+ 395, Radeon 8060S, Windows 11. The headline feature switches display **refresh rate and brightness by power source** (full speed on AC, battery-saving on DC); the rest are self-contained maintenance scripts collected here so one folder holds everything that keeps this machine tuned. The Linux scripts are in `linux/`; everything outside `linux/` is Windows-only.

## What it does

- **Display/power automation** — 180 Hz + 90% brightness on AC, 60 Hz + 40% on battery, applied automatically the moment you plug in or unplug. Refresh rate only changes when undocked (single display), so it never fights an external monitor. A tray app shows the current Hz and lets you pick presets by hand.
- **Windows Update control** — pause updates far past the 35-day UI cap, or fully disable/re-enable the update stack.
- **Claude Desktop config fixes** — repair the `claude_desktop_config.json` issues left by a Windows profile migration (stale paths, `npx` path-with-spaces, UTF-8 BOM corruption).
- **Speaker amp auto-fix** — restarts the Cirrus Logic speaker amp whenever it fails to come back from Modern Standby (silent speakers while Windows shows audio playing).
- **EmuDeck Cloud Sync fix** — after each ES-DE session, refresh EmuDeck's per-emulator cloud `.hash` files so the Steam Deck actually downloads saves made on this PC (EmuDeck for Windows never updates them).
- **Weekly document backup** — every Thursday 9:00 AM, snapshot the file set as `DocumentBackupSource` to the NAS as `<base name> YYYY.MM.DD<extension>` (previous Wednesday's date), only when it changed.
- **Linux Fn lock** — on Linux, makes Fn+Esc toggle the function row between media keys and F-keys on the folio keyboard (a systemd service). See `linux/z13-fnlock/README.md`.
- **Linux keyboard backlight restore** — on Linux with KDE Plasma on Wayland, turns the folio keyboard backlight back on after a resume from sleep or a lid open when it reads 0. See `linux/z13-kbd-backlight/README.md`.
- **Linux dock recovery** — on Linux, brings a Thunderbolt dock's USB controllers back after a long sleep and restores the monitor layout by monitor identity when connector names change after a replug (two systemd services). See `linux/z13-dock-recover/README.md`.
- **Linux power profile slider** — on Linux with TLP, brings back KDE's Power Mode slider (Performance, Balanced, Power Saver) in the Power & Battery popover by installing `tlp-pd` in place of `power-profiles-daemon`. See `linux/z13-power-profile/README.md`.
- **Linux game power profile** — on Linux with TLP and `tlp-pd`, switches KDE's power profile to Performance while chosen Steam games run on AC power, and back when the game exits or the charger is unplugged. See `linux/z13-game-profile/README.md`.
- **Linux idle sleep for Claude Desktop** — on Linux with KDE Plasma on Wayland, suspends after an hour without keyboard or mouse input, but only when Claude Desktop's keep-awake claims are the only thing blocking sleep. Its log must show nothing else. See `linux/z13-claude-idle-sleep/README.md`.
- **Linux on-screen keyboard** — on Linux with KDE Plasma on Wayland, runs Onboard (which has Tab, Ctrl and the arrow keys) and shows it only when the keyboard folio is detached and no other keyboard is connected. See `linux/z13-onscreen-keyboard/README.md`.
- **Linux swipe-up keyboard** — on Linux with KDE Plasma 6, a swipe up from the bottom edge of the touchscreen shows KWin's virtual keyboard. It is a user-level KWin script that needs no input-group access. See `linux/z13-swipe-keyboard/README.md`.
- **Linux tablet-mode panel** — on Linux with KDE Plasma 6, makes the laptop's panel taller for touch while the keyboard folio is detached and the laptop is the only screen, and puts the saved height back when either changes. See `linux/z13-tablet-panel/README.md`.
- **Linux battery watts widget** — on Linux with KDE Plasma 6, a panel widget that shows the battery's power flow in watts, `42 W` while charging and `-16 W` while draining. See `linux/z13-battery-watts/README.md`.
- **Linux headset auto-connect** — on Linux with BlueZ, connects a chosen Bluetooth headset at login, after resume and when the adapter powers on, so it joins without opening the Bluetooth menu. See `linux/z13-headset-autoconnect/README.md`.
- **Linux brightness profile sync** — on Linux with KDE Plasma 6, sets the built-in screen to the level of KDE's current power profile at login and after each wake, so a level left over from another profile does not stick. See `linux/z13-brightness-sync/README.md`.

## Quick start (display/power automation)

1. Clone or copy this folder anywhere stable (not a path that moves).
2. Edit `config.json` to taste (see below).
3. Run the installer **elevated** (registers the scheduled task + adds the tray app to startup):

```powershell
powershell -ExecutionPolicy Bypass -File .\Install.ps1
```

That's it — the tray app starts at logon, and the profile re-applies on every power-source change.

## config.json

```json
{
  "AutomationEnabled": true,
  "AC": { "Hz": 180, "Brightness": 90 },
  "DC": { "Hz": 60,  "Brightness": 40 },
  "Presets": [
    { "Name": "Full Power",      "Hz": 180, "Brightness": 90 },
    { "Name": "Battery Gaming",  "Hz": 60,  "Brightness": 40 },
    { "Name": "Battery Reading", "Hz": 60,  "Brightness": 25 },
    { "Name": "Max Endurance",   "Hz": 60,  "Brightness": 15 }
  ],
  "ManageBrightness": true,
  "DockMuteSpeakers": true,
  "DockDeviceMatch": "TS3 Plus",
  "SpeakerEndpointMatch": "Realtek"
}
```

- **AC / DC** — the refresh rate and brightness applied when on the charger vs on battery.
- **Presets** — named profiles the tray app exposes for manual switching.
- **ManageBrightness** — when `true`, the scripts set brightness too; set `false` to control refresh rate only and leave brightness alone.
- **DockMuteSpeakers** — when `true` (the default), the built-in speakers are muted while the Z13 is docked and unmuted on undock. Set `false` to turn this off.
- **DockDeviceMatch** — text that identifies the dock by its PnP device name. `TS3 Plus` matches "Thunderbolt 3(TM) Router, CalDigit. Inc. - TS3 Plus".
- **SpeakerEndpointMatch** — text that identifies the speaker endpoint to mute. `Realtek` matches "Speakers (Realtek(R) Audio)". If it matches zero or several playback devices, nothing is muted.

## Local settings

Some scripts need a value that belongs to this PC, such as a NAS folder. Those values go in `local-settings.json`, next to the scripts. The file is listed in `.gitignore`, so git ignores it. To set it up, copy `local-settings.example.json` to `local-settings.json` and replace the placeholder values, keeping the backslashes doubled as in the example.

- **DocumentBackupSource** — the full path of the file that `Backup-Document.ps1` copies, for example `C:\Users\user\Documents\Sheet.pdf`.
- **DocumentBackupDestination** — the folder that `Backup-Document.ps1` copies that file into.
- **CalibreMirrorDestination** — the folder that `Sync-CalibreLibrary.ps1` mirrors the local Calibre library to.

A script that needs a key stops and writes the fix to its log when the file or the key is missing or empty.

## Files

### Display / power automation
| File | Role |
|---|---|
| `Z13Display.psm1` | Shared module — display enumeration, refresh/brightness setters, profile logic. |
| `Apply-DisplayPower.ps1` | Applies the correct AC/DC profile; the action the scheduled task runs. |
| `Z13Tray.ps1` | System-tray app — shows current Hz, offers preset switching (single-instance), and is the primary trigger for automatic profile switching (reacts to power-source-change notifications, with a 5s timer as a fallback). |
| `Start-Z13Tray.vbs` | Launches the tray app windowless at logon. |
| `config.json` | All user-tunable settings (above). |
| `Install.ps1` | Registers the scheduled task and the startup shortcut. Run elevated. |

### Windows Update
| File | Role |
|---|---|
| `Set-WindowsUpdatePause.ps1` | Pause updates for years via the registry (past the 35-day UI cap). Preferred. |
| `Disable-WindowsUpdate.ps1` | Hard-disable the update services/tasks/policies. |
| `Enable-WindowsUpdate.ps1` | Restore Windows Update to defaults. |

### Claude Desktop config
| File | Role |
|---|---|
| `Fix-ClaudeConfig.ps1` | Fix stale user-files path **and** wrap `npx` MCP commands in `cmd /c`. |
| `Fix-ClaudeUserFilesPath.ps1` | Re-point `coworkUserFilesPath` after a profile rename. Needs `-OldProfile 'C:\Users\<old user name>\Claude'`. |
| `Restore-ClaudeConfig.ps1` | Restore config from a known-good backup. |
| `Restore-And-Lock-ClaudeConfig.ps1` | Restore, then lock the file read-only as a safety net. |

### Bluetooth
| File | Role |
|---|---|
| `Reset-Bluetooth.ps1` | Cycle the MediaTek Bluetooth adapter to recover a dropped BLE device (e.g. a Surface Slim Pen whose link won't reconnect after charging). Self-elevating; pair it with a desktop shortcut for one-click use. |

### Lighting
| File | Role |
|---|---|
| `Set-ArmouryLighting.ps1` | Stops and disables (or with `-Enable`, restores; `-Status`, reports) Armoury Crate's `LightingService`. That service re-applies its own Aura effect at start/wake and overrides G-Helper's static keyboard backlight. With it disabled G-Helper alone controls the lights (Armoury Crate's Aura page stops working; the rest of Armoury Crate is unaffected). Self-elevates for changes. An Armoury Crate/ASUS update may re-enable the service, so check `-Status` if the lights animate again. |

### Input
| File | Role |
|---|---|
| `ClaudeEnterFix.ahk` | AutoHotkey v2 script that remaps plain Enter to Ctrl+Enter while the Claude app is focused, working around the desktop app's tablet-mode "Enter = newline" bug (Shift+Enter still makes a newline). Requires AutoHotkey v2; add to startup to load at login. |

### Backups
| File | Role |
|---|---|
| `Backup-Document.ps1` | Copies the file named by `DocumentBackupSource` in `local-settings.json` to the folder `DocumentBackupDestination`, as `<base name> YYYY.MM.DD<extension>`, dated the most recent Wednesday before today, **only if** its SHA-256 differs from the newest `<base name> YYYY.MM.DD<extension>` already there (exact name match, so other documents' copies are ignored). Never overwrites; verifies the copy by hash; retries every 15 min for up to 8 h if the NAS is unreachable. `-DryRun` reports without copying. Log: `%LOCALAPPDATA%\DocumentBackup\backup.log`. |
| `Register-DocumentBackup.ps1` | Creates/updates the **Weekly Document Backup** scheduled task: Thursdays 09:00, runs as you (not elevated, so it has your NAS credentials), runs at next wake if the PC was off/asleep. No admin needed. |

### EmuDeck Cloud Sync
| File | Role |
|---|---|
| `Sync-EmuDeckHashes.ps1` | For each emulator folder under `D:\Emulation\saves` with saves changed since `-Since`: uploads it with EmuDeck's own rclone flags/excludes (keys never leave the PC), then writes and uploads a fresh `Emudeck/saves/<emu>/.hash`. The Deck skips its download when that file is unchanged, and EmuDeck on Windows only refreshes the top-level hash. Uses SHA-256 of `<total bytes>|<newest save mtime>` (EmuDeck's size-only hash misses same-size rewrites like an 8 KB Game Boy `.srm`). `-DryRun` lists only. Log: `%LOCALAPPDATA%\EmuDeckHashSync\sync.log`. |
| `Watch-ESDESessions.ps1` | Hidden background loop (10 s poll): when ES-DE has been closed for 15 s, runs `Sync-EmuDeckHashes.ps1` for that session. Kept outside EmuDeck because EmuDeck overwrites its launchers and resets its backend on every launch. |
| `Register-EmuDeckHashWatcher.ps1` | Creates the **EmuDeck Hash Sync Watcher** logon task (runs as you, no time limit, restarts if it dies) and starts it. No admin needed. |

### Audio
| File | Role |
|---|---|
| `Repair-SpeakerAmp.ps1` | Checks the Cirrus Logic speaker amp (`ACPI\CSC3551\1`). If it is in an error state (typically Code 10 / `0xC000009E` power failure after Modern Standby; not when deliberately disabled), runs `pnputil /restart-device` and re-checks. Logs each run to `C:\ProgramData\Z13Automate\speaker-amp.log` (last 500 lines). |
| `Register-SpeakerAmpAutofix.ps1` | Run **elevated**. Copies `Repair-SpeakerAmp.ps1` to `C:\ProgramData\Z13Automate` (only SYSTEM/Administrators can modify it, since the task runs as SYSTEM) and registers the **Speaker Amp Autofix** task: on Kernel-Power 507 (exiting Modern Standby; this Z13 never logs the classic resume events), logon, unlock, and every 30 minutes. Re-run it after editing `Repair-SpeakerAmp.ps1` so the protected copy updates. |
| `EqualizerAPO/` | Backup + docs for the per-device speaker EQ: Equalizer APO installed on the built-in Realtek speakers only, so the reddit-tuned Z13 speaker boost applies to the speakers automatically while headphones stay untouched (no manual switching). See `EqualizerAPO/README.md`. |

**Speakers while docked:** the tray app mutes the built-in Realtek speakers (Windows endpoint mute, so the volume level is unchanged) when the Z13 is docked to the CalDigit TS3 Plus, and unmutes them on undock only if it did the muting. It acts only when the dock state changes, so a manual unmute while docked sticks. Turn it off from the tray menu (Mute speakers when docked) or with `DockMuteSpeakers` in `config.json`. The state is kept in `%LOCALAPPDATA%\Z13Automate\dock-audio-state.json`.

## Linux

Everything above is Windows-only. The Linux scripts live under `linux/`, one folder per tool.

| Folder | Role |
|---|---|
| `linux/z13-fnlock/` | Fn+Esc Fn lock for the Z13 folio keyboard. The kernel receives the key but does not act on it for this keyboard, so a small systemd service sends the Fn lock command itself, starts in media-key mode, and reapplies the state after the keyboard is reattached or the laptop resumes. Install with `sudo bash linux/z13-fnlock/install.sh`. See its README. |
| `linux/z13-kbd-backlight/` | Turns the folio keyboard backlight back on after a resume from sleep or a lid open when PowerDevil reads it as 0. A user service listens to logind and checks PowerDevil twice after each event. Install with `bash linux/z13-kbd-backlight/install.sh`. See its README. |
| `linux/z13-dock-recover/` | Recovery for a Thunderbolt dock after sleep or a replug. One service revives dock USB controllers that fail to resume (the software equivalent of replugging the dock). The other identifies each monitor by its EDID and re-applies a saved layout, because the kernel can swap connector names and KDE then puts the wrong settings on the wrong monitor. Install with `sudo bash linux/z13-dock-recover/install.sh system` and `bash linux/z13-dock-recover/install.sh user`. See its README. |
| `linux/z13-power-profile/` | KDE's Power Mode slider for a TLP install. TLP conflicts with `power-profiles-daemon`, the service the slider talks to, so the popover has no profile switch. The installer swaps in `tlp-pd`, TLP's own version of that service, and turns off TLP's automatic switching, which hides the slider. On the Z13 this also moves the firmware off its default `quiet` profile when you choose Performance. Install with `sudo bash linux/z13-power-profile/install.sh system` and `bash linux/z13-power-profile/install.sh user`. See its README. |
| `linux/z13-game-profile/` | Holds KDE's Performance power profile while chosen Steam games run on AC power, and releases it when the game exits or the charger is unplugged. Built-in games are Total War: WARHAMMER III and Horizon Forbidden West; add more in `~/.config/z13-game-profile/games.conf`. Install with `bash linux/z13-game-profile/install.sh`. See its README. |
| `linux/z13-steam-metered/` | Blocks Steam's network traffic while the active network is metered, so Steam goes offline and comes back when the network is no longer metered. An nftables rule on Steam's cgroup, re-checked every minute and on connection changes. Install with `sudo bash linux/z13-steam-metered/install.sh`. See its README. |
| `linux/z13-claude-idle-sleep/` | Suspends the machine after an hour without keyboard or mouse input, but only when Claude Desktop's keep-awake claims are the only thing blocking sleep. Its log must show nothing else, and PowerDevil's own suspend is used. Install with `bash linux/z13-claude-idle-sleep/install.sh`. See its README. |
| `linux/z13-claude-mem-watch/` | Warns with a desktop notification when Claude Desktop's RAM plus swap use reaches 15 GiB, then again at each further 5 GiB step, so the app can be restarted before `systemd-oomd` kills it. A user timer runs the check every 5 minutes. Install with `bash linux/z13-claude-mem-watch/install.sh`. See its README. |
| `linux/z13-onscreen-keyboard/` | An on-screen keyboard that follows the keyboard folio. Plasma's own touch keyboard has no Tab, Ctrl or arrow keys, so this runs Onboard under XWayland and a small user service sets Onboard's auto-show from KWin's tablet-mode flag and from the USB and Bluetooth keyboards found in the udev database: it opens on text fields only when the folio is detached and no other keyboard is connected. Electron apps do not report their text fields to Onboard without an accessibility flag, which the README explains. Install with `bash linux/z13-onscreen-keyboard/install.sh`. See its README. |
| `linux/z13-swipe-keyboard/` | A KWin script that shows KWin's virtual keyboard when you swipe up from the bottom edge of the touchscreen. It is a user-level KWin script: no input-group access and no extra packages. It needs KWin's virtual keyboard enabled, for example Plasma Keyboard. Install with `bash linux/z13-swipe-keyboard/install.sh`. See its README. |
| `linux/z13-tablet-panel/` | Makes the laptop's Plasma panel taller for touch while the keyboard folio is detached and the laptop is the only screen. It restores the saved height when tablet mode ends or another screen is connected. Install with `bash linux/z13-tablet-panel/install.sh`. See its README. |
| `linux/z13-vkeyboard-follow/` | Keeps Plasma's own touch keyboard, Plasma Keyboard, hidden while the keyboard folio is attached and shows it for touch when the folio is detached. A small user service follows KWin's tablet-mode flag and sets KWin's virtual keyboard mode to match. Install with `bash linux/z13-vkeyboard-follow/install.sh`. See its README. |
| `linux/z13-battery-watts/` | A Plasma 6 panel widget that shows the battery's power flow in watts, positive while charging and negative while draining, read from BAT0 every 2 s. Install with `bash linux/z13-battery-watts/install.sh`, then add it to a panel yourself. See its README. |
| `linux/z13-headset-autoconnect/` | Connects a chosen Bluetooth headset at login, after resume and when the adapter powers on, so it joins without opening the Bluetooth menu. It tries up to three times per device, and does nothing while the adapter is off. Install with `bash linux/z13-headset-autoconnect/install.sh --device <MAC>`. See its README. |
| `linux/z13-brightness-sync/` | Sets the built-in screen to the level that KDE's current power profile asks for in `powerdevilrc`, at login and after each wake. It fixes a low level from one profile, such as 30% from LowBattery, that stays after the charger is plugged in and the laptop wakes. Install with `bash linux/z13-brightness-sync/install.sh`. See its README. |

## How the automation triggers

The tray app (`Z13Tray.ps1`) is the primary trigger: it subscribes to the OS-level `SystemEvents.PowerModeChanged` notification and launches `Apply-DisplayPower.ps1` the moment the power source changes, plus it re-checks the power source on its own 5-second status timer as a safety net in case that notification is ever missed. The scheduled task remains installed as a backup path — it fires on **Kernel-Power event 105** (power source changed) and **107** (resume from sleep), plus **at logon** — but it has been observed to get killed mid-run by Task Scheduler (`SCHED_S_TASK_TERMINATED`) before it finishes applying, which is why the tray no longer relies on it alone. Event 105 alone isn't enough for the scheduled task either: if the machine boots or wakes *already* on battery there's no change event, so the logon trigger and event 107 cover those cases. Applying the same profile twice is harmless (idempotent), so having both the tray and the scheduled task react to the same change is safe. Brightness writes use a short settle-delay to avoid a race where a write during the AC/DC transition gets attributed to the wrong power source.

## Notes and caveats

- **Windows PowerShell 5.1 gotcha:** never edit `claude_desktop_config.json` with `Set-Content -Encoding UTF8` — it writes a UTF-8 BOM that Node/Electron's `JSON.parse` rejects, silently wiping the config. Use `[System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))`.
- **Background tasks launch through `conhost.exe --headless`**, not `powershell -WindowStyle Hidden`. Task Scheduler can't start a process hidden, so with Windows Terminal as the default terminal the hidden PowerShell still opened a visible Terminal window at logon (and closing it killed the task). The **Display Power Profile**, **EmuDeck Hash Sync Watcher**, **Weekly Document Backup** and **Sync Calibre to NAS** tasks all use it; the SYSTEM speaker-amp task runs in session 0 and doesn't need to. Trade-off: stopping such a task (or hitting its time limit) ends only `conhost`, not the PowerShell it started, so `Watch-ESDESessions.ps1` takes a mutex to stay single-instance. To restart the watcher deliberately, stop its `powershell.exe` first. See `plans/006 - headless-task-launch.md`.
- Most scripts need an **elevated** PowerShell (task registration, service changes, registry writes under HKLM).
- `superseded/` holds earlier versions kept for reference; nothing there is used at runtime.
- Machine-specific: paths and device assumptions target this Z13. Review before running on other hardware.
