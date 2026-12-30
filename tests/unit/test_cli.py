import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from extend_display import Rejected, cli
from extend_display.connection import CONNECTION, error_of
from extend_display.desktop import Failed
from extend_display.lender import Lender
from extend_display.screens import Screens
from extend_display.state import Store

from .borrower_case import Desktop, offer, offered
from .lender_case import Desk, Process, TALL_ID, WIDE_ID

ROOT = Path(__file__).resolve().parents[2]


class CommandsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.desktop = Desktop()
        self.run_calls, self.sunshines, self.unpaired = [], [], []
        self.busy = set()
        self.offer_reading = lambda host: offer(link_speed=100)
        self.environments = []
        self.while_waiting = lambda: None
        self.supervisor = None
        self.unit_state = "active"
        config = Path(directory.name, "ssh_config")
        config.write_text("Host desk\nHost *\n")
        case = self

        class Api:
            def __init__(self, instance):
                self.instance = instance

            def wait_ready(self):
                case.while_waiting()

            def unpair(self):
                case.unpaired.append(self.instance.port)

        def popen(argv, **options):
            process = Process(argv, 1)
            self.sunshines.append(process)
            self.environments.append(options["env"])
            return process

        self.commands = cli.Commands(
            self.store,
            screens=Screens(self.store, connect=lambda: self.desktop, sleep=lambda _: None),
            lender=Lender(self.store, connect=lambda: ({}, Desk())),
            run=self.run_command,
            read_offer=lambda host: self.offer_reading(host),
            environ={"HOME": "/h", "DISPLAY": ":0", "WAYLAND_DISPLAY": "w"},
            ssh_config=config,
            which=lambda name: name,
            missing=lambda *, lending, **_: ["moonlight"] if lending else [],
            card_speed=lambda: 1000,
            popen=popen,
            api=Api,
            busy=lambda: self.busy,
            sleep=lambda _: None,
        )

    def run_command(self, argv, **options):
        self.run_calls.append(argv)
        if argv[:2] == ["hyprctl", "instances"]:
            return '[{"instance": "i", "wl_socket": "w"}]'
        if argv[0] == "systemd-run":
            key = argv[-1]
            self.supervisor = self.store.hold(key)
            self.addCleanup(self.stop_supervisor)
        if argv[:3] == ["systemctl", "--user", "show"]:
            return f"{self.unit_state}\n"
        if argv[:3] == ["systemctl", "--user", "stop"] and "--no-block" not in argv:
            self.stop_supervisor()
        return ""

    def stop_supervisor(self):
        if self.supervisor is not None:
            os.close(self.supervisor)
            self.supervisor = None

    def units(self):
        return [argv for argv in self.run_calls if argv[0] == "systemd-run"]

    def ready(self):
        self.commands.server("desk")
        self.commands.use(WIDE_ID, "selected", "yes")

    def assert_refused(self, code, command, *arguments):
        with self.assertRaises(Rejected) as refused:
            command(*arguments)
        self.assertEqual(refused.exception.code, code)

    def test_status_says_what_is_missing_for_what_this_computer_does(self):
        self.assertEqual(self.commands.status()["setup"], {"missing": []})
        self.commands.lend(WIDE_ID, "lent", "yes")
        self.assertEqual(self.commands.status()["setup"], {"missing": ["moonlight"]})

    def test_status_before_anything(self):
        use = self.commands.status()["use"]

        self.assertEqual((use["state"], use["phase"], use["server"]), ("idle", "idle", None))
        self.assertEqual((use["hosts"], use["monitors"], use["slow_link"]), (["desk"], [], False))
        self.assertEqual(
            use["own"],
            [{"id": "own-1", "name": "Example Laptop Panel", "x": 0, "y": 0,
              "width": 1920, "height": 1080}],
        )

    def test_status_shows_the_offer_with_the_choices(self):
        self.commands.server("desk")
        self.commands.use(TALL_ID, "selected", "yes")
        self.commands.use(TALL_ID, "resolution", "1600x900")
        self.commands.use(TALL_ID, "side", "left")

        status = self.commands.status()

        self.assertEqual(status["use"]["server"], {"host": "desk", "name": "desk"})
        self.assertTrue(status["use"]["slow_link"])
        tall = status["use"]["monitors"][1]
        self.assertEqual(
            (tall["selected"], tall["side"], tall["order"], tall["settings"]["resolution"]),
            (True, "left", 1, [1600, 900]),
        )
        self.assertEqual(tall["fps_options"], [30, 60, 75])
        self.assertEqual(status["lend"]["monitors"][0]["used_by"], None)

    def test_status_survives_without_a_graphical_session(self):
        self.desktop.broken = {"monitors"}

        self.assertEqual(self.commands.status()["use"]["own"], [])

    def test_connect_starts_one_unit_and_returns(self):
        self.ready()

        self.commands.connect()
        self.commands.connect()

        self.assertEqual(len(self.units()), 1)
        self.assertEqual(self.commands.status()["use"]["state"], "connecting")

    def test_toggle_and_disconnect_stop_that_unit_without_waiting(self):
        self.ready()
        self.commands.toggle()
        key = self.store.load(CONNECTION)["key"]

        self.commands.toggle()

        self.assertEqual(
            self.run_calls[-1],
            ["systemctl", "--user", "stop", "--no-block", f"extend-display-use-{key}.service"],
        )

    def test_connecting_while_the_last_connection_ends_waits_and_starts_a_new_one(self):
        for again in ("connect", "toggle"):
            with self.subTest(again):
                self.setUp()
                self.ready()
                self.commands.connect()
                first = self.store.load(CONNECTION)["key"]
                self.commands.disconnect()
                self.unit_state = "deactivating"

                getattr(self.commands, again)()

                self.assertIn(
                    ["systemctl", "--user", "stop", f"extend-display-use-{first}.service"],
                    self.run_calls,
                )
                self.assertEqual(len(self.units()), 2)
                self.assertNotEqual(self.store.load(CONNECTION)["key"], first)

    def test_disconnecting_when_not_connected_does_nothing(self):
        self.commands.disconnect()

        self.assertEqual(self.run_calls, [])

    def test_connect_needs_a_server_and_a_chosen_monitor(self):
        self.assert_refused("no_server", self.commands.connect)
        self.commands.server("desk")

        self.assert_refused("no_monitors", self.commands.connect)
        self.assertEqual(self.units(), [])

    def test_a_supervisor_that_died_shows_as_an_error(self):
        self.ready()
        self.commands.connect()
        self.stop_supervisor()
        record = self.store.load(CONNECTION) | {"started": -100}
        self.store.save(CONNECTION, record)

        use = self.commands.status()["use"]

        self.assertEqual((use["state"], use["error"]), ("idle", error_of("internal")))

    def test_a_unit_that_cannot_start_is_recorded(self):
        self.ready()
        self.commands._run = mock.Mock(side_effect=Failed("systemd-run exited with 1"))

        with self.assertRaises(Failed):
            self.commands.connect()

        self.assertEqual(self.commands.status()["use"]["error"], error_of("internal"))

    def test_the_server_cannot_change_under_a_connection(self):
        self.ready()
        self.commands.connect()

        self.assert_refused("invalid_value", self.commands.server, "tower")

    def test_a_destination_that_looks_like_an_option_is_refused(self):
        self.assert_refused("invalid_value", self.commands.server, "-oProxyCommand=x")

    def test_revoke_drops_a_computer_from_the_known_ones(self):
        self.commands.lender.accept("192.0.2.7", "laptop")
        (computer,) = self.commands.status()["lend"]["known"]

        self.commands.revoke(computer["id"])

        self.assertEqual(self.commands.status()["lend"]["known"], [])
        self.assert_refused("invalid_value", self.commands.revoke, computer["id"])

    def test_forget_unpairs_every_identity_and_keeps_it(self):
        self.ready()
        self.commands.borrower.firewall_ports("desk")
        before = self.commands.borrower.known("desk")

        self.commands.forget()

        self.assertEqual(sorted(self.unpaired), sorted(before.values()))
        self.assertTrue(all(p.poll() is not None for p in self.sunshines))
        self.assertEqual(self.commands.borrower.known("desk"), before)

    def test_forget_with_nobody_paired_starts_nothing(self):
        self.commands.server("desk")

        self.commands.forget()

        self.assertEqual(self.sunshines, [])

    def test_forget_uses_another_port_when_the_usual_one_is_busy(self):
        self.commands.server("desk")
        self.commands.borrower.firewall_ports("desk")
        before = self.commands.borrower.known("desk")
        self.busy = {("tcp", min(before.values()))}

        self.commands.forget()

        self.assertNotIn(min(before.values()), self.unpaired)
        self.assertEqual(self.commands.borrower.known("desk"), before)

    def paired(self):
        """An identity per screen, with somebody paired; {state file: contents}."""
        self.commands.server("desk")
        self.commands.borrower.firewall_ports("desk")
        files = {}
        for key, port in self.commands.borrower.known("desk").items():
            instance = self.commands.borrower.instance(key, port, "EXTD-1")
            instance.prepare()
            path = instance.directory / "state.json"
            stored = json.loads(path.read_text())
            stored["root"]["named_devices"] = [{"name": "desk"}]
            path.write_text(json.dumps(stored))
            files[path] = path.read_bytes()
        return files

    def test_forget_leaves_the_identity_in_the_state_file_as_it_was(self):
        before = self.paired()

        self.commands.forget()

        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_forget_needs_no_graphical_session_and_shows_sunshine_no_screen(self):
        self.paired()
        self.commands._run = mock.Mock(side_effect=Failed("no Hyprland"))
        self.commands.screens.reconcile = mock.Mock(side_effect=Rejected("no_graphical_session"))

        self.commands.forget()

        self.assertEqual(self.environments, [{"HOME": "/h"}] * 2)

    def test_being_stopped_while_forgetting_leaves_no_sunshine(self):
        self.paired()
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        ignore = lambda *_: None
        signal.signal(signal.SIGTERM, ignore)
        self.while_waiting = lambda: signal.raise_signal(signal.SIGTERM)

        with self.assertRaises(SystemExit):
            self.commands.forget()

        self.assertEqual([p.poll() is None for p in self.sunshines], [False])
        self.assertIs(signal.getsignal(signal.SIGTERM), ignore)

    def test_a_second_sigterm_does_not_cut_the_stopping_short(self):
        self.paired()
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        signal.signal(signal.SIGTERM, lambda *_: None)
        self.while_waiting = lambda: signal.raise_signal(signal.SIGTERM)
        stopped = []

        def stop(process):
            signal.raise_signal(signal.SIGTERM)
            stopped.append(process)

        with mock.patch.object(cli.sunshine, "stop", stop), self.assertRaises(SystemExit):
            self.commands.forget()

        self.assertEqual(stopped, self.sunshines)

    def failed_connection(self, code="show_timeout"):
        self.ready()
        record = {"key": "0" * 16, "host": "desk", "phase": "idle"}
        self.store.save(CONNECTION, record | {"error": error_of(code)})

    def error_code(self):
        error = self.commands.status()["use"]["error"]
        return error and error["code"]

    def test_reading_an_offer_drops_the_errors_it_makes_stale(self):
        for code, left in (
            ("unreachable", None),
            ("bad_version", None),
            ("no_moonlight", "no_moonlight"),  # an offer says nothing about it
            ("show_timeout", "show_timeout"),
            ("pair_rejected", "pair_rejected"),
        ):
            for command, arguments in (("refresh", ()), ("server", ("desk",))):
                with self.subTest(code=code, command=command):
                    self.failed_connection(code)

                    getattr(self.commands, command)(*arguments)

                    self.assertEqual(self.error_code(), left)

    def test_reading_an_offer_leaves_the_record_of_a_live_connection(self):
        self.failed_connection("unreachable")
        key = "0" * 16
        self.store.hold(key)
        with self.store.update(CONNECTION) as record:
            record["phase"] = "active"

        self.commands.refresh()

        self.assertEqual(self.store.load(CONNECTION)["key"], key)

    def test_an_offer_that_cannot_be_read_leaves_the_error(self):
        self.failed_connection("unreachable")
        self.offer_reading = mock.Mock(side_effect=Rejected("unreachable"))

        self.assert_refused("unreachable", self.commands.refresh)

        self.assertEqual(self.error_code(), "unreachable")

    def test_the_last_error_goes_when_another_computer_is_chosen(self):
        self.failed_connection()
        self.commands.server("desk")
        self.assertIsNotNone(self.commands.status()["use"]["error"])

        self.commands.server("tower")

        self.assertIsNone(self.commands.status()["use"]["error"])

    def test_the_last_error_goes_when_forgetting(self):
        self.failed_connection()

        self.commands.forget()

        self.assertIsNone(self.commands.status()["use"]["error"])

    def test_input_is_on_until_turned_off(self):
        self.assertIs(self.commands.status()["use"]["input"], True)

        self.commands.input("no")
        self.assertIs(self.commands.status()["use"]["input"], False)
        self.commands.input("yes")

        self.assertIs(self.commands.status()["use"]["input"], True)
        self.assert_refused("invalid_value", self.commands.input, "maybe")


class CommandLineTest(unittest.TestCase):
    def main(self, *argv, commands=None):
        out, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(error):
            code = cli.main(list(argv), commands=commands or (lambda: self.app))
        return code, out.getvalue(), error.getvalue()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = mock.Mock(store=Store(directory.name))
        self.app.status.return_value = {"v": 1}

    def test_success_prints_nothing_but_the_status(self):
        self.assertEqual(self.main("use", "m", "fps", "60"), (0, "", ""))
        self.assertEqual(self.main("input", "no"), (0, "", ""))
        self.app.input.assert_called_once_with("no")
        self.app.use.assert_called_once_with("m", "fps", "60")
        code, out, _ = self.main("status", "--json")
        self.assertEqual((code, json.loads(out)), (0, {"v": 1}))

    def test_wrong_usage_is_an_invalid_value(self):
        for argv in ((), ("nothing",), ("status",), ("connect", "x"), ("lend", "m")):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv), (1, "", "invalid_value\n"))

    def test_an_unexpected_failure_is_internal_and_logged(self):
        self.app.refresh.side_effect = RuntimeError("detail")

        self.assertEqual(self.main("refresh"), (1, "", "internal\n"))
        self.assertIn("detail", (self.app.store.directory / "cli.log").read_text())

    def test_the_program_runs_from_anywhere_through_a_link(self):
        with tempfile.TemporaryDirectory() as directory:
            link = Path(directory, "extend-display")
            link.symlink_to(ROOT / "bin/extend-display")
            Path(directory, "json.py").write_text("raise SystemExit('loaded')")

            done = subprocess.run(
                [sys.executable, "-I", str(link), "nothing"],
                cwd=directory,
                env={"HOME": directory},
                capture_output=True,
                text=True,
            )

        self.assertEqual((done.returncode, done.stderr), (1, "invalid_value\n"))


if __name__ == "__main__":
    unittest.main()
