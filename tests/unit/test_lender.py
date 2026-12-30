import os
from dataclasses import replace

from extend_display import Rejected, lender
from extend_display.desktop import Failed
from extend_display.lender import SESSIONS, Lender

from .lender_case import Case, KEY, OTHER, TALL_ID, WIDE_ID


class CommandsTest(Case):
    def test_status_lists_what_can_be_lent(self):
        self.lend(WIDE_ID)
        self.lender.lend(WIDE_ID, "resolution", "1600x900")

        status = self.lender.status()

        wide, tall = status["monitors"]
        self.assertEqual((wide["id"], wide["lent"], tall["lent"]), (WIDE_ID, True, False))
        self.assertEqual(wide["settings"]["resolution"], [1600, 900])
        self.assertEqual(tall["settings"]["rotation"], 90)
        self.assertEqual(wide["modes"], [[1920, 1080, 60.0], [1600, 900, 60.0]])
        self.assertIsNone(status["request"])

    def test_a_default_can_be_dropped(self):
        self.lender.lend(WIDE_ID, "rotation", "90")
        self.lender.lend(WIDE_ID, "rotation", "default")

        self.assertEqual(self.lender.status()["monitors"][0]["settings"]["rotation"], 0)

    def test_an_invalid_default_or_monitor_is_refused(self):
        for ident, value in ((WIDE_ID, "45"), ("f" * 16, "90")):
            with self.assertRaises(Rejected):
                self.lender.lend(ident, "rotation", value)

    def test_status_survives_without_a_graphical_session(self):
        def nowhere():
            raise Rejected("no_graphical_session")

        lender = Lender(self.store, connect=nowhere)

        self.assertEqual(lender.status(), {"monitors": [], "request": None, "known": []})

    def test_answering_a_request_that_no_longer_waits_says_it_expired(self):
        with self.assertRaises(Rejected) as refused:
            self.lender.answer("f" * 16, True)

        self.assertEqual(refused.exception.code, "request_expired")

    def test_a_monitor_whose_mode_cannot_be_lent_is_left_out(self):
        self.desk.screens[0] = replace(self.desk.screens[0], resolution=(5120, 1440))

        self.assertEqual([m["id"] for m in self.lender.status()["monitors"]], [TALL_ID])


class KnownComputersTest(Case):
    def known(self):
        return self.lender.status()["known"]

    def session(self, key, address, *monitors):
        with self.store.update(SESSIONS) as sessions:
            reservations = [[monitor, 999] for monitor in monitors]
            sessions[key] = {"name": "laptop", "address": address, "reservations": reservations}

    def test_an_accepted_computer_is_listed_by_an_opaque_id_and_its_name(self):
        self.lender.accept("192.0.2.7", "laptop")

        (entry,) = self.known()

        self.assertEqual(set(entry), {"id", "name"})
        self.assertEqual(entry["name"], "laptop")
        self.assertNotIn("192.0.2.7", entry["id"])
        self.assertTrue(self.lender.accepts("192.0.2.7"))
        self.assertFalse(self.lender.accepts("192.0.2.8"))

    def test_revoking_asks_back_only_what_that_computer_uses(self):
        self.lender.accept("192.0.2.7", "laptop")
        self.lender.accept("192.0.2.8", "laptop")
        self.session(KEY, "192.0.2.7", WIDE_ID)
        self.session(OTHER, "192.0.2.8", TALL_ID)

        self.lender.revoke(self.known()[0]["id"])

        sessions = self.store.load(SESSIONS)
        self.assertEqual(sessions[KEY]["reclaim"], [WIDE_ID])
        self.assertNotIn("reclaim", sessions[OTHER])
        self.assertEqual(len(self.known()), 1)
        self.assertFalse(self.lender.accepts("192.0.2.7"))

    def test_an_unknown_or_already_revoked_id_is_refused(self):
        self.lender.accept("192.0.2.7", "laptop")
        computer = self.known()[0]["id"]
        self.lender.revoke(computer)

        for ident in (computer, "f" * 16):
            with self.assertRaises(Rejected) as refused:
                self.lender.revoke(ident)
            self.assertEqual(refused.exception.code, "invalid_value")

    def test_a_computer_that_forgot_us_is_no_longer_accepted(self):
        self.lender.accept("192.0.2.7", "laptop")

        self.lender.forget("192.0.2.8")
        self.assertTrue(self.lender.accepts("192.0.2.7"))
        self.lender.forget("192.0.2.7")

        self.assertEqual(self.known(), [])


class CleanupTest(Case):
    def dead_session(self, key=KEY):
        with self.store.update(SESSIONS) as sessions:
            sessions[key] = {"name": "laptop", "reservations": [[WIDE_ID, 999]]}
        self.lender.rotate(key, self.desk.screens[0], 90)

    def test_reconciling_restores_what_a_dead_session_left(self):
        self.dead_session()

        self.lender.reconcile()
        self.lender.cleanup(KEY)

        self.assertEqual(self.desk.screens[0].transform, 0)
        self.assertEqual(self.store.load(SESSIONS), {})

    def test_a_live_session_is_left_alone(self):
        self.addCleanup(os.close, self.store.hold(KEY))
        self.dead_session()

        self.lender.reconcile()

        self.assertEqual(self.desk.screens[0].transform, 1)
        self.assertEqual(self.lender.holders(), {WIDE_ID: "laptop"})

    def test_a_reapplied_rotation_keeps_the_saved_original(self):
        self.dead_session()
        self.desk.place("DP-1", transform=0)

        self.lender.reapply_rotations(KEY)
        self.assertEqual(self.desk.screens[0].transform, 1)
        self.lender.cleanup(KEY)

        self.assertEqual(self.desk.screens[0].transform, 0)

    def test_a_rotation_somebody_changed_since_is_not_touched(self):
        self.dead_session()
        self.desk.place("DP-1", transform=2)

        self.lender.cleanup(KEY)

        self.assertEqual(self.desk.screens[0].transform, 2)
        self.assertEqual(self.store.load(SESSIONS), {})

    def test_a_failed_restore_releases_the_monitor_and_is_retried(self):
        self.dead_session()
        place = self.desk.place

        def refuse(*args, **kwargs):
            raise Failed("no")

        self.desk.place = refuse
        with self.assertLogs(lender.log):
            self.lender.cleanup(KEY)
        record = self.store.load(SESSIONS)[KEY]
        self.assertNotIn("reservations", record)

        self.desk.place = place
        self.lender.reconcile()
        self.assertEqual(self.desk.screens[0].transform, 0)

    def unplugged_at_cleanup(self):
        self.dead_session()
        gone = self.desk.screens.pop(0)
        self.lender.cleanup(KEY)
        self.desk.screens.insert(0, gone)

    def test_a_monitor_absent_at_cleanup_is_turned_back_when_it_returns(self):
        self.unplugged_at_cleanup()

        self.lender.reconcile()

        self.assertEqual(self.desk.screens[0].transform, 0)
        self.assertEqual(self.store.load(SESSIONS), {})

    def test_status_turns_back_a_returned_monitor(self):
        self.unplugged_at_cleanup()

        status = self.lender.status()

        self.assertEqual(status["monitors"][0]["settings"]["rotation"], 0)
        self.assertEqual(self.desk.screens[0].transform, 0)

    def test_a_later_session_inherits_the_original_rotation(self):
        for rotation in (90, 180):
            with self.subTest(rotation=rotation):
                self.unplugged_at_cleanup()
                self.addCleanup(os.close, self.store.hold(OTHER))
                with self.store.update(SESSIONS) as sessions:
                    sessions[OTHER] = {"name": "laptop"}

                self.lender.rotate(OTHER, self.desk.screens[0], rotation)
                self.lender.reconcile()
                self.assertEqual(self.desk.screens[0].transform, rotation // 90)
                self.lender.cleanup(OTHER)

                self.assertEqual(self.desk.screens[0].transform, 0)
                self.assertEqual(self.store.load(SESSIONS), {})
