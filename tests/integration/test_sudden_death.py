"""Each process dies at each phase; cleanup and reconcile must leave nothing behind."""

from ..fakes.desktops import Died
from ..fakes.world import BOTH, Case

PHASES = ("diagnosing", "pairing", "reserving", "showing", "active")


class SuddenDeathTest(Case):
    lends = BOTH

    def reach(self, phase):
        self.setUp_world()
        self.laptop.commands.server("desk")
        self.laptop.use(*BOTH, rotation="90", side="left")
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase == phase)
        if self.laptop.desktop.virtual():
            self.laptop.desktop.open("0x1", "EXTD-1")

    def setUp_world(self):
        """A fresh pair of computers for each case."""
        self.doCleanups()
        self.setUp()

    def recover_and_reconnect(self, code, within):
        """Both sides end for that reason, nothing is left over, and it connects again."""
        waited = self.world.run(
            until=lambda: not self.laptop.running() and not self.world.live_sessions()
        )
        self.assertEqual(self.laptop.error and self.laptop.error[0], code)
        self.assertLessEqual(waited, within)
        self.assert_given_back()
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase in ("active", "idle"))
        self.assertEqual(self.laptop.phase, "active", self.laptop.error)

    def each_phase(self, kill, codes, within=1):
        """`codes` is {phase at which to kill: the error the borrower ends with}."""
        for phase, code in codes.items():
            with self.subTest(phase=phase):
                self.reach(phase)
                kill()
                self.recover_and_reconnect(code, within)

    def test_the_borrowers_supervisor(self):
        self.each_phase(lambda: self.laptop.die(), dict.fromkeys(PHASES, "internal"))

    def test_the_lenders_session(self):
        codes = dict.fromkeys(PHASES, "link_lost") | {"diagnosing": "unreachable"}
        self.each_phase(lambda: self.world.live_sessions()[0].die(), codes)

    def test_disconnect_pressed(self):
        self.each_phase(lambda: self.laptop.commands.disconnect(), dict.fromkeys(PHASES))

    def test_sunshine(self):
        def kill():
            next(p for p in self.laptop.sunshines if p.poll() is None).kill()

        # While reserving it is stopped on purpose.
        self.each_phase(kill, dict.fromkeys(("pairing", "showing", "active"), "internal"), 2)

    def test_moonlight(self):
        def kill():
            self.world.run(until=lambda: self.world.streams())
            self.world.streams()[0].kill()

        self.each_phase(kill, {"showing": "show_timeout", "active": "video_lost"}, 3)

    def test_the_borrower_in_the_middle_of_its_own_cleanup(self):
        def die():
            raise Died

        for step in ("move_window", "remove_output", "place"):
            with self.subTest(step=step):
                self.reach("active")
                self.laptop.desktop.interrupt[step] = die
                with self.assertRaises(Died):
                    self.laptop.commands.disconnect()
                self.laptop.die()
                self.recover_and_reconnect(None, 1)

    def test_both_computers_restarting_is_repaired_by_the_next_connection(self):
        """No ExecStopPost runs at all: only reconcile is left."""
        self.reach("active")
        self.laptop.exit(stop_post=False)
        self.world.live_sessions()[0].exit(stop_post=False)
        self.assertEqual(self.world.desk.transforms(), [1, 1])

        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase == "active")
        self.laptop.disconnect()
        self.world.run(2)

        self.assert_given_back()
