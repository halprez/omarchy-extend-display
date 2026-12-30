import unittest

from extend_display import Rejected
from extend_display.reservation import TTL, Lending, decide, release, renew
from extend_display.settings import Monitor, Overrides

MONITOR = Monitor((1920, 1080), 0, 1, 60.0, ((1920, 1080, 60.0),))
NONE = Overrides()
LENDINGS = {
    "open": Lending(MONITOR, lent=True),
    "fixed": Lending(MONITOR, lent=True, allow_changes=False),
    "private": Lending(MONITOR),
}


def reserve(current, *monitors, owner="first", session="s1", now=0, choices=NONE):
    requested = [(monitor, choices) for monitor in monitors]
    return decide(current, LENDINGS, requested, owner=owner, session=session, now=now)


class Decide(unittest.TestCase):
    def assert_denied(self, code, *args, **kwargs):
        with self.assertRaises(Rejected) as caught:
            reserve(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_grants_the_set_with_owner_session_expiry_and_settings(self):
        table, granted = reserve((), "open", "fixed", now=5)
        self.assertEqual(
            [(r.monitor, r.owner, r.session, r.expires) for r in table],
            [("open", "first", "s1", 5 + TTL), ("fixed", "first", "s1", 5 + TTL)],
        )
        self.assertEqual(set(granted), {"open", "fixed"})

    def test_monitors_are_not_lent_by_default(self):
        self.assertFalse(Lending(MONITOR).lent)
        for monitor in ("private", "unknown"):
            with self.subTest(monitor):
                self.assert_denied("not_lent", (), "open", monitor)

    def test_in_use_names_the_holder(self):
        table, _ = reserve((), "open")
        error = self.assert_denied("in_use", table, "fixed", "open", owner="second", session="s2")
        self.assertEqual((error.monitor, error.holder), ("open", "first"))

    def test_another_free_monitor_can_be_reserved(self):
        table, _ = reserve((), "open")
        table, _ = reserve(table, "fixed", owner="second", session="s2")
        self.assertEqual({r.session for r in table}, {"s1", "s2"})

    def test_expired_reservation_does_not_block(self):
        table, _ = reserve((), "open")
        table, _ = reserve(table, "open", owner="second", session="s2", now=TTL)
        self.assertEqual([r.session for r in table], ["s2"])

    def test_a_session_replaces_its_own_reservation(self):
        table, _ = reserve((), "open")
        table, _ = reserve(table, "fixed")
        self.assertEqual([r.monitor for r in table], ["fixed"])

    def test_permissions_are_checked_at_reservation_time(self):
        error = self.assert_denied("locked", (), "open", "fixed", choices=Overrides(fps=30))
        self.assertEqual((error.monitor, error.field), ("fixed", "fps"))

    def test_empty_or_repeated_monitors(self):
        self.assert_denied("invalid_value", ())
        self.assert_denied("invalid_value", (), "open", "open")


class Lifetime(unittest.TestCase):
    def test_renew_extends_only_that_session(self):
        table, _ = reserve((), "open")
        table, _ = reserve(table, "fixed", session="s2")
        renewed = renew(table, "s1", now=4)
        self.assertEqual({r.session: r.expires for r in renewed}, {"s1": 4 + TTL, "s2": TTL})

    def test_renew_does_not_revive_expired_ones(self):
        table, _ = reserve((), "open")
        self.assertEqual(renew(table, "s1", now=TTL), ())

    def test_release(self):
        table, _ = reserve((), "open")
        self.assertEqual(release(table, "s2"), table)
        self.assertEqual(release(table, "s1"), ())


if __name__ == "__main__":
    unittest.main()
