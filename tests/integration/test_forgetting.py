"""Spec scenario "olvidar un equipo", from each of the two computers."""

import unittest
from unittest import mock

from extend_display import desktop

from ..fakes.world import BOTH, TALL_ID, WIDE_ID, Case


class ForgetTest(Case):
    lends = BOTH

    def setUp(self):
        super().setUp()
        self.laptop.connect(WIDE_ID)

    def connect_again(self):
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.phase in ("active", "idle"))
        self.assertEqual(self.laptop.phase, "active", self.records.lines)

    def test_forgetting_on_the_borrower_disconnects_and_asks_again(self):
        self.laptop.commands.forget()
        self.world.run(2)
        self.assert_given_back()

        self.connect_again()

        self.assertEqual(len(self.world.asked), 2)

    def test_revoking_on_the_lender_ends_the_connection_and_asks_again(self):
        (known,) = self.world.lender.status()["known"]

        self.world.lender.revoke(known["id"])
        self.world.run(until=lambda: self.laptop.phase == "idle")

        self.assertEqual(self.laptop.error, ("reclaimed", WIDE_ID, None))
        self.world.run(2)
        self.assert_given_back()
        self.connect_again()
        self.assertEqual(len(self.world.asked), 2)

    def test_after_forgetting_a_monitor_never_used_before_is_also_asked_about(self):
        self.laptop.commands.forget()
        self.world.run(2)
        self.laptop.commands.use(WIDE_ID, "selected", "no")
        self.laptop.use(TALL_ID)

        self.connect_again()

        self.assertEqual(len(self.world.asked), 2)

    def test_a_forget_that_could_not_unpair_still_asks_again(self):
        def unreachable(instance):
            raise desktop.Failed("Sunshine did not answer")

        with mock.patch.object(self.laptop.commands, "_api", unreachable):
            with self.assertRaises(desktop.Failed):
                self.laptop.commands.forget()
        self.world.run(2)

        self.connect_again()

        self.assertEqual(len(self.world.asked), 2)

    def test_once_paired_again_the_next_connection_asks_nothing(self):
        self.laptop.commands.forget()
        self.world.run(2)
        self.connect_again()
        self.laptop.disconnect()
        self.world.run(2)

        self.connect_again()

        self.assertEqual(len(self.world.asked), 2)
