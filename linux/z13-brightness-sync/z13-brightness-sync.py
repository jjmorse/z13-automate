#!/usr/bin/env python3
"""Set the built-in screen's brightness to the current KDE PowerDevil profile's level at login and after each wake."""

import argparse
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import namedtuple

DEFAULT_CONFIG = "~/.config/powerdevilrc"
ATTEMPTS = 3
ATTEMPT_GAP_SECONDS = 5
QUERY_TIMEOUT_SECONDS = 5
SET_TIMEOUT_SECONDS = 5
SETTLE_SECONDS = 3
LOGIN_ARGV = ["gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1",
              "--object-path", "/org/freedesktop/login1"]
SLEEP_RE = re.compile(r"org\.freedesktop\.login1\.Manager\.PrepareForSleep \((true|false),\)")
POWERDEVIL = "org.kde.Solid.PowerManagement"
POWERDEVIL_PATH = "/org/kde/Solid/PowerManagement"
BRIGHTNESS = "org.kde.ScreenBrightness"
BRIGHTNESS_PATH = "/org/kde/ScreenBrightness"
DISPLAY_IFACE = "org.kde.ScreenBrightness.Display"
DISPLAY_NAME_RE = re.compile(r"[A-Za-z0-9_]+")
GROUP_RE = re.compile(r"\[([^\]]*)\]")
RESUME = "resume"
CLOSED = "closed"

Event = namedtuple("Event", "kind reason")
Display = namedtuple("Display", "path current maximum")
Deps = namedtuple("Deps", "bus sleep out start_monitor")


class MonitorError(Exception):
    """The gdbus monitor could not be started."""


def emit(msg):
    print(msg, flush=True)


def parse_kde_config(text):
    """Return {group: {key: value}}; a nested group such as [AC][Display] is the tuple ("AC", "Display")."""
    groups = {}
    current = ()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = tuple(GROUP_RE.findall(line))
            groups.setdefault(current, {})
            continue
        key, sep, value = line.partition("=")
        if sep:
            groups.setdefault(current, {})[key.strip()] = value.strip()
    return groups


def target_level(config, profile):
    """Return (percent, None) for the profile's own level, or (None, reason) when the file sets none."""
    group = config.get((profile, "Display"), {})
    if "UseProfileSpecificDisplayBrightness" not in group and "DisplayBrightness" not in group:
        return None, f"{profile} sets no profile-specific brightness"
    if group.get("UseProfileSpecificDisplayBrightness") != "true":
        return None, f"{profile} does not use its own brightness level"
    text = group.get("DisplayBrightness")
    if text is None:
        return None, f"{profile} sets no DisplayBrightness"
    if not re.fullmatch(r"\d{1,3}", text) or int(text) > 100:
        return None, f"{profile} DisplayBrightness {text!r} is not a percentage from 0 to 100"
    return int(text), None


def brightness_for(percent, maximum):
    """Return the raw brightness for a percentage, rounded to the nearest step and kept between 0 and the maximum."""
    return min(maximum, max(0, (percent * maximum + 50) // 100))


def reply_string(out):
    match = re.fullmatch(r's "([^"]*)"', out.strip())
    return match.group(1) if match else None


def reply_bool(out):
    return {"b true": True, "b false": False}.get(out.strip())


def reply_int(out):
    match = re.fullmatch(r"i (-?\d+)", out.strip())
    return int(match.group(1)) if match else None


def reply_strings(out):
    match = re.fullmatch(r'as (\d+)((?: "[^"]*")*)', out.strip())
    if match is None:
        return None
    names = re.findall(r'"([^"]*)"', match.group(2))
    return names if len(names) == int(match.group(1)) else None


def run_command(argv, timeout):
    """Run one command; return (exit code, stdout), with the exit code None when it timed out or could not start."""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return done.returncode, done.stdout


class Bus:
    """Thin wrapper over busctl --user; the runner is injected so tests never reach the session bus."""

    def __init__(self, runner=run_command):
        self.runner = runner

    def _run(self, args, timeout=QUERY_TIMEOUT_SECONDS):
        """Return the stdout of one busctl call, or None when it failed."""
        code, out = self.runner(["busctl", "--user", *args], timeout)
        return out if code == 0 else None

    def profile(self):
        """Return PowerDevil's current profile name, or None when PowerDevil does not answer."""
        out = self._run(["call", POWERDEVIL, POWERDEVIL_PATH, POWERDEVIL, "currentProfile"])
        return None if out is None else reply_string(out)

    def display_names(self):
        """Return the names of the displays ScreenBrightness knows, or None when it does not answer."""
        out = self._run(["get-property", BRIGHTNESS, BRIGHTNESS_PATH, BRIGHTNESS, "DisplaysDBusNames"])
        return None if out is None else reply_strings(out)

    def is_internal(self, path):
        out = self._run(["get-property", BRIGHTNESS, path, DISPLAY_IFACE, "IsInternal"])
        return None if out is None else reply_bool(out)

    def int_property(self, path, prop):
        out = self._run(["get-property", BRIGHTNESS, path, DISPLAY_IFACE, prop])
        return None if out is None else reply_int(out)

    def set_brightness(self, path, value):
        """Set one display's raw brightness; return True when busctl accepted the call."""
        out = self._run(["call", BRIGHTNESS, path, DISPLAY_IFACE, "SetBrightness", "iu", str(value), "0"],
                        SET_TIMEOUT_SECONDS)
        return out is not None


class Sync:
    """One brightness pass: read the profile and its level, then set the built-in display; the bus, sleep and output are injected."""

    def __init__(self, bus, config_path, sleep, out, settle=SETTLE_SECONDS):
        self.bus = bus
        self.config_path = config_path
        self.sleep = sleep
        self.out = out
        self.settle = settle

    def _retry(self, what, query):
        """Ask until the query answers, up to ATTEMPTS times; return None when nothing answers."""
        for attempt in range(1, ATTEMPTS + 1):
            value = query()
            if value is not None:
                return value
            if attempt < ATTEMPTS:
                self.out(f"{what} did not answer (attempt {attempt} of {ATTEMPTS}); "
                         f"retrying in {ATTEMPT_GAP_SECONDS} s")
                self.sleep(ATTEMPT_GAP_SECONDS)
        self.out(f"{what} did not answer after {ATTEMPTS} attempts")
        return None

    def _internal_display(self):
        """Return the built-in display as a Display, or None; external displays are never queried beyond IsInternal."""
        names = self._retry("ScreenBrightness", self.bus.display_names)
        if names is None:
            return None
        for name in names:
            if not DISPLAY_NAME_RE.fullmatch(name):
                continue
            path = f"{BRIGHTNESS_PATH}/{name}"
            if self.bus.is_internal(path) is not True:
                continue
            current = self.bus.int_property(path, "Brightness")
            maximum = self.bus.int_property(path, "MaxBrightness")
            if current is None or maximum is None or maximum <= 0:
                return None
            return Display(path, current, maximum)
        return None

    def run_pass(self, reason, settle, dry_run=False):
        self.out(f"pass: {reason}")
        if settle:
            self.out(f"waiting {self.settle} s for PowerDevil to settle")
            self.sleep(self.settle)
        profile = self._retry("PowerDevil", self.bus.profile)
        if profile is None:
            self.out("nothing changed")
            return
        try:
            with open(self.config_path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as err:
            self.out(f"cannot read {self.config_path}: {err.strerror}; nothing changed")
            return
        percent, why = target_level(parse_kde_config(text), profile)
        if percent is None:
            self.out(f"{why}; nothing changed")
            return
        display = self._internal_display()
        if display is None:
            self.out("no built-in display answered; nothing changed")
            return
        wanted = brightness_for(percent, display.maximum)
        if wanted == display.current:
            self.out(f"{profile}: built-in screen already at {percent}%")
            return
        if dry_run:
            self.out(f"{profile}: would set built-in screen to {percent}% "
                     f"({wanted} of {display.maximum}, now {display.current}); dry run, nothing changed")
            return
        if self.bus.set_brightness(display.path, wanted):
            self.out(f"{profile}: set built-in screen to {percent}% "
                     f"({wanted} of {display.maximum}, was {display.current})")
        else:
            self.out(f"{profile}: could not set built-in screen to {percent}%")


def event_from_line(line):
    """Return a RESUME event for a logind PrepareForSleep line with false, otherwise None."""
    match = SLEEP_RE.search(line)
    if match and match.group(1) == "false":
        return Event(RESUME, RESUME)
    return None


class SleepMonitor:
    """Reads one gdbus monitor process onto a queue; a final CLOSED event says the process ended."""

    def __init__(self, events):
        self.events = events
        self.process = None

    def start(self):
        self.process = subprocess.Popen(LOGIN_ARGV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            event = event_from_line(line)
            if event is not None:
                self.events.put(event)
        self.process.stdout.close()
        code = self.process.wait()
        self.events.put(Event(CLOSED, f"login1 monitor ended (exit {code})"))

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()


def start_monitor(events):
    """Start the logind monitor; raises MonitorError when gdbus is missing or cannot start."""
    if shutil.which("gdbus") is None:
        raise MonitorError("gdbus not found; it comes with glib2")
    monitor = SleepMonitor(events)
    try:
        monitor.start()
    except OSError as err:
        raise MonitorError(f"cannot start gdbus monitor: {err.strerror}") from None
    return monitor


def run_service(sync, events, out):
    """Run the login pass, then one settled pass for each resume; a closed monitor ends the service with status 1 so systemd restarts it."""
    sync.run_pass("login", settle=False)
    while True:
        event = events.get()
        if event.kind == CLOSED:
            out(f"{event.reason}; exiting so systemd can restart the service")
            return 1
        sync.run_pass(event.reason, settle=True)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Set the built-in screen's brightness to the current PowerDevil profile's level at login and after each wake.")
    parser.add_argument("--config", default=DEFAULT_CONFIG, metavar="PATH",
                        help="PowerDevil config file (default %(default)s)")
    parser.add_argument("--settle", type=int, default=SETTLE_SECONDS, metavar="SECONDS",
                        help="wait this long after a wake before setting the level (default %(default)s)")
    commands = parser.add_subparsers(dest="command", metavar="{watch,once}")
    commands.add_parser("watch", help="set the level at login and after each wake (default)")
    once = commands.add_parser("once", help="set the level once and exit")
    once.add_argument("--dry-run", action="store_true",
                      help="print what would change; reads only, never sets brightness, then exit")
    return parser


def default_deps():
    return Deps(Bus(), time.sleep, emit, start_monitor)


def main(argv=None, deps=None):
    deps = deps or default_deps()
    args = build_parser().parse_args(argv)
    path = os.path.expanduser(args.config)
    sync = Sync(deps.bus, path, deps.sleep, deps.out, args.settle)
    if args.command == "once":
        sync.run_pass("once", settle=False, dry_run=args.dry_run)
        return 0
    events = queue.Queue()
    try:
        monitor = deps.start_monitor(events)
    except MonitorError as err:
        deps.out(f"error: {err}")
        return 2
    try:
        return run_service(sync, events, deps.out)
    finally:
        monitor.stop()


if __name__ == "__main__":
    sys.exit(main())
