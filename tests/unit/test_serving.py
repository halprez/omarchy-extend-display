import os
from dataclasses import replace
from unittest import mock

from extend_display import Rejected, hypr, protocol
from extend_display.desktop import Failed
from extend_display.lender import SESSIONS
from extend_display.serving import Session

from .lender_case import Case, Done, KEY, OTHER, Process, SESSION, TALL_ID, WIDE_ID


ADDRESS = "192.0.2.7"
ELSEWHERE = "192.0.2.8"


def answers(sent):
    return [m["type"] for m in sent if m["type"] != "heartbeat"]


class SessionTest(Case):
    def setUp(self):
        super().setUp()
        self.lend(WIDE_ID, TALL_ID)
        self.sent, self.processes, self.notified = [], [], []
        self.paired = False
        self.video = True
        self.card_speed = None
        self.moonlight = "/usr/bin/moonlight"
        self.language = "en"
        self.lender.accept(ADDRESS, "laptop")
        self.session = self.start(KEY)

    def start(self, key, sent=None, address=ADDRESS):
        sent = self.sent if sent is None else sent
        case = self

        class Video:
            def __init__(self, pid):
                pass

            def arriving(self):
                return case.video

        def popen(argv, **options):
            process = Process(argv, 1000 + len(self.processes))
            self.processes.append(process)
            return process

        self.addCleanup(os.close, self.store.hold(key))
        return Session(
            key,
            address,
            self.lender,
            lambda message: sent.append(protocol.parse(protocol.encode(message))),
            popen=popen,
            video=Video,
            is_paired=lambda address, port, env: self.paired,
            background=Done,
            notify=lambda argv, env: self.notified.append(argv) or "7\n",
            card_speed=lambda: self.card_speed,
            which=lambda program: self.moonlight,
            language=lambda: self.language,
        )

    def say(self, kind, session=None, sid=SESSION, **fields):
        (session or self.session).receive({"v": 1, "type": kind, "session": sid, **fields})

    def hello(self):
        self.say("hello", name="laptop")

    def reserve(self, ident=WIDE_ID, **choices):
        self.say("reserve", monitors=[{"monitor": ident, "choices": choices}])

    def show(self, ident=WIDE_ID):
        self.say("show", monitors=[{"monitor": ident, "port": 48089}])

    def open_window(self, process):
        self.desk.clients.append(
            hypr.Window("0xa1", process.pid, "desk - Moonlight", 99, 1, False)
        )

    def connect(self, **choices):
        self.hello()
        self.reserve(**choices)
        self.show()
        self.open_window(self.processes[-1])
        self.wait(1)
        self.wait(1)

    def wait(self, seconds):
        self.clock.now += seconds
        self.say("heartbeat", video=[])
        self.session.tick()

    def last(self, kind):
        return next(m for m in reversed(self.sent) if m["type"] == kind)

    def kinds(self):
        return [m["type"] for m in self.sent]

    def stranger(self):
        """Nobody has accepted the borrower here."""
        for computer in self.known():
            self.lender.revoke(computer["id"])

    def known(self):
        return self.lender.status()["known"]

    def pair(self, ident=WIDE_ID, session=None):
        self.say("pair", session, monitor=ident, port=48089, pin="1234")
        (session or self.session).tick()

    def accept_and_pair(self):
        self.lender.answer(self.lender.status()["request"]["id"], True)
        self.session.tick()
        self.paired = True
        self.wait(2)

    def assert_ended(self, kind, code):
        self.assertTrue(self.session.done)
        self.assertEqual((self.sent[-1]["type"], self.sent[-1]["code"]), (kind, code))
        self.assertEqual(self.store.load(SESSIONS), {})
        self.assertTrue(all(p.poll() is not None for p in self.processes))

    def test_the_offer_tells_the_card_speed_only_when_it_is_known(self):
        self.hello()
        self.assertNotIn("link_speed", self.sent[-1])
        self.card_speed = 100
        sent = []
        self.say("hello", self.start(OTHER, sent), sid="b" * 32, name="other")
        self.assertEqual(sent[-1]["link_speed"], 100)

    def test_only_lent_monitors_are_offered(self):
        self.lender.lend(TALL_ID, "lent", "no")

        self.hello()

        self.assertEqual([m["monitor"] for m in self.last("offer")["monitors"]], [WIDE_ID])

    def test_a_locked_setting_is_refused(self):
        self.lender.lend(WIDE_ID, "allow_changes", "no")
        self.hello()

        self.say("preferences", monitors=[{"monitor": WIDE_ID, "choices": {"fps": 30}}])

        self.assert_ended("error", "locked")

    def test_preferences_reserve_nothing(self):
        self.hello()

        self.say("preferences", monitors=[{"monitor": WIDE_ID, "choices": {"fps": 30}}])

        self.assertEqual(self.last("accepted")["monitors"][0]["settings"]["fps"], 30)
        self.assertEqual(self.lender.holders(), {})

    def test_a_reserved_monitor_is_refused_to_another_computer(self):
        self.hello()
        self.reserve()
        sent = []
        self.lender.accept(ELSEWHERE, "other")
        second = self.start(OTHER, sent, address=ELSEWHERE)
        self.say("hello", second, "b" * 32, name="other")

        self.say(
            "reserve", second, "b" * 32, monitors=[{"monitor": WIDE_ID, "choices": {}}]
        )

        self.assertEqual((sent[-1]["code"], sent[-1]["holder"]), ("in_use", "laptop"))
        self.assertEqual(self.lender.holders(), {WIDE_ID: "laptop"})
        self.assertFalse(self.session.done)

    def test_the_reservation_lasts_while_the_session_does(self):
        self.hello()
        self.reserve()

        for _ in range(8):
            self.wait(2)

        self.assertEqual(self.lender.holders(), {WIDE_ID: "laptop"})

    def test_pairing_waits_for_a_person_to_accept(self):
        self.stranger()
        self.hello()
        self.say("pair", monitor=WIDE_ID, port=48089, pin="1234")
        self.session.tick()
        self.session.tick()
        request = self.lender.status()["request"]
        self.assertEqual(request["name"], "laptop")
        self.assertEqual(len(self.notified), 1)
        self.assertEqual(self.processes, [])

        self.lender.answer(request["id"], True)
        self.session.tick()
        self.assertEqual(self.processes[0].argv[:2], ["moonlight", "pair"])
        self.paired = True
        self.wait(2)

        self.assertIn("paired", self.kinds())
        self.assertIsNotNone(self.processes[0].poll())
        self.assertIsNone(self.lender.status()["request"])
        self.assertEqual([c["name"] for c in self.known()], ["laptop"])

    def test_the_notification_goes_once_nobody_waits_for_an_answer(self):
        for end in ("accepted", "refused", "cancelled"):
            with self.subTest(end=end):
                self.setUp()
                self.stranger()
                self.hello()
                self.say("pair", monitor=WIDE_ID, port=48089, pin="1234")
                self.session.tick()
                self.session.tick()
                self.assertEqual(len(self.notified), 1)

                if end == "cancelled":
                    self.say("close")
                else:
                    request = self.lender.status()["request"]
                    self.lender.answer(request["id"], end == "accepted")
                    self.session.tick()

                self.assertEqual(len(self.notified), 2)
                self.assertEqual(self.notified[1][0], "gdbus")
                self.assertEqual(self.notified[1][-1], "7")

    def test_an_accepted_computer_that_is_already_paired_asks_nobody(self):
        self.paired = True
        self.hello()

        self.say("pair", monitor=WIDE_ID, port=48089, pin="1234")
        self.session.tick()

        self.assertIn("paired", self.kinds())
        self.assertEqual((self.notified, self.processes), ([], []))

    def test_an_accepted_computer_pairs_a_new_monitor_without_asking(self):
        self.hello()

        self.pair(TALL_ID)
        self.paired = True
        self.wait(2)

        self.assertEqual(self.processes[0].argv[:2], ["moonlight", "pair"])
        self.assertEqual(self.notified, [])
        self.assertIn("paired", self.kinds())

    def test_a_paired_stranger_is_still_asked_about(self):
        self.stranger()
        self.paired = True
        self.hello()

        self.pair()

        self.assertNotIn("paired", self.kinds())
        self.lender.answer(self.lender.status()["request"]["id"], True)
        self.session.tick()
        self.assertIn("paired", self.kinds())
        self.assertEqual(self.processes, [])
        self.assertEqual(len(self.known()), 1)

    def test_a_computer_that_forgot_us_is_asked_about_again(self):
        self.say("hello", name="laptop", forgotten=True)

        self.pair()

        self.assertIsNotNone(self.lender.status()["request"])
        self.assertEqual((self.processes, self.known()), ([], []))
        self.accept_and_pair()
        self.assertIn("paired", self.kinds())
        self.assertEqual(len(self.known()), 1)

    def test_a_revoked_computer_is_taken_its_monitors_and_asked_about_again(self):
        self.connect()

        self.stranger()
        self.session.tick()

        self.assertEqual(self.last("reclaim")["monitor"], WIDE_ID)
        self.assertIsNotNone(self.processes[0].poll())
        self.assertEqual(self.lender.holders(), {})
        self.paired = True
        self.pair()
        self.assertIsNotNone(self.lender.status()["request"])

    def test_nothing_is_reserved_for_a_computer_nobody_accepted(self):
        self.stranger()
        self.hello()

        self.reserve()

        self.assert_ended("error", "pair_rejected")

    def test_a_refused_pairing_ends_the_session(self):
        self.stranger()
        self.hello()
        self.say("pair", monitor=WIDE_ID, port=48089, pin="1234")
        self.session.tick()

        self.lender.answer(self.lender.status()["request"]["id"], False)
        self.session.tick()

        self.assert_ended("error", "pair_rejected")
        self.assertEqual(self.known(), [])

    def test_an_unanswered_pairing_expires(self):
        self.stranger()
        self.hello()
        self.say("pair", monitor=WIDE_ID, port=48089, pin="1234")

        for _ in range(31):
            self.wait(2)

        self.assert_ended("error", "pair_timeout")
        self.assertEqual((self.processes, self.known()), ([], []))

    def test_shown_once_the_window_is_placed_and_video_arrives(self):
        self.video = False
        self.connect()
        self.assertNotIn("shown", self.kinds())
        window = self.desk.clients[0]
        self.assertEqual((window.monitor, window.fullscreen), (1, True))

        self.video = True
        self.wait(1)
        self.wait(2)

        self.assertIn("shown", self.kinds())
        self.assertEqual(self.last("heartbeat")["video"], [WIDE_ID])
        self.assertIn("192.0.2.7:48089", self.processes[0].argv)

    def test_a_chosen_rotation_lasts_as_long_as_the_session(self):
        self.connect(rotation=90)
        self.assertEqual(self.desk.screens[0].transform, 1)
        self.assertIn("1080x1920", self.processes[0].argv)

        self.say("close")

        self.assertEqual(self.desk.screens[0].transform, 0)
        self.assertEqual(self.store.load(SESSIONS), {})
        self.assertIsNotNone(self.processes[0].poll())

    def test_no_stream_window_in_time(self):
        self.hello()
        self.reserve()
        self.show()

        for _ in range(8):
            self.wait(2)

        self.assert_ended("error", "show_timeout")

    def test_moonlight_that_exits_before_showing(self):
        self.hello()
        self.reserve()
        self.show()
        self.processes[0].returncode = 1

        self.session.tick()

        self.assert_ended("error", "show_timeout")

    def test_showing_what_was_not_reserved_is_refused(self):
        self.hello()

        self.show()

        self.assert_ended("error", "not_lent")

    def test_video_that_stops_ends_moonlight_and_the_session(self):
        self.connect()
        self.video = False

        for _ in range(4):
            self.wait(2)
        self.assertFalse(self.session.done)
        self.wait(4)

        self.assert_ended("close", "video_lost")

    def test_silence_ends_the_session(self):
        self.connect(rotation=90)
        self.clock.now += 11

        self.session.tick()

        self.assert_ended("close", "link_lost")
        self.assertEqual(self.desk.screens[0].transform, 0)

    def test_end_of_input_cleans_up_in_silence(self):
        self.connect()
        sent = len(self.sent)

        self.session.receive(None)

        self.assertEqual(len(self.sent), sent)
        self.assertEqual(self.store.load(SESSIONS), {})
        self.assertIsNotNone(self.processes[0].poll())

    def test_reclaiming_takes_back_one_monitor(self):
        self.connect(rotation=90)

        self.lender.reclaim(WIDE_ID)
        self.session.tick()

        self.assertEqual(self.last("reclaim")["monitor"], WIDE_ID)
        self.assertIsNotNone(self.processes[0].poll())
        self.assertEqual(self.desk.screens[0].transform, 0)
        self.assertEqual(self.lender.holders(), {})
        self.assertFalse(self.session.done)

    def test_a_bad_message_ends_the_session(self):
        self.hello()

        self.session.receive(Rejected("bad_message"))

        self.assert_ended("error", "bad_message")

    def test_another_session_id_is_refused(self):
        self.hello()

        self.say("heartbeat", sid="b" * 32, video=[])

        self.assert_ended("error", "bad_message")

    def reconnect(self, address=ADDRESS):
        """The same computer again while its earlier session still holds the monitor."""
        self.lender.lend(WIDE_ID, "allow_changes", "yes")
        sent = []
        second = self.start(OTHER, sent, address=address)
        self.say("hello", second, "b" * 32, name="laptop")
        choices = [{"monitor": WIDE_ID, "choices": {}}]
        self.say("preferences", second, "b" * 32, monitors=choices)
        self.say("reserve", second, "b" * 32, monitors=choices)
        return second, sent

    def test_reconnecting_at_once_waits_for_the_earlier_session(self):
        self.connect(rotation=90)

        second, sent = self.reconnect()

        offered = sent[0]["monitors"][0]
        self.assertNotIn("holder", offered)
        self.assertEqual(offered["settings"]["rotation"], 0)  # as it will be given back
        self.assertEqual(answers(sent), ["offer", "accepted"])
        self.say("close")
        second.tick()
        reserved = next(m for m in sent if m["type"] == "reserved")
        self.assertEqual(reserved["monitors"][0]["settings"]["rotation"], 0)

    def test_an_earlier_session_that_does_not_finish_is_in_use_after_a_few_seconds(self):
        self.hello()
        self.reserve()
        second, sent = self.reconnect()

        for seconds in (4, 2):
            self.assertEqual(answers(sent)[-1], "accepted")
            self.clock.now += seconds
            second.tick()

        self.assertEqual(sent[-1]["code"], "in_use")

    def test_a_monitor_in_use_that_goes_away_ends_the_session(self):
        self.connect(rotation=90)
        gone = self.desk.screens.pop(0)

        self.wait(2)
        self.wait(4)
        self.assertFalse(self.session.done)
        self.wait(2)

        self.assertTrue(self.session.done)
        self.assertEqual((self.sent[-1]["code"], self.sent[-1]["monitor"]), ("monitor_gone", WIDE_ID))
        self.desk.screens.insert(0, gone)
        self.lender.cleanup(KEY)  # the unit's ExecStopPost, or the next reconcile
        self.assertEqual(self.desk.screens[0].transform, 0)

    def test_a_monitor_that_vanishes_for_a_moment_is_tolerated_and_gets_its_window_back(self):
        self.connect()
        gone = self.desk.screens.pop(0)
        self.wait(2)
        self.wait(2)
        self.desk.screens.insert(0, gone)
        self.desk.move_window("0xa1", monitor="DP-2")

        for _ in range(5):
            self.wait(2)

        self.assertFalse(self.session.done)
        self.assertEqual(self.desk.clients[0].monitor, 1)

    def test_two_monitors_that_cannot_be_told_apart_end_it(self):
        self.connect()
        self.desk.screens.append(replace(self.desk.screens[0], name="DP-9", id=9))

        for _ in range(5):
            self.wait(2)

        self.assertEqual(self.sent[-1]["code"], "monitor_gone")

    def test_each_absence_of_a_monitor_is_timed_on_its_own(self):
        self.connect()

        for _ in range(2):
            gone = self.desk.screens.pop(0)
            self.wait(2)
            self.wait(2)
            self.desk.screens.insert(0, gone)
            self.wait(2)
            self.wait(2)

        self.assertFalse(self.session.done)

    def test_hyprland_failing_while_a_monitor_is_looked_for_ends_nothing(self):
        self.connect()
        answer = self.desk.monitors
        self.desk.monitors = mock.Mock(side_effect=Failed("hyprctl timed out"))

        with self.assertLogs("extend_display.serving", "WARNING"):
            self.wait(2)
        self.desk.monitors = answer
        self.wait(2)

        self.assertFalse(self.session.done)

    def test_a_hyprland_that_hangs_holds_back_neither_heartbeat_nor_reservation(self):
        self.hello()
        monitors = (WIDE_ID, TALL_ID)
        self.say("reserve", monitors=[{"monitor": m, "choices": {}} for m in monitors])
        self.say("show", monitors=[{"monitor": m, "port": 48089} for m in monitors])
        asked = []

        def hang():
            asked.append(self.kinds()[-1])
            self.clock.now += 5
            raise Failed("hyprctl timed out")

        self.desk.monitors = hang

        with self.assertLogs("extend_display.serving", "WARNING"):
            self.session.tick()

        self.assertEqual(asked, ["heartbeat"])  # once for all monitors, after the heartbeat

    def test_nothing_follows_the_close_of_a_reservation_that_ran_out(self):
        self.connect()
        with self.store.update(SESSIONS) as sessions:
            sessions[KEY]["reservations"] = []

        self.wait(2)

        self.assert_ended("close", "link_lost")

    def test_without_moonlight_nobody_is_asked(self):
        self.stranger()
        self.moonlight = None
        self.hello()

        self.pair()

        self.assert_ended("error", "no_moonlight")
        self.assertEqual(self.notified, [])

    def test_the_notification_speaks_the_language_of_this_computer(self):
        self.stranger()
        self.language = "es"
        self.say("hello", name="<b>laptop</b>")

        self.pair()

        self.assertTrue(
            self.notified[0][-1].startswith("&lt;b&gt;laptop&lt;/b&gt; quiere usar tus pantallas.")
        )

    def test_a_monitor_whose_mode_cannot_be_lent_is_left_out_of_the_offer(self):
        wide = self.desk.screens[0]
        self.desk.screens[0] = replace(wide, resolution=(5120, 1440))

        self.hello()

        self.assertEqual([m["monitor"] for m in self.last("offer")["monitors"]], [TALL_ID])
