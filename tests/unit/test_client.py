"""The borrowing supervisor, talking to the real lending session through the codec."""

import os
import tempfile
import unittest
from unittest import mock

from extend_display import Rejected, client, hypr, protocol
from extend_display.borrower import Borrower
from extend_display.connection import CONNECTION, Connection, error_of, expected_settings
from extend_display.desktop import Failed
from extend_display.lender import SESSIONS
from extend_display.screens import DESKTOP, Screens
from extend_display.serving import Session
from extend_display.state import Store

from .borrower_case import Desktop, offered
from .lender_case import Case, Done, KEY, Process, TALL_ID, WIDE_ID

MINE = "9" * 16


class Now:
    def __init__(self, call):
        self.done, self.result, self.error = True, None, None
        try:
            self.result = call()
        except Exception as error:
            self.error = error


class ConnectionTest(Case):
    def setUp(self):
        super().setUp()
        self.lend(WIDE_ID, TALL_ID)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.mine = Borrower(Store(directory.name))
        self.desktop = Desktop()
        self.screens = Screens(self.mine.store, connect=lambda: self.desktop, sleep=lambda _: None)
        self.accepted = True
        self.paired = set()
        self.video = True
        self.pins = []
        self.sunshine_ready = lambda: None
        self.sunshines, self.moonlights = [], []
        self.to_lender, self.to_borrower, self.sent = [], [], []

        self.mine.choose_host("desk")
        self.mine.save_offer("desk", {"name": "desk", "monitors": []})
        self.addCleanup(os.close, self.store.hold(KEY))
        self.lending = self.lending_session()

    def lending_session(self):
        case = self

        class Video:
            def __init__(self, pid):
                pass

            def arriving(self):
                return case.video

        def popen(argv, **options):
            process = Process(argv, 1000 + len(self.moonlights))
            self.moonlights.append(process)
            if argv[1] == "stream":
                ident = len(self.moonlights)
                self.desk.clients.append(
                    hypr.Window(f"0x{ident}", process.pid, "x - Moonlight", 99, 1, False)
                )
            return process

        return Session(
            KEY,
            "192.0.2.7",
            self.lender,
            lambda message: self.to_borrower.append(protocol.encode(message)),
            popen=popen,
            video=Video,
            is_paired=lambda address, port, env: port in self.paired,
            background=Done,
            notify=lambda argv, env: "7\n",
            card_speed=lambda: 1000,
            which=lambda program: f"/usr/bin/{program}",
        )

    def connection(self, *chosen, **changes):
        case = self
        monitors = chosen or (WIDE_ID, TALL_ID)
        current = self.mine.offer("desk")
        if not current["monitors"]:
            offered = [
                {
                    "monitor": key,
                    "name": "x",
                    "settings": {
                        "resolution": [1920, 1080], "rotation": 0, "scale": 1, "fps": 60
                    },
                    "allow_changes": True,
                    "modes": [[1920, 1080, 60.0]],
                }
                for key in (WIDE_ID, TALL_ID)
            ]
            self.mine.save_offer("desk", {"name": "desk", "monitors": offered})
        for key in monitors:
            self.mine.choose(key, "selected", "yes")

        class Api:
            def __init__(self, instance):
                self.instance = instance

            def wait_ready(self):
                case.sunshine_ready()

            def submit_pin(self, pin, name):
                waiting = any(
                    m.poll() is None and f":{self.instance.port}" in m.argv[2]
                    for m in case.moonlights
                )
                if waiting:
                    case.pins.append(pin)
                    case.paired.add(self.instance.port)
                return True if waiting else None

        def popen(argv, **options):
            process = Process(argv, 2000 + len(self.sunshines))
            self.sunshines.append(process)
            return process

        def send(message):
            self.sent.append(message)
            self.to_lender.append(protocol.encode(message))

        record = {"key": MINE, "host": "desk", "phase": "diagnosing", "error": None}
        self.mine.store.save(CONNECTION, record)
        options = {"check_version": lambda: None, "busy": set, **changes}
        return Connection(
            MINE,
            "desk",
            borrower=self.mine,
            screens=self.screens,
            send=send,
            env={},
            clock=self.clock,
            popen=popen,
            api=Api,
            background=Now,
            **options,
        )

    def exchange(self, connection):
        while self.to_lender or self.to_borrower:
            while self.to_lender:
                self.lending.receive(protocol.parse(self.to_lender.pop(0)))
            while self.to_borrower:
                connection.receive("message", protocol.parse(self.to_borrower.pop(0)))

    def run_for(self, connection, seconds, *, lender=True):
        for _ in range(int(seconds / 0.5)):
            self.clock.now += 0.5
            if lender:
                self.lending.tick()
                self.answer()
            connection.tick()
            if lender:
                self.exchange(connection)

    def answer(self):
        request = self.store.load(SESSIONS).get(KEY, {}).get("request")
        if request and request["answer"] is None and self.accepted is not None:
            self.lender.answer(request["id"], self.accepted)

    def connect(self, *chosen, seconds=8, **changes):
        connection = self.connection(*chosen, **changes)
        connection.start()
        self.exchange(connection)
        self.run_for(connection, seconds)
        return connection

    def record(self):
        return self.mine.store.load(CONNECTION)

    def outputs(self):
        return [m.name for m in self.desktop.screens if m.name.startswith("EXTD-")]

    def kinds(self):
        return [m["type"] for m in self.sent if m["type"] != "heartbeat"]

    def assert_ended(self, connection, code, **detail):
        self.assertTrue(connection.done)
        expected = code and error_of(code, **detail)
        self.assertEqual((self.record()["phase"], self.record()["error"]), ("idle", expected))
        self.assertEqual(self.outputs(), [])
        self.assertEqual(self.desktop.positions(), {"eDP-1": (0, 0)})
        self.assertEqual(self.mine.store.load(DESKTOP), {})
        self.assertTrue(all(p.poll() is not None for p in self.sunshines))

    def test_the_first_connection_pairs_before_creating_anything(self):
        connection = self.connect()

        self.assertEqual(self.record()["phase"], "active")
        self.assertEqual(
            self.kinds(),
            ["hello", "preferences", "pair", "pair", "reserve", "show"],
        )
        self.assertEqual(len(self.pins), 2)
        self.assertEqual(self.outputs(), ["EXTD-1", "EXTD-2"])
        self.assertEqual(sum(p.poll() is None for p in self.sunshines), 2)
        self.assertEqual(self.mine.offer("desk")["link_speed"], 1000)
        self.run_for(connection, 30)
        self.assertEqual(self.record()["phase"], "active")

    def test_disconnecting_gives_both_desktops_back(self):
        connection = self.connect()
        self.desktop.open("0xa", "EXTD-1")

        connection.receive("stop")
        self.exchange(connection)

        self.assert_ended(connection, None)
        self.assertEqual(self.desktop.on("0xa"), "eDP-1")
        self.assertTrue(self.lending.done)
        self.assertEqual(self.sent[-1]["type"], "close")

    def port_of(self, monitor):
        return self.mine.instances("desk", [monitor], set(), outputs=["EXTD-1"])[0].port

    def test_a_passing_udp_socket_does_not_move_the_port(self):
        self.connection(WIDE_ID)
        port = self.port_of(WIDE_ID)
        busy = {("udp", port + 9)}

        connection = self.connect(WIDE_ID, seconds=3, busy=lambda: busy)
        self.assertEqual(self.kinds(), ["hello", "preferences"])
        self.assertIn("heartbeat", [m["type"] for m in self.sent])
        busy.clear()
        self.run_for(connection, 8)

        self.assertEqual(self.record()["phase"], "active")
        self.assertEqual(self.port_of(WIDE_ID), port)

    def test_a_udp_socket_that_stays_gets_the_screen_another_port(self):
        self.connection(WIDE_ID)
        port = self.port_of(WIDE_ID)

        with self.assertLogs("extend_display.borrower", "WARNING"):
            self.connect(WIDE_ID, seconds=12, busy=lambda: {("udp", port + 9)})

        self.assertEqual(self.record()["phase"], "active")
        self.assertNotEqual(self.port_of(WIDE_ID), port)

    def test_nothing_is_created_when_nobody_accepts(self):
        self.accepted = None

        connection = self.connect(seconds=61)

        self.assert_ended(connection, "pair_timeout")
        self.assertNotIn("create", [entry[0] for entry in self.desktop.log])

    def test_a_refusal_is_reported(self):
        self.accepted = False

        connection = self.connect()

        self.assert_ended(connection, "pair_rejected", monitor=WIDE_ID)

    def test_a_choice_made_before_the_lender_locked_it_is_not_asked_for(self):
        connection = self.connection(WIDE_ID)
        self.mine.choose(WIDE_ID, "resolution", "1280x720")
        self.lender.lend(WIDE_ID, "allow_changes", "no")

        connection.start()
        self.exchange(connection)

        self.run_for(connection, 8)
        self.assertEqual(self.record()["phase"], "active")
        self.assertEqual(self.sent[1]["monitors"][0]["choices"], {})

    def test_a_monitor_in_use_says_who_has_it(self):
        with self.store.update(SESSIONS) as sessions:
            sessions["2" * 16] = {"name": "tower", "reservations": [[WIDE_ID, 1e9]]}
        self.addCleanup(os.close, self.store.hold("2" * 16))

        connection = self.connect(WIDE_ID)

        self.assert_ended(connection, "in_use", monitor=WIDE_ID, holder="tower")
        self.assertEqual(self.sunshines, [])

    def test_taking_a_monitor_back_ends_the_connection(self):
        connection = self.connect()

        self.lender.reclaim(TALL_ID)
        self.run_for(connection, 1)

        self.assert_ended(connection, "reclaimed", monitor=TALL_ID)

    def test_video_that_stops_ends_the_connection(self):
        connection = self.connect()

        self.video = False
        self.run_for(connection, 13)

        self.assert_ended(connection, "video_lost")

    def test_a_silent_lender_ends_the_connection(self):
        connection = self.connect()

        self.run_for(connection, 11, lender=False)

        self.assert_ended(connection, "link_lost")

    def test_a_closed_channel_ends_the_connection(self):
        connection = self.connect()

        connection.receive("eof")

        self.assert_ended(connection, "link_lost")

    def test_sunshine_dying_ends_the_connection(self):
        connection = self.connect()

        self.sunshines[-1].returncode = 1
        with self.assertLogs("extend_display.connection", "ERROR"):
            connection.tick()

        self.assert_ended(connection, "internal")

    def test_a_sunshine_that_does_not_answer_is_not_taken_for_ready(self):
        def silent():
            raise Failed("Sunshine did not answer in time")

        self.sunshine_ready = silent

        with self.assertLogs("extend_display.connection", "ERROR"):
            connection = self.connect(WIDE_ID)

        self.assert_ended(connection, "internal")
        self.assertNotIn("pair", self.kinds())

    def test_a_reservation_without_a_requested_monitor_is_refused(self):
        connection = self.connection()
        connection.start()
        parse = protocol.parse

        def incomplete(line):
            message = parse(line)
            if message["type"] == "reserved":
                del message["monitors"][1]
            return message

        with mock.patch.object(protocol, "parse", incomplete):
            self.exchange(connection)
            self.run_for(connection, 8)

        self.assert_ended(connection, "bad_message")
        self.assertNotIn("create", [entry[0] for entry in self.desktop.log])

    def test_a_display_that_cannot_be_made_is_cleaned_up(self):
        self.desktop.broken = {"create_output"}

        with self.assertLogs("extend_display.connection", "ERROR"):
            connection = self.connect()

        self.assert_ended(connection, "internal")

    def test_a_reload_while_active_lays_out_again(self):
        connection = self.connect()
        expected = self.desktop.positions()
        self.desktop.log.clear()

        connection.receive("reload")

        self.assertEqual(self.desktop.positions(), expected)
        self.assertIn("place", [entry[0] for entry in self.desktop.log])

    def test_a_display_of_another_size_than_asked_is_never_created(self):
        connection = self.connection(WIDE_ID)
        connection.start()
        parse = protocol.parse

        def hostile(line):
            message = parse(line)
            if message["type"] == "reserved":
                message["monitors"][0]["settings"] |= {"resolution": [16384, 16384]}
            return message

        with mock.patch.object(protocol, "parse", hostile):
            self.exchange(connection)
            self.run_for(connection, 8)

        self.assert_ended(connection, "invalid_value", field="settings", monitor=WIDE_ID)
        self.assertNotIn("create", [entry[0] for entry in self.desktop.log])

    def test_ssh_ending_before_the_offer_means_unreachable(self):
        connection = self.connection()
        connection.start()

        connection.receive("eof")

        self.assert_ended(connection, "unreachable")

    def test_a_channel_that_cannot_be_written_to_before_the_offer_too(self):
        connection = self.connection()

        def broken(message):
            raise Failed("broken pipe")

        connection._send_message = broken
        connection.start()

        self.assert_ended(connection, "unreachable")

    def test_a_heartbeat_already_queued_survives_a_stall(self):
        connection = self.connect()
        self.clock.now += 30

        heartbeat = {"v": 1, "type": "heartbeat", "video": [WIDE_ID, TALL_ID]}
        connection.receive("message", {**heartbeat, "session": self.sent[0]["session"]})
        connection.tick()

        self.assertEqual(self.record()["phase"], "active")

    def test_pins_are_not_written_down(self):
        self.connect()

        saved = "".join(p.read_text() for p in self.mine.store.directory.rglob("*") if p.is_file())
        for pin in self.pins:
            self.assertNotIn(f'"{pin}"', saved)


class ExpectedSettings(unittest.TestCase):
    def test_the_choices_over_the_lenders_values(self):
        wanted = expected_settings(offered(), {"resolution": [1600, 900]})
        self.assertEqual(
            wanted, {"resolution": [1600, 900], "rotation": 0, "scale": 1, "fps": 60}
        )

    def test_choices_the_lender_does_not_allow_are_left_out(self):
        wanted = expected_settings(offered(allow_changes=False), {"resolution": [1600, 900]})
        self.assertEqual(wanted, offered()["settings"])

    def test_values_out_of_range_are_expected_from_nobody(self):
        for allow in (True, False):
            entry = offered(allow_changes=allow)
            entry["settings"] |= {"resolution": [16384, 16384]}
            with self.subTest(allow=allow):
                self.assertIsNone(expected_settings(entry, {}))


class UnitTest(unittest.TestCase):
    def test_the_unit_cleans_up_however_it_ends_and_signals_only_the_supervisor(self):
        argv = client.unit_argv(MINE, {"PATH": "/usr/bin", "SECRET": "x"}, python="python3")

        self.assertIn(f"--unit=extend-display-use-{MINE}.service", argv)
        self.assertIn("--property=KillMode=mixed", argv)
        self.assertIn(
            f"--property=ExecStopPost=python3 -P -m extend_display.client cleanup {MINE}", argv
        )
        self.assertEqual(argv[-3:], ["extend_display.client", "run", MINE])
        self.assertNotIn("x", [word.split("=")[-1] for word in argv])

    def test_only_a_key_names_a_unit(self):
        with self.assertRaises(ValueError):
            client.unit_name("../x")

    def test_the_first_error_is_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            store.save(CONNECTION, {"key": MINE, "phase": "active", "error": None})

            client.record_end(store, "0" * 16, "internal")
            self.assertEqual(store.load(CONNECTION)["phase"], "active")
            client.record_end(store, MINE, "internal")
            client.record_end(store, MINE, "link_lost")

            self.assertEqual(store.load(CONNECTION)["error"], error_of("internal"))


class OfferTest(unittest.TestCase):
    def read(self, answers, **options):
        """What `read_offer` makes of a lender that says `answers` to the hello."""
        read, write = os.pipe()
        reader, self.peer = os.fdopen(read, "rb"), os.fdopen(write, "wb")
        self.written = []
        case = self

        class Input:
            def write(self, line):
                message = protocol.parse(line)
                case.written.append(message["type"])
                if message["type"] == "hello":
                    for answer in answers:
                        head = {"v": 1, "session": message["session"]}
                        case.peer.write(protocol.encode({**head, **answer}))
                    if answers is not None and not options:
                        case.peer.close()

            def flush(self):
                pass

            def close(self):
                pass

        process = mock.Mock(stdin=Input(), stdout=reader)
        process.kill.side_effect = lambda: self.peer.closed or self.peer.close()
        self.addCleanup(reader.close)
        return client.read_offer("desk", popen=lambda argv, **o: process, **options)

    def assert_refused(self, code, answers, **options):
        with self.assertRaises(Rejected) as refused:
            self.read(answers, **options)
        self.assertEqual(refused.exception.code, code)

    def test_the_offer_is_read_and_the_session_closed(self):
        offer = self.read(
            [{"type": "heartbeat", "video": []}, {"type": "offer", "name": "d", "monitors": []}]
        )

        self.assertEqual((offer["name"], self.written), ("d", ["hello", "close"]))

    def test_an_error_is_passed_on(self):
        self.assert_refused("no_graphical_session", [{"type": "error", "code": "no_graphical_session"}])

    def test_ssh_ending_before_the_offer_means_unreachable(self):
        self.assert_refused("unreachable", [])

    def test_a_lender_that_says_nothing_is_given_up_on(self):
        self.assert_refused("reply_timeout", [], timeout=0.05)


if __name__ == "__main__":
    unittest.main()
