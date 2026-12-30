import os
import tempfile
import unittest
from dataclasses import replace

from extend_display import geometry, hypr
from extend_display.desktop import Failed
from extend_display.screens import (
    DESKTOP,
    Display,
    Screens,
    can_restore,
    original_position,
    plan,
    stray_windows,
    to_restore,
)
from extend_display.state import Store

from .borrower_case import Desktop
from .lender_case import monitor

KEY = "1" * 16
RIGHT = Display("EXTD-1", (1920, 1080), 1, 60, "right")
LEFT = Display("EXTD-2", (1080, 1920), 1, 60, "left")


class RulesTest(unittest.TestCase):
    def test_the_layout_starts_at_zero_with_each_display_on_its_side(self):
        own = [geometry.Rect("eDP-1", 0, 0, 1920, 1080)]

        self.assertEqual(
            plan(own, [RIGHT, LEFT]),
            {"eDP-1": (1080, 0), "EXTD-1": (3000, 0), "EXTD-2": (0, 0)},
        )

    def test_only_a_position_we_changed_and_nobody_else_did_is_restored(self):
        before, ours, theirs = (0, 0), (1080, 0), (5, 5)
        for current, recorded, expected in (
            (ours, ours, True),
            (before, ours, True),  # screen off: Hyprland still says the old one
            (theirs, ours, False),
            (before, before, False),
        ):
            with self.subTest(current=current, ours=recorded):
                self.assertEqual(can_restore(current, before, recorded), expected)

    def test_windows_in_special_workspaces_are_left_there(self):
        windows = [
            hypr.Window("0x1", 1, "a", 2, 1, False),
            hypr.Window("0x2", 1, "minimized", 2, None, False),
            hypr.Window("0x3", 1, "own", 1, 1, False),
        ]

        self.assertEqual([w.address for w in stray_windows(windows, {2})], ["0x1"])


class LaterRulesTest(unittest.TestCase):
    def test_what_to_put_back_now_and_what_to_keep(self):
        before, ours = (0, 0), (1080, 0)
        entries = {
            "here": (before, ours),
            "moved by the user": (before, ours),
            "unplugged": (before, ours),
            "unplugged but never moved": (before, before),
        }

        moves, absent = to_restore(entries, {"here": ours, "moved by the user": (9, 9)})

        self.assertEqual(moves, {"here": before})
        self.assertEqual(absent, {"unplugged": [[0, 0], [1080, 0]]})

    def test_the_original_position_of_a_monitor_seen_again(self):
        owed = [[0, 0], [1080, 0]]
        self.assertEqual(original_position((1080, 0), owed), (0, 0))
        self.assertEqual(original_position((9, 9), owed), (9, 9))
        self.assertEqual(original_position((9, 9), None), (9, 9))


class ScreensTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.desktop = Desktop()
        self.screens = Screens(self.store, connect=lambda: self.desktop, sleep=lambda _: None)

    def create(self, *displays):
        self.screens.create(KEY, displays or (LEFT,))

    def test_displays_are_created_and_laid_out(self):
        self.create(RIGHT, LEFT)

        self.assertEqual(
            self.desktop.positions(), {"eDP-1": (1080, 0), "EXTD-1": (3000, 0), "EXTD-2": (0, 0)}
        )

    def test_cleanup_brings_windows_back_before_removing_and_restores(self):
        self.create()
        self.desktop.open("0xa", "EXTD-2")
        self.desktop.open("0xb", "EXTD-2")
        self.desktop.log.clear()

        self.screens.cleanup(KEY, lambda: self.desktop.log.append(("streams",)))

        kinds = [entry[0] for entry in self.desktop.log]
        self.assertEqual(kinds, ["move", "move", "streams", "remove", "place"])
        self.assertEqual((self.desktop.on("0xa"), self.desktop.on("0xb")), ("eDP-1", "eDP-1"))
        self.assertEqual(self.desktop.positions(), {"eDP-1": (0, 0)})
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_a_window_appearing_during_the_rescue_is_brought_back_too(self):
        self.create()
        self.desktop.open("0xa", "EXTD-2")
        move = self.desktop.move_window

        def and_another(address, **target):
            move(address, **target)
            if address == "0xa":
                self.desktop.open("0xb", "EXTD-2")

        self.desktop.move_window = and_another

        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.on("0xb"), "eDP-1")

    def test_every_step_runs_even_when_others_fail(self):
        for broken in ("move_window", "remove_output", "place"):
            with self.subTest(broken):
                self.setUp()
                self.create()
                self.desktop.open("0xa", "EXTD-2")
                self.desktop.broken = {broken}
                stopped = []

                with self.assertLogs("extend_display.screens", "ERROR"):
                    self.screens.cleanup(KEY, lambda: stopped.append(True))

                self.assertEqual(stopped, [True])
                names = list(self.desktop.positions())
                self.assertEqual("EXTD-2" in names, broken == "remove_output")

    def test_what_could_not_be_undone_stays_recorded_for_later(self):
        self.create()
        self.desktop.broken = {"remove_output"}
        with self.assertLogs("extend_display.screens", "ERROR"):
            self.screens.cleanup(KEY)
        self.desktop.broken = set()

        self.screens.reconcile()

        self.assertEqual(list(self.desktop.positions()), ["eDP-1"])
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_a_screen_that_is_off_stops_neither_connecting_nor_cleanup(self):
        self.desktop.screen_off = True

        self.create()
        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.log[-1], ("place", "eDP-1", (0, 0)))
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_a_position_changed_by_the_user_is_left_alone(self):
        self.create()
        self.desktop.screens = [
            replace(m, position=(7, 7)) if m.name == "eDP-1" else m for m in self.desktop.screens
        ]

        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.positions(), {"eDP-1": (7, 7)})

    def test_a_reload_is_answered_with_the_same_layout(self):
        self.create()
        expected = self.desktop.positions()
        self.desktop.screens = [replace(m, position=(0, 0)) for m in self.desktop.screens]

        self.screens.apply(KEY)

        self.assertEqual(self.desktop.positions(), expected)

    def test_another_connection_cannot_undo_this_one(self):
        self.create()

        self.screens.cleanup("2" * 16)

        self.assertIn("EXTD-2", self.desktop.positions())

    def test_leftovers_of_a_dead_connection_are_reconciled_but_not_a_live_one(self):
        self.create()
        alive = self.store.hold(KEY)

        self.screens.reconcile()
        self.assertIn("EXTD-2", self.desktop.positions())

        os.close(alive)
        self.screens.reconcile()
        self.assertEqual(list(self.desktop.positions()), ["eDP-1"])

    def plug(self, name, x):
        self.desktop.screens.append(monitor(f"Example {name}", name, x, ident=9))

    def unplug(self, name):
        gone = next(m for m in self.desktop.screens if m.name == name)
        self.desktop.screens.remove(gone)
        return gone

    def test_an_unplugged_monitor_is_put_back_when_it_returns(self):
        self.plug("DP-7", 1920)
        self.create()
        gone = self.unplug("DP-7")

        self.screens.cleanup(KEY)
        self.desktop.screens.append(gone)
        self.screens.reconcile()

        self.assertEqual(self.desktop.positions()["DP-7"], (1920, 0))
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_an_unplugged_monitor_blocks_no_new_connection(self):
        self.plug("DP-7", 1920)
        self.create()
        gone = self.unplug("DP-7")
        self.screens.cleanup(KEY)
        self.screens.reconcile()

        self.create()
        self.desktop.screens.append(gone)  # still where the first connection left it
        self.screens.apply(KEY)
        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.positions(), {"eDP-1": (0, 0), "DP-7": (1920, 0)})
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_a_monitor_back_between_reconciling_and_creating_keeps_its_old_position(self):
        self.plug("DP-7", 1920)
        self.create()
        gone = self.unplug("DP-7")
        self.screens.cleanup(KEY)
        self.screens.reconcile()

        self.desktop.screens.append(gone)  # still where the first connection left it
        self.create()
        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.positions(), {"eDP-1": (0, 0), "DP-7": (1920, 0)})
        self.assertEqual(self.store.load(DESKTOP), {})

    def test_its_old_position_survives_displays_that_cannot_be_created(self):
        self.plug("DP-7", 1920)
        self.create()
        gone = self.unplug("DP-7")
        self.screens.cleanup(KEY)
        self.desktop.screens.append(gone)

        self.desktop.broken = {"create_output"}
        with self.assertRaises(Failed):
            self.create()
        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.positions()["DP-7"], (1920, 0))

    def test_reconciling_leaves_what_a_connection_that_just_started_owes(self):
        self.plug("DP-7", 1920)
        self.create()
        self.unplug("DP-7")
        self.screens.cleanup(KEY)
        update = self.store.update

        def created_meanwhile(name):
            with update(name) as record:
                record["key"] = KEY
            return update(name)

        self.store.update = created_meanwhile
        self.desktop.log.clear()

        self.screens.reconcile()

        self.assertEqual(self.desktop.log, [])
        self.assertEqual(self.store.load(DESKTOP)["key"], KEY)  # still there to undo

    def test_what_is_owed_survives_another_connection_without_that_monitor(self):
        self.plug("DP-7", 1920)
        self.create()
        gone = self.unplug("DP-7")
        self.screens.cleanup(KEY)

        self.create()
        self.screens.cleanup(KEY)
        self.desktop.screens.append(gone)
        self.screens.reconcile()

        self.assertEqual(self.desktop.positions()["DP-7"], (1920, 0))

    def test_a_monitor_plugged_in_meanwhile_gets_its_position_back(self):
        self.create()
        self.plug("DP-7", 6000)

        self.screens.apply(KEY)
        self.screens.apply(KEY)
        self.assertNotEqual(self.desktop.positions()["DP-7"], (6000, 0))
        self.screens.cleanup(KEY)

        self.assertEqual(self.desktop.positions(), {"eDP-1": (0, 0), "DP-7": (6000, 0)})

    def test_nothing_is_created_over_an_unrestored_layout(self):
        self.create()

        with self.assertRaises(Failed):
            self.create()


if __name__ == "__main__":
    unittest.main()
