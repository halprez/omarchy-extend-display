import tempfile
import unittest
from pathlib import Path

from extend_display import Rejected, ports
from extend_display.borrower import (
    Borrower,
    allowed_choices,
    assign_port,
    busy_ports,
    changed,
    effective,
    fps_options,
    hosts_in,
    passing_collision,
    reordered,
    selected,
    slow_link,
    within_limits,
)
from extend_display.state import Store

from .borrower_case import offer, offered
from .lender_case import TALL_ID, WIDE_ID


class SshHostsTest(unittest.TestCase):
    def test_patterns_and_options_are_not_suggested(self):
        config = """
        # Host commented
        Host desk laptop  # trailing
        Host *.example.org !bad -oProxyCommand=x
        host=tower
        Host *
          HostName 192.0.2.1
        Host desk
        """

        self.assertEqual(hosts_in(config), ["desk", "laptop", "tower"])


class ChoicesTest(unittest.TestCase):
    def assert_refused(self, code, field, *arguments):
        with self.assertRaises(Rejected) as refused:
            changed(*arguments)
        self.assertEqual((refused.exception.code, refused.exception.field), (code, field))

    def test_each_key_is_parsed(self):
        for key, text, value in (
            ("selected", "yes", True),
            ("side", "above", "above"),
            ("order", "2", 2),
            ("resolution", "1600x900", [1600, 900]),
            ("rotation", "90", 90),
            ("scale", "1.25", 1.25),
            ("fps", "75", 75),
        ):
            with self.subTest(key):
                self.assertEqual(changed(offered(), {}, key, text), {key: value})

    def test_default_drops_a_choice(self):
        for key in ("selected", "side", "order", "fps"):
            with self.subTest(key):
                self.assertEqual(changed(offered(), {key: 1, "scale": 2}, key, "default"), {"scale": 2})

    def test_values_out_of_range_are_refused(self):
        for key, text in (
            ("selected", "maybe"),
            ("side", "behind"),
            ("order", "-1"),
            ("order", "99"),
            ("fps", "500"),
            ("rotation", "45"),
            ("resolution", "big"),
            ("colour", "red"),
        ):
            with self.subTest(key, text=text):
                self.assert_refused("invalid_value", key, offered(), {}, key, text)

    def test_a_locked_monitor_refuses_another_value(self):
        locked = offered(allow_changes=False)

        self.assert_refused("locked", "resolution", locked, {}, "resolution", "1280x720")
        self.assertEqual(changed(locked, {}, "fps", "60"), {"fps": 60})
        self.assertEqual(changed(locked, {}, "side", "left"), {"side": "left"})

    def test_stored_settings_are_not_asked_of_a_monitor_that_stopped_allowing_them(self):
        stored = {"resolution": [1600, 900], "side": "left"}

        self.assertEqual(allowed_choices(offered(), stored), {"resolution": [1600, 900]})
        self.assertEqual(allowed_choices(offered(allow_changes=False), stored), {})
        self.assertEqual(effective(offered(allow_changes=False), stored)["resolution"], [1920, 1080])

    def test_a_stored_value_that_is_no_longer_valid_is_dropped(self):
        self.assertEqual(allowed_choices(offered(), {"fps": 144, "scale": 2}), {"scale": 2})

    def test_an_offer_outside_our_ranges_is_shown_as_it_is(self):
        strange = offered()
        strange["settings"]["resolution"] = [16000, 16000]

        self.assertEqual(effective(strange, {})["resolution"], [16000, 16000])

    def test_faster_rates_come_from_the_offered_modes(self):
        self.assertEqual(fps_options(offered()), [30, 60, 75])

    def test_chosen_monitors_go_from_the_own_screen_outwards(self):
        monitors = offer()["monitors"]
        both = {WIDE_ID: {"selected": True}, TALL_ID: {"selected": True}}

        self.assertEqual(selected(monitors, {}), [])
        self.assertEqual(selected(monitors, both), [WIDE_ID, TALL_ID])
        both[TALL_ID]["order"] = 0
        both[WIDE_ID]["order"] = 1
        self.assertEqual(selected(monitors, both), [TALL_ID, WIDE_ID])


class OrderTest(unittest.TestCase):
    OFFERED = [offered("a"), offered("b"), offered("c")]

    def order(self, choices, monitor, position):
        return selected(self.OFFERED, reordered(self.OFFERED, choices, monitor, position))

    def test_one_change_puts_the_screen_there_and_moves_the_others(self):
        both = {"a": {"selected": True}, "c": {"selected": True}}
        for monitor, position, expected in (
            ("c", 0, ["c", "a"]),
            ("a", 1, ["c", "a"]),
            ("a", 0, ["a", "c"]),
            ("c", 9, ["a", "c"]),
        ):
            with self.subTest(monitor=monitor, position=position):
                self.assertEqual(self.order(both, monitor, position), expected)

    def test_no_two_screens_keep_the_same_place(self):
        choices = reordered(self.OFFERED, {"c": {"selected": True, "side": "left"}}, "c", 0)

        self.assertEqual({key: value["order"] for key, value in choices.items()},
                         {"c": 0, "a": 1, "b": 2})
        self.assertEqual(choices["c"]["side"], "left")

    def test_without_a_position_the_offered_order_returns(self):
        choices = {"a": {"order": 1, "selected": True}, "c": {"order": 0, "selected": True}}

        self.assertEqual(self.order(choices, "c", None), ["a", "c"])


class LimitsTest(unittest.TestCase):
    def monitor(self, resolution=(1920, 1080), fps=60, modes=()):
        entry = offered()
        entry["settings"] |= {"resolution": list(resolution), "fps": fps}
        entry["modes"] = [list(mode) for mode in modes]
        return entry

    def test_large_honest_monitors_are_kept(self):
        for width, height, refresh in (
            (5120, 1440, 240.0),
            (7680, 4320, 60.0),
            (2160, 3840, 60.0),
            (1920, 1080, 540.0),
        ):
            with self.subTest(width=width, height=height, refresh=refresh):
                entry = self.monitor((width, height), modes=[(width, height, refresh)])

                self.assertEqual(within_limits([entry]), [entry])

    def test_modes_that_are_too_big_or_too_fast_are_left_out(self):
        fine = [1920, 1080, 60.0]
        entry = self.monitor(
            modes=[fine, (16384, 16384, 60.0), (7681, 1, 60.0), (1, 4321, 60.0), (1920, 1080, 1000)]
        )

        self.assertEqual(within_limits([entry])[0]["modes"], [fine])

    def test_a_monitor_in_such_a_mode_is_left_out_and_the_others_stay(self):
        fine = self.monitor()
        for hostile in (self.monitor((16384, 16384)), self.monitor(fps=1000)):
            self.assertEqual(within_limits([hostile, fine]), [fine])


class LinkAndPortTest(unittest.TestCase):
    def test_the_slower_known_card_decides(self):
        for speeds, slow in (
            ((None, None), False),
            ((1000, None), False),
            ((100, None), True),
            ((1000, 100), True),
            ((None, 10), True),
            ((1000, 2500), False),
        ):
            with self.subTest(speeds=speeds):
                self.assertEqual(slow_link(*speeds), slow)

    def test_a_port_stays_while_it_is_free(self):
        entry = {"port": 48189}

        self.assertIs(assign_port(entry, [{"port": 48089}], set()), entry)

    def test_a_new_identity_skips_busy_ports_and_those_of_others(self):
        others = [{"port": 48089}, {"port": 48389, "retired": [48189]}]

        entry = assign_port({}, others, {("tcp", 48289 + 1)})

        self.assertEqual(entry["port"], 48489)

    def test_a_busy_port_is_replaced_and_never_given_to_another(self):
        moved = assign_port({"port": 48089}, [], {("tcp", 48089)})

        self.assertEqual((moved["port"], moved["retired"]), (48189, [48089]))
        self.assertEqual(assign_port({}, [moved], set())["port"], 48289)

    def test_only_udp_on_a_port_sunshine_uses_is_worth_waiting_for(self):
        entry = {"port": 48089}
        for busy, passing in (
            (set(), False),
            ({("udp", 48098)}, True),
            ({("udp", 48110)}, False),
            ({("tcp", 48089)}, False),
            ({("udp", 48098), ("tcp", 48089)}, False),
        ):
            with self.subTest(busy=busy):
                self.assertEqual(passing_collision(entry, busy), passing)
        self.assertFalse(passing_collision({}, {("udp", 48098)}))

    def test_busy_ports_are_listeners_and_udp_sockets(self):
        with tempfile.TemporaryDirectory() as directory:
            net = Path(directory, "net")
            net.mkdir()
            head = "  sl  local_address rem_address   st\n"
            (net / "tcp").write_text(
                head
                + "   0: 00000000:BBD9 00000000:0000 0A\n"
                + "   1: 0100007F:BBDA 0100007F:0001 06\n"
            )
            (net / "udp6").write_text(head + "   0: 0000:BBE2 0000:0000 07\n")

            self.assertEqual(busy_ports(Path(directory)), {("tcp", 0xBBD9), ("udp", 0xBBE2)})


class BorrowerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.borrower = Borrower(Store(directory.name))
        self.borrower.choose_host("desk")
        self.borrower.save_offer("desk", offer(type="offer", link_speed=100))

    def ports(self, host, monitor, busy=frozenset()):
        return self.borrower.instances(host, [monitor], set(busy), outputs=["EXTD-1"])[0]

    def test_a_forgotten_lender_stays_so_until_paired_again(self):
        self.borrower.remember_forgotten("desk")
        self.borrower.remember_forgotten("tower")
        self.borrower.remember_forgotten("desk")
        self.assertTrue(self.borrower.has_forgotten("desk"))

        self.borrower.remember_forgotten("desk", False)

        self.assertFalse(self.borrower.has_forgotten("desk"))
        self.assertTrue(self.borrower.has_forgotten("tower"))

    def test_choices_and_offer_are_kept_per_lender(self):
        self.borrower.choose(WIDE_ID, "selected", "yes")

        self.assertEqual(self.borrower.selected("desk"), [WIDE_ID])
        self.assertEqual(self.borrower.selected("tower"), [])
        self.assertNotIn("type", self.borrower.offer("desk"))

    def test_a_monitor_nobody_offered_cannot_be_chosen(self):
        with self.assertRaises(Rejected):
            self.borrower.choose("0" * 16, "selected", "yes")

    def test_the_order_of_one_screen_is_enough_to_swap_two(self):
        self.borrower.choose(WIDE_ID, "selected", "yes")
        self.borrower.choose(TALL_ID, "selected", "yes")

        self.borrower.choose(TALL_ID, "order", "0")

        self.assertEqual(self.borrower.selected("desk"), [TALL_ID, WIDE_ID])

    def test_an_offer_is_kept_without_what_cannot_be_created_here(self):
        huge = offered(TALL_ID, "Tall")
        huge["settings"] |= {"resolution": [16384, 16384]}

        self.borrower.save_offer("desk", offer(offered(), huge))

        self.assertEqual([m["monitor"] for m in self.borrower.offer("desk")["monitors"]], [WIDE_ID])

    def test_control_is_on_until_turned_off_and_reaches_sunshine(self):
        self.assertTrue(self.ports("desk", WIDE_ID).control)

        self.borrower.set_input(False)

        self.assertFalse(self.ports("desk", WIDE_ID).control)

    def test_identity_and_port_stay_together(self):
        first = self.ports("desk", WIDE_ID)
        second = self.ports("desk", TALL_ID)
        again = self.ports("desk", WIDE_ID)

        self.assertEqual((again.directory, again.port), (first.directory, first.port))
        self.assertNotEqual((second.directory, second.port), (first.directory, first.port))

    def test_another_lender_never_shares_identity_or_port(self):
        mine = self.ports("desk", WIDE_ID)
        other = self.ports("tower", WIDE_ID)

        self.assertNotEqual(other.directory, mine.directory)
        self.assertNotEqual(other.port, mine.port)

    def test_a_busy_port_is_changed_and_said(self):
        old = self.ports("desk", WIDE_ID)

        with self.assertLogs("extend_display.borrower", "WARNING"):
            new = self.ports("desk", WIDE_ID, {("tcp", old.port)})

        self.assertEqual(new.directory, old.directory)
        self.assertNotEqual(new.port, old.port)

    def test_the_firewall_ports_are_the_ones_connect_will_use(self):
        opened = self.borrower.firewall_ports("desk")

        used = [ports.Ports(self.ports("desk", m).port) for m in (WIDE_ID, TALL_ID)]
        self.assertEqual(opened["tcp"], sorted(p for one in used for p in one.tcp_open))
        self.assertEqual(opened["udp"], sorted(p for one in used for p in one.udp_open))


if __name__ == "__main__":
    unittest.main()
