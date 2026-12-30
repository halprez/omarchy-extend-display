import os

from extend_display import Rejected, lender
from extend_display.desktop import Failed
from extend_display.lender import SESSIONS, Lender

from .lender_case import Case, KEY, WIDE_ID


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

        self.assertEqual(lender.status(), {"monitors": [], "request": None})

    def test_answering_an_unknown_request_is_refused(self):
        with self.assertRaises(Rejected):
            self.lender.answer("f" * 16, True)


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
