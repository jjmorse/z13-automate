"""Hermetic tests for z13-steam-metered: a fake proc tree, a fake passwd file, a temporary Steam folder and stub ip, nmcli, nft, runuser and notify-send commands. Nothing touches the real firewall, NetworkManager, systemd, the real /proc or the home directory."""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "z13-steam-metered")
DISPATCHER = os.path.join(HERE, "90-z13-steam-metered")
INSTALLER = os.path.join(HERE, "install.sh")
SERVICE = os.path.join(HERE, "z13-steam-metered.service")
TIMER = os.path.join(HERE, "z13-steam-metered.timer")
TABLE = "z13_steam_metered"
DESKTOP_UID = "1000"
DESKTOP_USER = "desk"
HOME = "/home/desk"
STEAM_CG = "user.slice/user-1000.slice/user@1000.service/app.slice/app-steam@autostart.service"
OTHER_CG = "user.slice/user-1000.slice/user@1000.service/app.slice/app-other.scope"
BLOCK_HEAD = 'oifname != "lo" socket cgroupv2'
NOTIFY_OFFLINE = "Steam offline: metered network"
NOTIFY_BACK = "Steam back online"
WARN_SHARED = "lose network too:"
ROUTE_LINE = "1.1.1.1 via 192.168.1.1 dev {dev} src 192.168.1.20 uid 1000\n"

NMCLI_STUB = """echo "nmcli $*" >> "@LOG@"
[ -e "@DIR@/nmcli-fail" ] && exit 1
case "$*" in
    "-t -f DEVICE,TYPE,STATE device") cat "@DIR@/devices" ;;
    "-g GENERAL.METERED device show "*)
        dev=$5
        [ -e "@DIR@/meter-$dev" ] || exit 1
        cat "@DIR@/meter-$dev" ;;
    *) exit 1 ;;
esac
"""

IP_STUB = """echo "ip $*" >> "@LOG@"
[ -e "@DIR@/route" ] || { echo "RTNETLINK answers: Network is unreachable" >&2; exit 1; }
cat "@DIR@/route"
"""

NFT_STUB = """echo "nft $*" >> "@LOG@"
[ -e "@DIR@/nft-fail" ] && { echo "Error: simulated failure" >&2; exit 1; }
case "$1" in
    -f) { echo "--- input"; cat; } >> "@DIR@/nft-input"; exit 0 ;;
    list) [ -e "@DIR@/table-present" ] && exit 0; echo "Error: No such file or directory" >&2; exit 1 ;;
    *) exit 1 ;;
esac
"""

RECORD_STUB = """echo "$(basename "$0") $*" >> "@LOG@"
exit 0
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="z13-steam-metered-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.dir = os.path.join(self.root, "fixture")
        self.proc = os.path.join(self.root, "proc")
        self.state = os.path.join(self.root, "state")
        self.runroot = os.path.join(self.root, "run-user")
        self.log = os.path.join(self.root, "commands.log")
        self.bin = os.path.join(self.root, "bin")
        self.passwd = os.path.join(self.root, "passwd")
        self.steam = os.path.join(self.root, "steam")
        self.library = os.path.join(self.root, "library")
        for path in (self.dir, self.proc, self.bin):
            os.makedirs(path)
        self.write(self.passwd, f"root:x:0:0::/root:/bin/bash\n{DESKTOP_USER}:x:{DESKTOP_UID}:{DESKTOP_UID}::{HOME}:/bin/bash\n")
        self.set_devices(["wlan0:wifi:connected"])
        self.set_route("wlan0")
        self.set_meter("wlan0", "yes")
        self.nmcli = self.stub("nmcli", NMCLI_STUB)
        self.ip = self.stub("ip", IP_STUB)
        self.nft = self.stub("nft", NFT_STUB)
        self.runuser = self.stub("runuser", RECORD_STUB)
        self.notify = self.stub("notify-send", RECORD_STUB)

    def write(self, path, text):
        with open(path, "w") as handle:
            handle.write(text)

    def stub(self, name, body):
        path = os.path.join(self.bin, name)
        text = "#!/bin/sh\n" + body.replace("@LOG@", self.log).replace("@DIR@", self.dir)
        self.write(path, text)
        os.chmod(path, 0o755)
        return path

    def reset_proc(self):
        shutil.rmtree(self.proc)
        os.makedirs(self.proc)

    def reset(self):
        for path in (self.log, os.path.join(self.dir, "nft-input")):
            if os.path.exists(path):
                os.remove(path)
        shutil.rmtree(self.state, ignore_errors=True)
        self.reset_proc()
        self.set_devices(["wlan0:wifi:connected"])
        self.set_route("wlan0")
        self.set_meter("wlan0", "yes")
        self.set_table_present(False)

    def set_devices(self, lines):
        self.write(os.path.join(self.dir, "devices"), "".join(line + "\n" for line in lines))

    def set_route(self, device):
        path = os.path.join(self.dir, "route")
        if device is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            self.write(path, ROUTE_LINE.format(dev=device))

    def set_meter(self, device, value):
        self.write(os.path.join(self.dir, f"meter-{device}"), value + "\n")

    def add_process(self, pid, comm, cgroup, exe=None):
        path = os.path.join(self.proc, str(pid))
        os.makedirs(path)
        self.write(os.path.join(path, "comm"), comm + "\n")
        self.write(os.path.join(path, "cgroup"), f"0::/{cgroup}\n")
        if exe is not None:
            os.symlink(exe, os.path.join(path, "exe"))

    def add_steam(self, pid=100, cgroup=STEAM_CG):
        self.add_process(pid, "steam", cgroup)

    def game_exe(self, name):
        return f"{self.steam}/steamapps/common/Game/{name}"

    def write_library(self, *paths):
        entries = "".join(f'\t"{index}"\n\t{{\n\t\t"path"\t\t"{path}"\n\t}}\n' for index, path in enumerate(paths))
        os.makedirs(os.path.join(self.steam, "steamapps"), exist_ok=True)
        self.write(os.path.join(self.steam, "steamapps", "libraryfolders.vdf"), '"libraryfolders"\n{\n' + entries + "}\n")

    def set_table_present(self, present):
        marker = os.path.join(self.dir, "table-present")
        if present:
            self.write(marker, "")
        elif os.path.exists(marker):
            os.remove(marker)

    def set_bus(self):
        os.makedirs(os.path.join(self.runroot, DESKTOP_UID), exist_ok=True)
        self.write(os.path.join(self.runroot, DESKTOP_UID, "bus"), "")

    def env(self, euid=0, steam_dir=True):
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "Z13_STEAM_METERED_IP": self.ip,
            "Z13_STEAM_METERED_NMCLI": self.nmcli,
            "Z13_STEAM_METERED_NFT": self.nft,
            "Z13_STEAM_METERED_RUNUSER": self.runuser,
            "Z13_STEAM_METERED_NOTIFY": self.notify,
            "Z13_STEAM_METERED_PROC": self.proc,
            "Z13_STEAM_METERED_PASSWD": self.passwd,
            "Z13_STEAM_METERED_RUNTIME_ROOT": self.runroot,
            "Z13_STEAM_METERED_STATE_DIR": self.state,
            "Z13_STEAM_METERED_UID": DESKTOP_UID,
            "Z13_STEAM_METERED_EUID": str(euid),
        }
        if steam_dir:
            env["Z13_STEAM_METERED_STEAM_DIR"] = self.steam
        return env

    def run_script(self, *args, euid=0, steam_dir=True):
        return subprocess.run([SCRIPT, *args], env=self.env(euid, steam_dir), capture_output=True, text=True)

    def nft_inputs(self):
        path = os.path.join(self.dir, "nft-input")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return handle.read().split("--- input\n")[1:]

    def nft_applied(self):
        return bool(self.nft_inputs())

    def last_nft_script(self):
        inputs = self.nft_inputs()
        return inputs[-1] if inputs else ""

    def commands(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as handle:
            return handle.read().splitlines()

    def device_reads(self):
        prefix = "nmcli -g GENERAL.METERED device show "
        return [line[len(prefix):] for line in self.commands() if line.startswith(prefix)]

    def notifications(self):
        return [line for line in self.commands() if line.startswith("runuser ")]

    def state_file(self):
        path = os.path.join(self.state, "state")
        if not os.path.exists(path):
            return None
        with open(path) as handle:
            return handle.read().strip()


class ApplyTests(Fixture):
    def test_metered_blocks_steam_cgroup_with_level_and_path(self):
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        script = self.last_nft_script()
        self.assertIn(f'{BLOCK_HEAD} level 5 "{STEAM_CG}" counter drop', script)
        self.assertIn(f"add table inet {TABLE}", script)
        self.assertIn(f"delete table inet {TABLE}", script)
        self.assertIn(f"table inet {TABLE} {{", script)
        self.assertIn("type filter hook output priority 0; policy accept;", script)
        self.assertNotIn(f'"/{STEAM_CG}"', script)

    def test_cgroup_depth_counts_components(self):
        self.add_steam(cgroup="one.slice/two.slice/three.scope")
        self.run_script()
        self.assertIn('level 3 "one.slice/two.slice/three.scope" counter drop', self.last_nft_script())

    def test_yes_guessed_counts_as_metered(self):
        self.set_meter("wlan0", "yes (guessed)")
        self.add_steam()
        self.run_script()
        self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_no_and_unknown_are_not_metered(self):
        for value in ("no", "no (guessed)", "unknown"):
            with self.subTest(value=value):
                self.reset_proc()
                self.set_meter("wlan0", value)
                self.add_steam()
                self.run_script()
                self.assertNotIn("drop", self.last_nft_script())

    def test_not_metered_removes_table_and_keeps_steam_running(self):
        self.set_meter("wlan0", "no")
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        script = self.last_nft_script()
        self.assertIn(f"delete table inet {TABLE}", script)
        self.assertNotIn("drop", script)

    def test_no_steam_running_removes_table(self):
        self.add_process(200, "bash", OTHER_CG)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("drop", self.last_nft_script())
        self.assertIn(f"delete table inet {TABLE}", self.last_nft_script())

    def test_nmcli_device_list_failure_exits_1_and_changes_nothing(self):
        self.write(os.path.join(self.dir, "nmcli-fail"), "")
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("nmcli could not report", result.stderr)
        self.assertFalse(self.nft_applied())
        self.assertIsNone(self.state_file())

    def test_nmcli_metered_read_failure_exits_1_and_changes_nothing(self):
        os.remove(os.path.join(self.dir, "meter-wlan0"))
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.nft_applied())

    def test_nft_failure_exits_1_and_keeps_saved_state(self):
        self.write(os.path.join(self.dir, "nft-fail"), "")
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("nft could not load the table", result.stderr)
        self.assertIsNone(self.state_file())
        self.assertEqual(self.notifications(), [])

    def test_steamwebhelper_comm_counts(self):
        self.add_process(101, "steamwebhelper", STEAM_CG)
        self.run_script()
        self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_game_found_by_exe_under_steam_folder(self):
        self.add_process(300, "Warhammer3.exe", OTHER_CG, exe=self.game_exe("Warhammer3.exe"))
        self.run_script()
        self.assertIn(f'level 5 "{OTHER_CG}" counter drop', self.last_nft_script())

    def test_game_in_steam_library_counts_as_steam(self):
        self.write_library(self.steam, self.library)
        self.add_process(300, "Game.exe", OTHER_CG, exe=f"{self.library}/steamapps/common/Game/Game.exe")
        self.run_script()
        self.assertIn(f'level 5 "{OTHER_CG}" counter drop', self.last_nft_script())

    def test_exe_in_library_outside_steamapps_is_ignored(self):
        self.write_library(self.library)
        self.add_process(301, "tool", OTHER_CG, exe=f"{self.library}/tools/tool")
        self.add_steam()
        self.run_script()
        self.assertNotIn(f'"{OTHER_CG}"', self.last_nft_script())

    def test_exe_outside_steam_folders_is_ignored(self):
        self.add_process(301, "game", OTHER_CG, exe="/usr/games/game")
        self.run_script()
        self.assertNotIn("drop", self.last_nft_script())

    def test_two_steam_processes_in_one_cgroup_give_one_rule(self):
        self.add_steam(pid=100)
        self.add_process(102, "steamwebhelper", STEAM_CG)
        self.run_script()
        self.assertEqual(self.last_nft_script().count("counter drop"), 1)

    def test_non_steam_processes_in_other_cgroup_are_not_blocked(self):
        self.add_steam()
        self.add_process(400, "claude", OTHER_CG)
        self.run_script()
        self.assertNotIn(f'"{OTHER_CG}"', self.last_nft_script())

    def test_steam_in_root_cgroup_is_never_blocked(self):
        # add_process with an empty cgroup writes "0::/", the root cgroup.
        self.add_process(100, "steam", "")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("drop", self.last_nft_script())
        self.assertIn("root cgroup", result.stderr)

    def test_cgroup_name_with_backslash_is_not_blocked_and_warns(self):
        self.add_process(100, "steam", "user.slice/app-KDE\\x2dsteam.scope")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("drop", self.last_nft_script())
        self.assertIn("not blocking", result.stderr)

    def test_process_without_cgroup_v2_line_is_ignored(self):
        self.add_steam()
        self.write(os.path.join(self.proc, "100", "cgroup"), "1:name=systemd:/user.slice\n")
        self.run_script()
        self.assertNotIn("drop", self.last_nft_script())

    def test_block_transition_notifies_once(self):
        self.set_bus()
        self.add_steam()
        self.run_script()
        self.assertEqual(self.state_file(), "blocked")
        self.assertEqual(len(self.notifications()), 1)
        self.assertIn(NOTIFY_OFFLINE, self.notifications()[0])
        self.assertIn(f"runuser -u {DESKTOP_USER} -- env DBUS_SESSION_BUS_ADDRESS=unix:path={self.runroot}/{DESKTOP_UID}/bus", self.notifications()[0])
        self.run_script()
        self.assertEqual(len(self.notifications()), 1)

    def test_unmetered_while_steam_runs_sends_back_online(self):
        self.set_bus()
        self.add_steam()
        self.run_script()
        self.set_meter("wlan0", "no")
        result = self.run_script()
        self.assertIn("lifting the Steam block", result.stdout)
        self.assertEqual(self.state_file(), "open")
        self.assertIn(NOTIFY_BACK, self.notifications()[-1])

    def test_steam_exit_while_blocked_is_silent(self):
        self.set_bus()
        self.add_steam()
        self.run_script()
        shutil.rmtree(os.path.join(self.proc, "100"))
        result = self.run_script()
        self.assertIn("Steam is not running", result.stdout)
        self.assertEqual(self.state_file(), "open")
        self.assertEqual(len(self.notifications()), 1)

    def test_no_session_bus_skips_notification_quietly(self):
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state_file(), "blocked")
        self.assertEqual(self.notifications(), [])

    def test_no_desktop_user_still_blocks_by_name_and_skips_notifications(self):
        self.write(self.passwd, "root:x:0:0::/root:/bin/bash\n")
        self.set_bus()
        self.add_steam()
        self.add_process(300, "Warhammer3.exe", OTHER_CG, exe=self.game_exe("Warhammer3.exe"))
        result = self.run_script(steam_dir=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'"{STEAM_CG}"', self.last_nft_script())
        self.assertNotIn(f'"{OTHER_CG}"', self.last_nft_script())
        self.assertEqual(self.notifications(), [])

    def test_apply_needs_root(self):
        self.add_steam()
        result = self.run_script(euid=1000)
        self.assertEqual(result.returncode, 1)
        self.assertIn("run this as root", result.stderr)
        self.assertFalse(self.nft_applied())


class DeviceTests(Fixture):
    def test_default_route_device_is_used_even_when_another_is_listed_first(self):
        self.set_devices(["docker0:bridge:connected", "enp1s0:ethernet:connected", "wlan0:wifi:connected"])
        self.set_route("enp1s0")
        self.set_meter("enp1s0", "yes")
        self.set_meter("wlan0", "no")
        self.add_steam()
        self.run_script()
        self.assertEqual(self.device_reads(), ["enp1s0"])
        self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_unusable_default_route_falls_back_to_first_wifi_or_ethernet(self):
        cases = [
            ("tailscale0", None),
            ("tun0", "tun0:tun:connected"),
            ("wg0", "wg0:wireguard:connected"),
            ("docker0", None),
            ("wlan1", "wlan1:wifi:disconnected"),
            ("enp9s0", None),
            (None, None),
        ]
        base = ["lo:loopback:connected", "docker0:bridge:connected", "br-1f2e:bridge:connected",
                "tailscale0:tun:connected", "wlan0:wifi:connected"]
        for route, extra in cases:
            with self.subTest(route=route):
                self.reset()
                self.set_route(route)
                self.set_devices(base + ([extra] if extra else []))
                self.add_steam()
                result = self.run_script()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.device_reads(), ["wlan0"])
                self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_default_route_on_disconnected_device_falls_back(self):
        self.set_devices(["enp1s0:ethernet:disconnected", "wlan0:wifi:connected"])
        self.set_route("enp1s0")
        self.add_steam()
        self.run_script()
        self.assertEqual(self.device_reads(), ["wlan0"])

    def test_loopback_bridge_and_tunnel_are_never_read(self):
        self.set_devices(["lo:loopback:connected", "docker0:bridge:connected", "tailscale0:tun:connected",
                          "wlan0:wifi:connected"])
        self.set_route("tailscale0")
        self.set_meter("lo", "yes")
        self.set_meter("docker0", "yes")
        self.set_meter("tailscale0", "yes")
        self.add_steam()
        self.run_script()
        self.assertEqual(self.device_reads(), ["wlan0"])

    def test_external_connection_state_counts_as_connected(self):
        self.set_devices(["wlan0:wifi:connected (externally)"])
        self.set_route("wlan0")
        self.add_steam()
        self.run_script()
        self.assertEqual(self.device_reads(), ["wlan0"])

    def test_no_usable_device_keeps_block_and_state(self):
        self.set_devices(["lo:loopback:connected", "tailscale0:tun:connected", "wlan0:wifi:disconnected"])
        self.set_route(None)
        self.add_steam()
        os.makedirs(self.state, exist_ok=True)
        self.write(os.path.join(self.state, "state"), "blocked\n")
        self.set_table_present(True)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.nft_applied())
        self.assertEqual(self.notifications(), [])
        self.assertEqual(self.state_file(), "blocked")
        self.assertEqual(self.device_reads(), [])

    def test_dry_run_without_usable_device_prints_nothing_to_apply(self):
        self.set_devices(["lo:loopback:connected"])
        self.set_route(None)
        self.add_steam()
        result = self.run_script("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no usable connected wifi or ethernet device", result.stdout)
        self.assertNotIn("add table", result.stdout)
        self.assertFalse(self.nft_applied())


class SharedWarningTests(Fixture):
    def test_steam_runtime_processes_do_not_warn(self):
        self.add_steam(pid=100)
        for pid, comm in enumerate(["steamwebhelper", "bash", "pv-adverb", "srt-bwrap", "srt-client-cont",
                                    "srt-logger", "x86_64-linux-gn", "reaper"], start=101):
            self.add_process(pid, comm, STEAM_CG)
        self.add_process(120, "Game.exe", STEAM_CG, exe=self.game_exe("Game.exe"))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(BLOCK_HEAD, self.last_nft_script())
        self.assertNotIn(WARN_SHARED, result.stderr)

    def test_other_program_in_blocked_cgroup_warns_and_rule_stays(self):
        self.add_steam()
        self.add_process(400, "vim", STEAM_CG, exe="/usr/bin/vim")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{WARN_SHARED} vim", result.stderr)
        self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_warning_repeats_only_when_the_list_changes(self):
        self.add_steam()
        self.add_process(400, "vim", STEAM_CG)
        first = self.run_script()
        self.assertIn(f"{WARN_SHARED} vim", first.stderr)
        second = self.run_script()
        self.assertNotIn(WARN_SHARED, second.stderr)
        self.add_process(401, "htop", STEAM_CG)
        third = self.run_script()
        self.assertIn(f"{WARN_SHARED} htop, vim", third.stderr)

    def test_warning_cleared_when_unmetered_and_repeated_when_metered_again(self):
        self.add_steam()
        self.add_process(400, "vim", STEAM_CG)
        self.run_script()
        self.set_meter("wlan0", "no")
        result = self.run_script()
        self.assertNotIn(WARN_SHARED, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.state, "shared")))
        self.set_meter("wlan0", "yes")
        result = self.run_script()
        self.assertIn(f"{WARN_SHARED} vim", result.stderr)

    def test_other_program_outside_steam_cgroup_does_not_warn(self):
        self.add_steam()
        self.add_process(400, "vim", OTHER_CG, exe="/usr/bin/vim")
        result = self.run_script()
        self.assertNotIn(WARN_SHARED, result.stderr)


class ReadOnlyModeTests(Fixture):
    def test_status_prints_state_and_changes_nothing(self):
        self.add_steam()
        self.set_table_present(False)
        result = self.run_script("--status", euid=1000)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Default route device: wlan0", result.stdout)
        self.assertIn("Network: wlan0, GENERAL.METERED yes: metered", result.stdout)
        self.assertIn(f"Desktop user: {DESKTOP_USER} (uid {DESKTOP_UID})", result.stdout)
        self.assertIn(STEAM_CG, result.stdout)
        self.assertIn("-> would block", result.stdout)
        self.assertIn(f"Block table inet {TABLE}: unknown (needs root)", result.stdout)
        self.assertIn("Would: block 1 cgroup(s)", result.stdout)
        self.assertFalse(self.nft_applied())
        self.assertIsNone(self.state_file())
        self.assertEqual(self.notifications(), [])

    def test_status_lists_the_steam_folder_it_matches_executables_against(self):
        self.write_library(self.steam, self.library)
        result = self.run_script("--status")
        self.assertIn(f"Steam folders for executable matching: {self.steam}/, {self.steam}/steamapps/, {self.library}/steamapps/", result.stdout)

    def test_status_uses_the_home_steam_folder_when_not_overridden(self):
        result = self.run_script("--status", steam_dir=False)
        self.assertIn(f"Steam folder: {HOME}/.local/share/Steam", result.stdout)

    def test_status_as_root_reports_table_presence(self):
        self.add_steam()
        self.set_table_present(True)
        result = self.run_script("--status")
        self.assertIn(f"Block table inet {TABLE}: present", result.stdout)
        self.set_table_present(False)
        result = self.run_script("--status")
        self.assertIn(f"Block table inet {TABLE}: absent", result.stdout)
        self.assertFalse(self.nft_applied())

    def test_status_reports_unblockable_cgroup_reason(self):
        self.add_process(100, "steam", "user.slice/app-KDE\\x2dsteam.scope")
        result = self.run_script("--status")
        self.assertIn("not blocked: quote or backslash in the name", result.stdout)

    def test_status_names_other_programs_in_the_blocked_cgroup(self):
        self.add_steam()
        self.add_process(400, "vim", STEAM_CG)
        result = self.run_script("--status")
        self.assertIn("not Steam (also blocked): vim", result.stdout)

    def test_status_without_usable_device_keeps_state(self):
        self.set_devices(["lo:loopback:connected"])
        self.set_route(None)
        self.add_steam()
        result = self.run_script("--status")
        self.assertIn("Default route device: none", result.stdout)
        self.assertIn("Network: no usable connected wifi or ethernet device", result.stdout)
        self.assertIn("Would: keep the current state (no usable device)", result.stdout)

    def test_dry_run_prints_script_and_changes_nothing(self):
        self.add_steam()
        result = self.run_script("--dry-run", euid=1000)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'{BLOCK_HEAD} level 5 "{STEAM_CG}" counter drop', result.stdout)
        self.assertIn("dry run: nothing was changed", result.stderr)
        self.assertFalse(self.nft_applied())
        self.assertIsNone(self.state_file())
        self.assertEqual(self.notifications(), [])

    def test_dry_run_when_not_metered_prints_only_table_removal(self):
        self.set_meter("wlan0", "no")
        self.add_steam()
        result = self.run_script("--dry-run")
        self.assertNotIn("drop", result.stdout)
        self.assertIn(f"delete table inet {TABLE}", result.stdout)


class ArgumentTests(Fixture):
    def test_unknown_option_exits_2(self):
        result = self.run_script("--bogus")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown option", result.stderr)

    def test_too_many_arguments_exits_2(self):
        result = self.run_script("--status", "--dry-run")
        self.assertEqual(result.returncode, 2)

    def test_help_prints_usage(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Usage: sudo z13-steam-metered", result.stdout)


class ShellSyntaxTests(unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        for path in (SCRIPT, INSTALLER):
            with self.subTest(path=path):
                result = subprocess.run(["bash", "-n", path], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_dispatcher_is_valid_sh(self):
        result = subprocess.run(["sh", "-n", DISPATCHER], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class UnitFileTests(unittest.TestCase):
    def read(self, path):
        with open(path) as handle:
            return handle.read()

    def test_service_is_oneshot_and_runs_installed_script(self):
        text = self.read(SERVICE)
        self.assertIn("Type=oneshot", text)
        self.assertIn("ExecStart=/usr/local/bin/z13-steam-metered", text)

    def test_service_has_no_runtime_directory_so_state_survives_between_runs(self):
        settings = [line for line in self.read(SERVICE).splitlines() if not line.startswith("#")]
        self.assertFalse([line for line in settings if line.startswith("RuntimeDirectory")])

    def test_timer_runs_every_minute_and_starts_the_service(self):
        text = self.read(TIMER)
        self.assertIn("OnUnitActiveSec=1min", text)
        self.assertIn("Unit=z13-steam-metered.service", text)
        self.assertIn("WantedBy=timers.target", text)


class DispatcherTests(Fixture):
    def setUp(self):
        super().setUp()
        self.systemctl = self.stub("systemctl", RECORD_STUB)
        self.env_path = self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")

    def dispatch(self, action):
        env = {"PATH": self.env_path}
        return subprocess.run(["sh", DISPATCHER, "wlan0", action], env=env, capture_output=True, text=True)

    def test_network_changes_start_the_check_without_blocking(self):
        for action in ("up", "down", "connectivity-change", "dhcp4-change"):
            with self.subTest(action=action):
                open(self.log, "w").close()
                result = self.dispatch(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("systemctl start --no-block z13-steam-metered.service", self.commands())

    def test_other_actions_do_nothing(self):
        for action in ("pre-up", "hostname", "vpn-up"):
            with self.subTest(action=action):
                open(self.log, "w").close()
                self.dispatch(action)
                self.assertEqual(self.commands(), [])


class InstallerTests(Fixture):
    def install(self, *args):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        return subprocess.run(["bash", INSTALLER, *args], env=env, capture_output=True, text=True)

    def test_dry_run_changes_nothing_and_needs_no_root(self):
        result = self.install("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would run: install -Dm755", result.stdout)
        self.assertIn("would run: systemctl enable --now z13-steam-metered.timer", result.stdout)
        self.assertIn("Dry run: nothing was changed.", result.stdout)

    def test_dry_run_uninstall_removes_the_block_too(self):
        result = self.install("--dry-run", "--uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would run: nft delete table inet z13_steam_metered", result.stdout)

    def test_real_install_refuses_without_root(self):
        if os.geteuid() == 0:
            self.skipTest("running as root")
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn("run this with sudo", result.stderr)

    def test_unknown_option_exits_2(self):
        result = self.install("--bogus")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
