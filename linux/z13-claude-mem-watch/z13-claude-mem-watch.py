#!/usr/bin/env python3
"""Warn with a desktop notification when a Claude Desktop scope's RAM plus swap passes a threshold, once per 5 GiB step."""

import argparse
import collections
import contextlib
import datetime
import fnmatch
import json
import math
import os
import subprocess
import sys

DEFAULT_CGROUP_ROOT = "/sys/fs/cgroup"
SCOPE_GLOB = "app-com.anthropic.Claude-*.scope"
DEFAULT_THRESHOLD_GIB = 15.0
STEP_GIB = 5.0
GIB = 1024 ** 3
STATE_NAME = "z13-claude-mem-watch"
STATE_FILE = "state.json"
NOTIFY_APP_NAME = "Claude memory"
NOTIFY_BODY = "RAM + swap. Restart Claude Desktop soon to avoid an out-of-memory kill."
NOTIFY_TIMEOUT_SECONDS = 10

Deps = collections.namedtuple("Deps", "cgroup_root uid state_dir clock notify out")


def emit(msg):
    print(msg, flush=True)


def now_local():
    return datetime.datetime.now().astimezone()


def default_state_dir():
    """Return $XDG_STATE_HOME/z13-claude-mem-watch, or ~/.local/state/z13-claude-mem-watch when XDG_STATE_HOME is unset or relative."""
    base = os.environ.get("XDG_STATE_HOME", "")
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, STATE_NAME)


def default_deps():
    return Deps(DEFAULT_CGROUP_ROOT, os.getuid(), default_state_dir(), now_local, notify_send, emit)


def to_gib(num_bytes):
    return num_bytes / GIB


def gib_text(value):
    return f"{value:.1f} GiB"


def app_slice_dir(deps):
    return os.path.join(deps.cgroup_root, "user.slice", f"user-{deps.uid}.slice",
                        f"user@{deps.uid}.service", "app.slice")


def list_scopes(deps):
    """Return the sorted names of Claude Desktop scopes, or an empty list when the slice cannot be listed."""
    base = app_slice_dir(deps)
    try:
        names = os.listdir(base)
    except OSError:
        return []
    return sorted(n for n in names
                  if fnmatch.fnmatchcase(n, SCOPE_GLOB) and os.path.isdir(os.path.join(base, n)))


def read_cgroup_int(path):
    """Return the integer in a cgroup file, or None when it is missing or unreadable."""
    try:
        with open(path, encoding="ascii") as handle:
            return int(handle.read().strip())
    except (OSError, ValueError):
        return None


def read_usage(deps, name):
    """Return (RAM bytes, swap bytes) for one scope, or None when memory.current cannot be read."""
    scope_dir = os.path.join(app_slice_dir(deps), name)
    ram = read_cgroup_int(os.path.join(scope_dir, "memory.current"))
    if ram is None:
        return None
    swap = read_cgroup_int(os.path.join(scope_dir, "memory.swap.current"))
    return ram, 0 if swap is None else swap


def collect(deps):
    """Return (every Claude scope name, {name: (RAM, swap)} for the scopes whose RAM could be read)."""
    names = list_scopes(deps)
    usage = {}
    for name in names:
        value = read_usage(deps, name)
        if value is not None:
            usage[name] = value
    return names, usage


def load_state(path):
    """Return {scope name: warned level in GiB}. A missing, corrupt or odd file counts as empty."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    state = {}
    for name, level in data.items():
        if isinstance(level, (int, float)) and not isinstance(level, bool) and math.isfinite(level):
            state[name] = float(level)
    return state


def save_state(path, state):
    """Replace the state file atomically. Return False instead of raising when the write fails."""
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        return False


def step_level(gib, threshold):
    """Return the highest step (threshold, threshold + 5, ...) at or below gib, or None when gib is under the threshold."""
    if gib < threshold:
        return None
    return threshold + math.floor((gib - threshold) / STEP_GIB) * STEP_GIB


def plan_warnings(usage, state, threshold):
    """Return (scope, GiB, level) for each scope that has reached a step it has not warned at yet."""
    warnings = []
    for name in sorted(usage):
        ram, swap = usage[name]
        gib = to_gib(ram + swap)
        level = step_level(gib, threshold)
        if level is None or state.get(name, -math.inf) >= level:
            continue
        warnings.append((name, gib, level))
    return warnings


def notify_title(gib):
    return f"Claude Desktop is using {gib_text(gib)}"


def notify_send(title, body):
    """Send one critical desktop notification. Return False instead of raising when notify-send fails."""
    command = ["notify-send", "-u", "critical", "-a", NOTIFY_APP_NAME, title, body]
    try:
        result = subprocess.run(command, capture_output=True, timeout=NOTIFY_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def describe(label, ram, swap):
    return (f"{label}  RAM {gib_text(to_gib(ram))}  swap {gib_text(to_gib(swap))}"
            f"  total {gib_text(to_gib(ram + swap))}")


def print_status(deps, names, usage):
    if not names:
        deps.out("No Claude Desktop scope found.")
        return
    for name in names:
        if name in usage:
            deps.out(describe(name, *usage[name]))
        else:
            deps.out(f"{name}  unreadable")
    if usage:
        ram = sum(r for r, _ in usage.values())
        swap = sum(s for _, s in usage.values())
        deps.out(describe("all scopes", ram, swap))


def log_line(deps, sent):
    parts = [f"{name} {gib_text(gib)} (step {gib_text(level)})" for name, gib, level in sent]
    return f"{deps.clock().isoformat(timespec='seconds')} warned: " + "; ".join(parts)


def run_check(args, deps):
    """Run one check and return the exit code."""
    names, usage = collect(deps)
    if args.status:
        print_status(deps, names, usage)
        return 0
    state_path = os.path.join(deps.state_dir, STATE_FILE)
    state = load_state(state_path)
    warnings = plan_warnings(usage, state, args.threshold_gib)
    if args.dry_run:
        for name, gib, level in warnings:
            deps.out(f"dry run: would send '{notify_title(gib)}' for {name} (step {gib_text(level)})")
        if not warnings:
            deps.out("dry run: nothing to send")
        return 0
    new_state = {name: level for name, level in state.items() if name in names}
    sent = []
    for name, gib, level in warnings:
        if deps.notify(notify_title(gib), NOTIFY_BODY):
            new_state[name] = level
            sent.append((name, gib, level))
        else:
            sys.stderr.write(f"z13-claude-mem-watch: notify-send failed for {name}\n")
    if not save_state(state_path, new_state):
        sys.stderr.write(f"z13-claude-mem-watch: could not write {state_path}\n")
    if sent:
        deps.out(log_line(deps, sent))
    return 0


def positive_float(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}")
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive number of GiB: {text}")
    return value


def build_parser():
    parser = argparse.ArgumentParser(
        description="Warn with a desktop notification when Claude Desktop's RAM plus swap use passes a threshold.")
    parser.add_argument("--threshold-gib", type=positive_float, default=DEFAULT_THRESHOLD_GIB,
                        help=f"warn at this many GiB of RAM plus swap per scope (default {DEFAULT_THRESHOLD_GIB:g})")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be sent; send nothing and change no state")
    parser.add_argument("--status", action="store_true",
                        help="print each Claude Desktop scope with RAM, swap and total, then exit")
    return parser


def main(argv=None, deps=None):
    """Run one check and return the exit code: 0 normally, 2 for invalid arguments."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    try:
        return run_check(args, deps or default_deps())
    except Exception as exc:  # the timer must never fail loudly
        sys.stderr.write(f"z13-claude-mem-watch: unexpected error: {exc}\n")
        return 0


if __name__ == "__main__":
    sys.exit(main())
