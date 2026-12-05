"""Hermetic tests for z13-steam-metered: a fake proc tree, a fake passwd file and stub nmcli, nft, runuser and notify-send commands. Nothing touches the real firewall, NetworkManager, systemd, the real /proc or the home directory."""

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
STEAM_DIR = f"{HOME}/.local/share/Steam"
STEAM_CG = "user.slice/user-1000.slice/user@1000.service/app.slice/app-steam@autostart.service"
OTHER_CG = "user.slice/user-1000.slice/user@1000.service/app.slice/app-other.scope"
BLOCK_HEAD = 'oifname != "lo" socket cgroupv2'
SESSION_BUS = "unix:path="
NOTIFY_OFFLINE = "Steam offline: metered network"
NOTIFY_BACK = "Steam back online"

NMCLI_STUB = """echo "nmcli $*" >> "@LOG@"
[ -e "@DIR@/nmcli-fail" ] && exit 1
case "$*" in
    "-t -f DEVICE,STATE device") cat "@DIR@/devices" ;;
    "-g GENERAL.METERED device show "*)
        dev=$5
        [ -e "@DIR@/meter-$dev" ] || exit 1
        cat "@DIR@/meter-$dev" ;;
    *) exit 1 ;;
esac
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
        for path in (self.dir, self.proc, self.bin):
            os.makedirs(path)
        self.write(self.passwd, f"root:x:0:0::/root:/bin/bash\n{DESKTOP_USER}:x:{DESKTOP_UID}:{DESKTOP_UID}::{HOME}:/bin/bash\n")
        self.set_devices(["wlan0:connected"])
        self.set_meter("wlan0", "yes")
        self.nmcli = self.stub("nmcli", NMCLI_STUB)
        self.nft = self.stub("nft", NFT_STUB)
        self.runuser = self.stub("runuser", RECORD_STUB)
        self.notify = self.stub("notify-send", RECORD_STUB)

    def write(self, path, text):
        with open(path, "w") as handle:
            handle.write(text)

    def reset_proc(self):
        shutil.rmtree(self.proc)
        os.makedirs(self.proc)

    def stub(self, name, body):
        path = os.path.join(self.bin, name)
        text = "#!/bin/sh\n" + body.replace("@LOG@", self.log).replace("@DIR@", self.dir)
        self.write(path, text)
        os.chmod(path, 0o755)
        return path

    def set_devices(self, lines):
        self.write(os.path.join(self.dir, "devices"), "".join(line + "\n" for line in lines))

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

    def set_table_present(self, present):
        marker = os.path.join(self.dir, "table-present")
        if present:
            self.write(marker, "")
        elif os.path.exists(marker):
            os.remove(marker)

    def set_bus(self):
        os.makedirs(os.path.join(self.runroot, DESKTOP_UID), exist_ok=True)
        self.write(os.path.join(self.runroot, DESKTOP_UID, "bus"), "")

    def env(self, euid=0):
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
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

    def run_script(self, *args, euid=0):
        return subprocess.run([SCRIPT, *args], env=self.env(euid), capture_output=True, text=True)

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
        expected = f'{BLOCK_HEAD} level 5 "{STEAM_CG}" counter drop'
        self.assertIn(expected, script)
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

    def test_first_connected_device_is_used(self):
        self.set_devices(["p2p-dev-wlan0:disconnected", "wlan0:connected", "enp1s0:connected"])
        self.set_meter("wlan0", "yes")
        self.set_meter("enp1s0", "no")
        self.add_steam()
        self.run_script()
        self.assertIn("nmcli -g GENERAL.METERED device show wlan0", self.commands())
        self.assertNotIn("nmcli -g GENERAL.METERED device show enp1s0", self.commands())
        self.assertIn(BLOCK_HEAD, self.last_nft_script())

    def test_no_connected_device_is_not_metered(self):
        self.set_devices(["wlan0:disconnected"])
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("drop", self.last_nft_script())

    def test_nmcli_failure_exits_1_and_changes_nothing(self):
        self.write(os.path.join(self.dir, "nmcli-fail"), "")
        self.add_steam()
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("nmcli could not report", result.stderr)
        self.assertFalse(self.nft_applied())
        self.assertIsNone(self.state_file())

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
        self.add_process(300, "Warhammer3.exe", OTHER_CG, exe=f"{STEAM_DIR}/steamapps/common/Total War/Warhammer3.exe")
        self.run_script()
        self.assertIn(f'level 5 "{OTHER_CG}" counter drop', self.last_nft_script())

    def test_exe_outside_steam_folder_is_ignored(self):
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
        path = os.path.join(self.proc, "100", "cgroup")
        self.write(path, "1:name=systemd:/user.slice\n")
        self.run_script()
        self.assertNotIn("drop", self.last_nft_script())

    def test_block_transition_notifies_once(self):
        self.set_bus()
        self.add_steam()
        self.run_script()
        self.assertEqual(self.state_file(), "blocked")
        self.assertEqual(len(self.notifications()), 1)
        self.assertIn(NOTIFY_OFFLINE, self.notifications()[0])
        self.assertIn(f"runuser -u {DESKTOP_USER} -- env DBUS_SESSION_BUS_ADDRESS={SESSION_BUS}{self.runroot}/{DESKTOP_UID}/bus", self.notifications()[0])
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
        self.add_process(300, "Warhammer3.exe", OTHER_CG, exe=f"{STEAM_DIR}/steamapps/common/x/Warhammer3.exe")
        result = self.run_script()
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


class ReadOnlyModeTests(Fixture):
    def test_status_prints_state_and_changes_nothing(self):
        self.add_steam()
        self.set_table_present(False)
        result = self.run_script("--status", euid=1000)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Network: wlan0, GENERAL.METERED yes: metered", result.stdout)
        self.assertIn(f"Desktop user: {DESKTOP_USER} (uid {DESKTOP_UID})", result.stdout)
        self.assertIn(STEAM_CG, result.stdout)
        self.assertIn("-> would block", result.stdout)
        self.assertIn(f"Block table inet {TABLE}: unknown (needs root)", result.stdout)
        self.assertIn("Would: block 1 cgroup(s)", result.stdout)
        self.assertFalse(self.nft_applied())
        self.assertIsNone(self.state_file())
        self.assertEqual(self.notifications(), [])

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
        for path in (SCRIPT, INSTALLER, DISPATCHER):
            with self.subTest(path=path):
                result = subprocess.run(["bash", "-n", path], capture_output=True, text=True)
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
