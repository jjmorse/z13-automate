#!/usr/bin/env python3
"""Connect the chosen Bluetooth headset at login, after resume, and when the Bluetooth adapter powers on."""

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

DEFAULT_CONFIG = "~/.config/z13-headset-autoconnect.conf"
ATTEMPTS = 3
ATTEMPT_GAP_SECONDS = 5
CONNECT_TIMEOUT_SECONDS = 10
QUERY_TIMEOUT_SECONDS = 5
SETTLE_SECONDS = 5
LOGIN_SOURCE = "login1"
BLUEZ_SOURCE = "bluez"
LOGIN_ARGV = ["gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1",
              "--object-path", "/org/freedesktop/login1"]
BLUEZ_ARGV = ["gdbus", "monitor", "--system", "--dest", "org.bluez"]
MAC_RE = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
SLEEP_RE = re.compile(r"org\.freedesktop\.login1\.Manager\.PrepareForSleep \((true|false),\)")
POWERED_RE = re.compile(
    r"org\.freedesktop\.DBus\.Properties\.PropertiesChanged \('org\.bluez\.Adapter1', \{[^}]*'Powered': <true>")
RESUME = "resume"
ADAPTER_ON = "adapter on"
CLOSED = "closed"
ADAPTER_TEXT = {True: "on", False: "off", None: "unknown"}

Event = namedtuple("Event", "kind reason")
Deps = namedtuple("Deps", "bluetooth sleep out start_monitors")


class ConfigError(Exception):
    """The config file is missing, unreadable, or names no valid device."""


class MonitorError(Exception):
    """A gdbus monitor could not be started."""


def emit(msg):
    print(msg, flush=True)


def parse_config(text):
    """Return (devices, messages) for the config text; devices are upper-case addresses in file order."""
    devices = []
    messages = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key.strip() != "DEVICE":
            messages.append(f"ignored config line {number}: {line}")
            continue
        for token in value.split():
            if not MAC_RE.fullmatch(token):
                messages.append(f"ignored invalid address {token!r} on config line {number}")
                continue
            mac = token.upper()
            if mac not in devices:
                devices.append(mac)
    return devices, messages


def load_config(path):
    """Return (devices, messages); raises ConfigError when the file is missing, unreadable or lists no device."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except OSError as err:
        raise ConfigError(f"cannot read {path}: {err.strerror}") from None
    devices, messages = parse_config(text)
    if not devices:
        raise ConfigError(f"no valid DEVICE= line in {path}")
    return devices, messages


def run_command(argv, timeout):
    """Run one command; return (exit code, stdout), with the exit code None when it timed out or could not start."""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return done.returncode, done.stdout


def fields_of(text):
    """Return {key: value} from the indented 'Key: value' lines; unindented lines such as the header are skipped."""
    fields = {}
    for line in text.splitlines():
        if not line[:1].isspace():
            continue
        key, sep, value = line.strip().partition(":")
        if sep and key not in fields:
            fields[key] = value.strip()
    return fields


def describe_exit(code):
    return "timed out or could not run" if code is None else f"bluetoothctl exit {code}"


class Bluetooth:
    """A thin wrapper over bluetoothctl; the runner is injected so tests never touch Bluetooth."""

    def __init__(self, runner=run_command):
        self.runner = runner

    def _run(self, args, timeout):
        return self.runner(["bluetoothctl", *args], timeout)

    def adapter_powered(self):
        """Return the default adapter's Powered flag as True or False, or None when it cannot be read."""
        code, out = self._run(["show"], QUERY_TIMEOUT_SECONDS)
        if code != 0:
            return None
        return {"yes": True, "no": False}.get(fields_of(out).get("Powered"))

    def device(self, mac):
        """Return the device's fields, or None when BlueZ does not know the address."""
        code, out = self._run(["info", mac], QUERY_TIMEOUT_SECONDS)
        names = [line.split()[1] for line in out.splitlines() if line.startswith("Device ") and len(line.split()) > 1]
        if code != 0 or not names or names[0].upper() != mac:
            return None
        return fields_of(out)

    def connect(self, mac):
        """Ask BlueZ to connect and return the exit code; success is judged by is_connected, not by this code."""
        code, _ = self._run(["connect", mac], CONNECT_TIMEOUT_SECONDS)
        return code

    def is_connected(self, mac):
        info = self.device(mac)
        return info is not None and info.get("Connected") == "yes"


class Headset:
    """One connect pass over the configured devices; the sleep and output functions are injected."""

    def __init__(self, devices, bluetooth, sleep, out):
        self.devices = devices
        self.bluetooth = bluetooth
        self.sleep = sleep
        self.out = out

    def run_pass(self, reason, settle, dry_run=False):
        self.out(f"pass: {reason}")
        if settle:
            self.out(f"waiting {SETTLE_SECONDS} s for the adapter to settle")
            self.sleep(SETTLE_SECONDS)
        powered = self.bluetooth.adapter_powered()
        if powered is None:
            self.out("adapter state unknown; skipping this pass")
            return
        if not powered:
            self.out("adapter is off; skipping this pass")
            return
        for mac in self.devices:
            self._device(mac, dry_run)

    def _device(self, mac, dry_run):
        info = self.bluetooth.device(mac)
        if info is None:
            self.out(f"{mac}: not known to BlueZ; skipped")
            return
        if info.get("Connected") == "yes":
            self.out(f"{mac}: already connected")
            return
        if dry_run:
            self.out(f"{mac}: would connect, up to {ATTEMPTS} tries {ATTEMPT_GAP_SECONDS} s apart, "
                     f"stopping at the first success")
            return
        for attempt in range(1, ATTEMPTS + 1):
            code = self.bluetooth.connect(mac)
            if self.bluetooth.is_connected(mac):
                self.out(f"{mac}: connected on attempt {attempt} of {ATTEMPTS}")
                return
            self.out(f"{mac}: attempt {attempt} of {ATTEMPTS} failed ({describe_exit(code)})")
            if attempt < ATTEMPTS:
                self.sleep(ATTEMPT_GAP_SECONDS)
        self.out(f"{mac}: not connected after {ATTEMPTS} attempts")


def run_status(devices, config_path, bluetooth, out):
    """Print the config, the adapter state and each device's Connected and Trusted flags; never connects."""
    out(f"config: {config_path}")
    out(f"adapter: {ADAPTER_TEXT[bluetooth.adapter_powered()]}")
    out("devices:")
    for mac in devices:
        info = bluetooth.device(mac)
        if info is None:
            out(f"  {mac}: not known to BlueZ")
        else:
            out(f"  {mac} {info.get('Name', '?')}: Connected {info.get('Connected', '?')}, "
                f"Trusted {info.get('Trusted', '?')}")
    return 0


def event_from_line(source, line):
    """Return the Event a gdbus monitor line stands for, or None: a resume, or the adapter powering on."""
    if source == LOGIN_SOURCE:
        match = SLEEP_RE.search(line)
        if match and match.group(1) == "false":
            return Event(RESUME, RESUME)
    elif source == BLUEZ_SOURCE and POWERED_RE.search(line):
        return Event(ADAPTER_ON, ADAPTER_ON)
    return None


class GdbusMonitor:
    """Reads one gdbus monitor process onto a queue; a final CLOSED event says the process ended."""

    def __init__(self, source, argv, events):
        self.source = source
        self.argv = argv
        self.events = events
        self.process = None

    def start(self):
        self.process = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            event = event_from_line(self.source, line)
            if event is not None:
                self.events.put(event)
        self.process.stdout.close()
        code = self.process.wait()
        self.events.put(Event(CLOSED, f"{self.source} monitor ended (exit {code})"))

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()


def start_monitors(events):
    """Start the login and BlueZ monitors; raises MonitorError, after stopping any already started, when that fails."""
    if shutil.which("gdbus") is None:
        raise MonitorError("gdbus not found; it comes with glib2")
    monitors = [GdbusMonitor(LOGIN_SOURCE, LOGIN_ARGV, events), GdbusMonitor(BLUEZ_SOURCE, BLUEZ_ARGV, events)]
    started = []
    try:
        for monitor in monitors:
            monitor.start()
            started.append(monitor)
    except OSError as err:
        for monitor in started:
            monitor.stop()
        raise MonitorError(f"cannot start gdbus monitor: {err.strerror}") from None
    return monitors


def drain(events):
    """Take every event queued during a pass; return (closed, pending), the first CLOSED event or None and the reason of the last other event or None."""
    closed = None
    pending = None
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            return closed, pending
        if event.kind == CLOSED:
            if closed is None:
                closed = event
        else:
            pending = event.reason


def run_service(headset, events, out):
    """Run the login pass, then a settled pass for each event; events that arrive during a pass give one follow-up pass after it."""
    reason, settle = "login", False
    while True:
        headset.run_pass(reason, settle=settle)
        closed, pending = drain(events)
        if closed is None and pending is None:
            event = events.get()
            if event.kind == CLOSED:
                closed = event
            else:
                pending = event.reason
        if closed is not None:
            break
        reason, settle = pending, True
    out(f"{closed.reason}; exiting so systemd can restart the service")
    return 1


def build_parser():
    parser = argparse.ArgumentParser(
        description="Connect the chosen Bluetooth headset at login, after resume, and when the adapter powers on.")
    parser.add_argument("--config", default=DEFAULT_CONFIG, metavar="PATH",
                        help="device file (default %(default)s)")
    parser.add_argument("--once", action="store_true", help="run one connect pass and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what a pass would do; reads only, never connects, then exit")
    parser.add_argument("--status", action="store_true",
                        help="print the adapter state and each device's Connected and Trusted flags, then exit")
    return parser


def default_deps():
    return Deps(Bluetooth(), time.sleep, emit, start_monitors)


def main(argv=None, deps=None):
    deps = deps or default_deps()
    args = build_parser().parse_args(argv)
    path = os.path.expanduser(args.config)
    try:
        devices, messages = load_config(path)
    except ConfigError as err:
        deps.out(f"error: {err}")
        return 2
    for message in messages:
        deps.out(message)
    if args.status:
        return run_status(devices, path, deps.bluetooth, deps.out)
    headset = Headset(devices, deps.bluetooth, deps.sleep, deps.out)
    if args.dry_run:
        headset.run_pass("dry run", settle=False, dry_run=True)
        return 0
    if args.once:
        headset.run_pass("once", settle=False)
        return 0
    events = queue.Queue()
    try:
        monitors = deps.start_monitors(events)
    except MonitorError as err:
        deps.out(f"error: {err}")
        return 2
    try:
        return run_service(headset, events, deps.out)
    finally:
        for monitor in monitors:
            monitor.stop()


if __name__ == "__main__":
    sys.exit(main())
