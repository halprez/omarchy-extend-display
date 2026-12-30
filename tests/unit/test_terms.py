import json
import tempfile
import unittest
from pathlib import Path

from extend_display import Rejected, terms
from extend_display.settings import Overrides

from .lender_case import WIDE_ID, monitor


class PureRulesTest(unittest.TestCase):
    def test_only_identifiable_physical_monitors_can_be_lent(self):
        screens = [
            monitor(),
            monitor("Twin", "DP-3"),
            monitor("Twin", "DP-4"),
            monitor("", "DP-5"),
            monitor("Virtual", "EXTD-1"),
            monitor("Other", "HEADLESS-2"),
        ]

        self.assertEqual(list(terms.lendable(screens)), [WIDE_ID])

    def test_nothing_is_lent_unless_chosen(self):
        for entry in (None, [], {}, {"lent": "yes"}):
            self.assertFalse(terms.lending_of(monitor(), entry).lent)
        self.assertTrue(terms.lending_of(monitor(), {"lent": True}).allow_changes)

    def test_damaged_acceptances_are_ignored(self):
        good = {"id": "a", "name": "laptop"}
        stored = {"good": good, "text": "yes", "nameless": {"id": "b"}}

        self.assertEqual(terms.acceptances(stored), {"good": good})

    def test_a_rotation_is_set_again_unless_somebody_chose_another(self):
        for current, allowed in ((0, True), (1, True), (2, False), (3, False), (4, False)):
            with self.subTest(current=current):
                self.assertEqual(terms.can_reapply(current, original=0, ours=1), allowed)

    def test_stored_defaults_that_no_longer_fit_are_ignored(self):
        for defaults in ({"rotation": 45}, {"colour": 1}, 7):
            lending = terms.lending_of(monitor(), {"defaults": defaults})
            self.assertEqual(lending.defaults, Overrides())

    def test_command_values(self):
        self.assertIs(terms.parse_value("lent", "no"), False)
        self.assertEqual(terms.parse_value("resolution", "1600x900"), [1600, 900])
        self.assertEqual(terms.parse_value("rotation", "90"), 90)
        self.assertEqual(terms.parse_value("scale", "1.25"), 1.25)
        self.assertIsNone(terms.parse_value("fps", "default"))
        for key, text in (("lent", "default"), ("resolution", "big"), ("colour", "1")):
            with self.assertRaises(Rejected):
                terms.parse_value(key, text)

    def test_rotating_keeps_a_flipped_monitor_flipped(self):
        self.assertEqual(terms.transform_for(0, 270), 3)
        self.assertEqual(terms.transform_for(5, 180), 6)

    def test_the_request_waiting_longest_is_shown(self):
        sessions = {
            "late": {"request": {"expires": 90, "answer": None}},
            "early": {"request": {"expires": 80, "answer": None}},
            "answered": {"request": {"expires": 70, "answer": True}},
            "expired": {"request": {"expires": 10, "answer": None}},
            "quiet": {},
        }

        self.assertEqual(terms.pending_request(sessions, 50)[0], "early")
        self.assertIsNone(terms.pending_request(sessions, 95))

    def test_text_for_the_wire_has_no_control_characters(self):
        self.assertEqual(terms.clean_text("a\n\u202eb" + "c" * 200), "ab" + "c" * 126)
        self.assertEqual(terms.clean_text("\n"), "?")


class CardSpeedTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.net = Path(directory.name)
        for name, extra, speed in (
            ("tun0", [], "10"),
            ("wlan0", ["device", "wireless"], "300"),
            ("eth0", ["device"], "1000"),
        ):
            (self.net / name).mkdir()
            (self.net / name / "speed").write_text(speed)
            for folder in extra:
                (self.net / name / folder).mkdir()

    def speed(self, *devices):
        routes = [{"dev": dev, "metric": metric} for metric, dev in enumerate(devices)]
        return terms.card_speed(run=lambda argv: json.dumps(routes), sys_net=self.net)

    def test_is_that_of_the_wired_card_behind_the_default_route(self):
        self.assertEqual(self.speed("tun0", "wlan0", "eth0"), 1000)

    def test_is_unknown_without_a_wired_default_route(self):
        self.assertIsNone(self.speed("tun0", "wlan0"))
        self.assertIsNone(self.speed())


class OwedRotations(unittest.TestCase):
    def test_the_original_is_inherited_only_while_the_monitor_is_still_as_owed(self):
        for current, owed, expected in (
            (1, (0, 1), 0),  # still as we left it
            (0, (0, 1), 0),
            (2, (0, 1), 2),  # somebody turned it since
            (1, None, 1),
        ):
            with self.subTest(current=current, owed=owed):
                self.assertEqual(terms.original_transform(current, owed), expected)

    def test_a_monitor_is_gone_after_more_than_five_seconds(self):
        self.assertFalse(terms.monitor_gone(100, 105))
        self.assertTrue(terms.monitor_gone(100, 105.1))

