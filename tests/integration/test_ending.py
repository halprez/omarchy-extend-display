"""Spec scenarios about how a connection ends, and what both desktops look like after."""

import unittest
from dataclasses import replace

from ..fakes.world import BOTH, TALL_ID, WIDE_ID, Case


class Connected(Case):
    lends = BOTH

    def connect(self, **choices):
        self.laptop.connect(*BOTH, **choices)
        self.assertEqual(self.laptop.phase, "active", self.records.lines)
        for number, output in enumerate(("EXTD-1", "EXTD-2", "EXTD-2"), 1):
            self.laptop.desktop.open(f"0x{number}", output)

    def settle(self, code):
        """Both sides have finished, and the borrower says `code`."""
        self.world.run(until=lambda: not self.laptop.running() and not self.world.live_sessions())
        error = self.laptop.status()["error"]
        self.assertEqual(error and error["code"], code)
        self.assert_given_back()


class DisconnectTest(Connected):
    def test_the_three_windows_come_back_before_the_displays_go(self):
        self.connect(rotation="180")

        self.laptop.disconnect()

        log = [entry[0] for entry in self.laptop.desktop.log]
        last_rescue = max(i for i, kind in enumerate(log) if kind == "move")
        self.assertEqual(log.count("move"), 3)
        self.assertLess(last_rescue, log.index("remove"))
        self.settle(None)

    def test_screens_that_are_off_on_both_sides_still_get_everything_back(self):
        self.laptop.commands.server("desk")
        self.laptop.commands.use(WIDE_ID, "side", "left")
        self.connect(rotation="90")
        self.laptop.desktop.screen_off = self.world.desk.screen_off = True

        self.laptop.disconnect()

        # Hyprland still reports the old position: the own one must be asked for anyway.
        self.assertEqual(self.laptop.desktop.virtual(), {})
        self.laptop.desktop.wake()
        self.settle(None)


class LinkTest(Connected):
    def test_a_cut_network_is_given_10_seconds_and_then_both_sides_clean_up(self):
        self.connect(rotation="90")
        self.world.cut()

        # The last heartbeat may be almost 2 s old when the network goes.
        self.world.run(7)
        self.assertEqual((self.laptop.phase, len(self.world.streams())), ("active", 2))

        self.world.run(5)
        self.assertEqual(self.laptop.phase, "idle")
        self.assertEqual(self.world.live_sessions(), [])
        self.settle("link_lost")

    def test_the_lender_cleans_up_alone_when_it_stops_hearing(self):
        self.connect()
        self.world.cut(down=False)

        self.world.run(until=lambda: not self.world.live_sessions(), seconds=13)

        self.assertEqual(self.world.streams(), [])
        self.settle("link_lost")

    def test_the_borrower_cleans_up_alone_when_it_stops_hearing(self):
        self.connect()
        self.world.cut(up=False)

        self.world.run(until=lambda: self.laptop.phase == "idle", seconds=13)

        self.settle("link_lost")

    def test_video_that_stops_with_the_channel_alive_ends_both_sides(self):
        self.connect()

        self.laptop.frozen = True
        waited = self.world.run(until=lambda: self.laptop.phase == "idle", seconds=20)

        self.assertGreater(waited, 9)
        self.settle("video_lost")


class LenderTakesBackTest(Connected):
    def test_reclaim_closes_moonlight_and_the_windows_are_rescued(self):
        self.connect()

        self.world.reclaim(TALL_ID)

        self.settle("reclaimed")
        self.assertEqual(self.laptop.error, ("reclaimed", TALL_ID, None))


class ReloadTest(Connected):
    def test_a_reload_while_active_restores_positions_sizes_and_rotation(self):
        self.connect(rotation="90")
        before = self.laptop.desktop.virtual()

        self.laptop.reload()
        self.world.run(5)

        self.assertEqual(self.laptop.desktop.virtual(), before)
        self.assertEqual(self.laptop.phase, "active")

    def test_a_reload_while_the_streams_are_opening_keeps_the_layout(self):
        self.laptop.commands.server("desk")
        self.laptop.use(*BOTH)
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase == "showing")
        before = self.laptop.desktop.virtual()

        self.laptop.reload()
        self.world.run(until=lambda: self.laptop.phase == "active")

        self.assertEqual(self.laptop.desktop.virtual(), before)

    def test_a_reload_on_the_lender_keeps_the_chosen_rotation(self):
        self.connect(rotation="90")

        self.world.reload_lender()
        self.world.run(5)

        self.assertEqual(self.world.desk.transforms()[0], 1)
        self.laptop.disconnect()
        self.settle(None)

    def test_a_rotation_somebody_chose_on_the_lender_survives_a_reload(self):
        self.connect(rotation="90")
        desk = self.world.desk
        desk.screens = [replace(desk.screens[0], transform=2), *desk.screens[1:]]

        for session in self.world.live_sessions():
            session.session.reload()

        self.assertEqual(desk.transforms()[0], 2)

    def test_a_reload_in_the_middle_of_cleaning_up_does_not_bring_anything_back(self):
        self.connect()
        self.laptop.desktop.interrupt["move_window"] = self.laptop.desktop.reload

        self.laptop.disconnect()
        self.laptop.reload()

        self.settle(None)


class TwoBorrowersTest(Case):
    lends = BOTH

    def setUp(self):
        super().setUp()
        self.tower = self.world.computer("tower", "192.0.2.8")
        self.laptop.connect(WIDE_ID)

    def test_a_monitor_in_use_is_refused_by_name_and_the_first_keeps_working(self):
        self.tower.connect(WIDE_ID)

        self.assertEqual(self.tower.error, ("in_use", WIDE_ID, "laptop"))
        self.assertEqual(self.tower.desktop.virtual(), {})
        self.world.run(30)
        self.assertEqual(self.laptop.phase, "active")
        self.assertEqual(len(self.world.streams()), 1)

    def test_the_other_monitor_can_be_used_by_someone_else_at_the_same_time(self):
        self.tower.connect(TALL_ID)
        self.world.run(30)

        self.assertEqual((self.laptop.phase, self.tower.phase), ("active", "active"))
        self.laptop.disconnect()
        self.world.run(30)
        self.assertEqual(self.tower.phase, "active")
        self.assertEqual(len(self.world.streams()), 1)
