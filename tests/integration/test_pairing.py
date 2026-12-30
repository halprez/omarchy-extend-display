"""Who gets the PIN, and what a Sunshine that is only pairing can see."""

from extend_display.screens import DESKTOP

from ..fakes.sunshine_web import PairingRequest, paired_clients, set_clients
from ..fakes.world import WIDE_ID, Case


class Stranger(list):
    """The pending requests of a Sunshine that somebody else can reach.

    Whoever fails one attempt recovers the PIN offline and asks again, able to use it.
    """

    def pop(self, index):
        asking = super().pop(index)
        if asking.client == "intruder" and asking.pin is not None:
            self.append(PairingRequest("intruder", None))
        return asking


class PairingTest(Case):
    def start(self):
        self.laptop.commands.server("desk")
        self.laptop.use(WIDE_ID)
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase == "pairing")
        return self.laptop.sunshines[-1]

    def finish(self):
        self.world.run(until=lambda: self.laptop.phase in ("active", "idle"))

    def assert_nothing_was_created(self):
        self.assertEqual(self.laptop.store.load(DESKTOP), {})
        self.assertNotIn("create", [entry[0] for entry in self.laptop.desktop.log])

    def test_a_stranger_gets_the_pin_once_at_most(self):
        self.world.person = None  # so the lender's Moonlight never asks
        sunshine = self.start()
        sunshine.pending = Stranger([PairingRequest("intruder", "none")])

        self.finish()

        self.assertEqual(self.laptop.error, ("pair_rejected", WIDE_ID, None))
        self.assertEqual(len(self.laptop.delivered), 1)
        self.assertEqual(paired_clients(sunshine.directory), [])
        self.assertIsNotNone(sunshine.poll())
        self.assert_nothing_was_created()

    def test_two_requests_end_it_without_delivering_anything(self):
        sunshine = self.start()
        self.world.run(until=lambda: sunshine.pending)  # the lender's Moonlight asks
        sunshine.pending.append(PairingRequest("intruder", None))

        self.finish()

        self.assertEqual(self.laptop.error, ("pair_rejected", WIDE_ID, None))
        self.assertEqual(self.laptop.delivered, [])

    def test_a_stranger_who_knew_the_pin_is_forgotten_and_nothing_else_is_answered(self):
        self.world.person = None
        sunshine = self.start()
        sunshine.pending.append(PairingRequest("intruder", None))
        self.world.run(5)
        sunshine.pending.append(PairingRequest("intruder", None))

        self.finish()

        self.assertEqual(self.laptop.error, ("pair_timeout", None, None))
        self.assertEqual(len(self.laptop.delivered), 1)

        self.world.person = True
        self.world.run(2)
        self.laptop.connect(WIDE_ID)

        self.assertEqual(self.laptop.phase, "active", self.laptop.error)
        self.assertEqual(paired_clients(sunshine.directory), ["desk"])

    def test_one_more_paired_computer_than_expected_is_not_accepted(self):
        self.laptop.connect(WIDE_ID)
        directory = self.laptop.sunshines[-1].directory
        self.laptop.disconnect()
        self.world.run(2)
        self.world.remembered.clear()
        set_clients(directory, ["somebody"])  # the lender is no longer among them

        self.laptop.connect(WIDE_ID)
        self.assertEqual(self.laptop.error, ("pair_rejected", WIDE_ID, None))
        self.world.run(2)
        self.laptop.connect(WIDE_ID)

        self.assertEqual(self.laptop.phase, "active", self.laptop.error)
        self.assertEqual(paired_clients(directory), ["desk"])

    def test_a_stranger_who_paired_nothing_does_not_cost_the_earlier_pairing(self):
        self.laptop.connect(WIDE_ID)
        directory = self.laptop.sunshines[-1].directory
        self.laptop.disconnect()
        self.world.run(2)
        self.laptop.delivered.clear()
        self.world.person = None
        self.world.lender.revoke(self.world.lender.status()["known"][0]["id"])
        sunshine = self.start()
        sunshine.pending.append(PairingRequest("intruder", "none"))

        self.finish()

        self.assertEqual(self.laptop.error, ("pair_rejected", WIDE_ID, None))
        self.assertEqual([who for who, _ in self.laptop.delivered], ["intruder"])
        self.world.person = True
        self.world.run(2)
        self.laptop.connect(WIDE_ID)
        self.assertEqual(self.laptop.phase, "active", self.laptop.error)
        self.assertEqual(paired_clients(directory), ["desk"])
        self.assertEqual(len(self.laptop.delivered), 1)  # the lender was still paired

    def test_only_the_sunshine_that_streams_can_see_a_screen(self):
        self.laptop.connect(WIDE_ID)

        pairing, streaming = self.laptop.sunshines
        self.assertEqual(pairing.env, {"HOME": "/h"})
        self.assertEqual(streaming.env, self.laptop.environ)


class FullDiskTest(Case):
    def fill_the_disk(self):
        def full(name, data):
            raise OSError(28, "No space left on device")

        self.laptop.store.save = full

    def assert_desktop_back(self):
        self.assertEqual(self.laptop.desktop.virtual(), {})
        self.assertEqual(self.laptop.desktop.on("0x1"), "eDP-1")
        self.assertEqual([p.argv for p in self.laptop.sunshines if p.poll() is None], [])

    def test_disconnecting_still_gives_the_desktop_back(self):
        self.laptop.connect(WIDE_ID)
        self.laptop.desktop.open("0x1", "EXTD-1")
        self.fill_the_disk()

        self.laptop.disconnect()

        self.assert_desktop_back()
        self.assertFalse(self.laptop.running())

    def test_so_does_the_cleanup_after_the_supervisor_died(self):
        self.laptop.connect(WIDE_ID)
        self.laptop.desktop.open("0x1", "EXTD-1")
        self.fill_the_disk()

        self.laptop.die()

        self.assert_desktop_back()
