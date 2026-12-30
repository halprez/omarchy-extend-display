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

    def recover_and_reconnect(self):
        """Both sides end, nothing is left over, and the next connection works."""
        self.world.run(until=lambda: not self.laptop.running() and not self.world.live_sessions())
        self.assert_given_back()
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase in ("active", "idle"))
        self.assertEqual(self.laptop.phase, "active", self.laptop.error)

    def each_phase(self, kill, phases=PHASES):
        for phase in phases:
            with self.subTest(phase=phase):
                self.reach(phase)
                kill()
                self.recover_and_reconnect()

    def test_the_borrowers_supervisor(self):
        self.each_phase(lambda: self.laptop.die())

    def test_the_lenders_session(self):
        self.each_phase(lambda: self.world.live_sessions()[0].die())

    def test_disconnect_pressed(self):
        self.each_phase(lambda: self.laptop.commands.disconnect())

    def test_sunshine(self):
        def kill():
            next(p for p in self.laptop.sunshines if p.poll() is None).kill()

        # While reserving it is stopped on purpose.
        self.each_phase(kill, ("pairing", "showing", "active"))

    def test_moonlight(self):
        def kill():
            self.world.run(until=lambda: self.world.streams())
            self.world.streams()[0].kill()

        self.each_phase(kill, ("showing", "active"))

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
                self.recover_and_reconnect()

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
