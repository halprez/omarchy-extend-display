import unittest

from extend_display import protocol, session
from extend_display.session import Event, State, transition

ME = "s1"
MONITORS = ("a", "b")


def event(kind, monitors=(), sid=ME, code=None):
    return Event(kind, sid, monitors, code)


PATH = [
    ("start", event("start", MONITORS)),
    ("diagnosing", event("diagnosed")),
    ("pairing", event("paired", MONITORS)),
    ("reserving", event("reserved")),
    ("showing", event("shown", MONITORS)),
]


def reach(phase, now=0):
    state = State()
    for before, step in PATH:
        state, _ = transition(state, step, now)
        if state.phase == phase:
            return state
    raise AssertionError(phase)


class Phases(unittest.TestCase):
    def test_path_to_active_and_its_actions(self):
        state, seen = State(), []
        for _, step in PATH:
            state, actions = transition(state, step, 0)
            seen.append((state.phase, actions))
        self.assertEqual(seen, [
            ("diagnosing", ("diagnose",)),
            ("pairing", ("pair",)),
            ("reserving", ("reserve",)),
            ("showing", ("show",)),
            ("active", ()),
        ])

    def test_waits_for_every_monitor(self):
        for phase, kind in (("pairing", "paired"), ("showing", "shown")):
            with self.subTest(phase):
                state, _ = transition(reach(phase), event(kind, ("a",)), 1)
                self.assertEqual(state.phase, phase)
                state, _ = transition(state, event(kind, ("b",)), 2)
                self.assertNotEqual(state.phase, phase)

    def test_cleaning_ignores_everything_until_cleaned(self):
        state, actions = transition(reach("active"), event("disconnect", sid=None), 1)
        self.assertEqual((state.phase, actions, state.error), ("cleaning", ("cleanup",), None))
        for kind in ("shown", "config_reloaded", "disconnect", "tick", "start", "failed"):
            with self.subTest(kind):
                self.assertEqual(transition(state, event(kind), 100), (state, ()))
        state, _ = transition(state, event("cleaned"), 2)
        self.assertEqual(state, State())

    def test_remote_failures_clean_up_and_keep_the_reason(self):
        for kind, code in (("failed", "in_use"), ("closed", None), ("reclaimed", "reclaimed")):
            with self.subTest(kind):
                state, _ = transition(reach("active"), event(kind, code=code), 1)
                state, _ = transition(state, event("cleaned"), 2)
                self.assertEqual((state.phase, state.error), ("idle", code))

    def test_stale_session_messages_are_ignored(self):
        for phase in ("diagnosing", "pairing", "reserving", "showing", "active"):
            state = reach(phase)
            for kind in ("diagnosed", "paired", "reserved", "shown", "heartbeat", "failed"):
                with self.subTest(phase=phase, kind=kind):
                    stale = event(kind, MONITORS, sid="old", code="internal")
                    self.assertEqual(transition(state, stale, 1), (state, ()))

    def test_start_is_ignored_while_busy(self):
        state = reach("active")
        self.assertEqual(transition(state, event("start", ("c",), sid="s2"), 1), (state, ()))

    def test_config_reload_reapplies_only_while_the_displays_exist(self):
        reload = event("config_reloaded", sid=None)
        self.assertEqual(transition(State(), reload, 0), (State(), ()))
        cleaning = transition(reach("active"), event("disconnect", sid=None), 1)[0]
        for state in (reach("diagnosing"), reach("pairing"), reach("reserving"), cleaning):
            with self.subTest(state.phase):
                self.assertEqual(transition(state, reload, 1)[1], ())
        for phase in ("showing", "active"):
            with self.subTest(phase):
                self.assertEqual(transition(reach(phase), reload, 1)[1], ("reapply_layout",))


class Deadlines(unittest.TestCase):
    def alive(self, state, until, video=()):
        for now in range(0, until, 2):
            state, _ = transition(state, event("heartbeat", video), now)
        return state

    def tick(self, state, now):
        return transition(state, event("tick", sid=None), now)[0]

    def test_phase_deadlines(self):
        for phase, seconds, code in (
            ("diagnosing", 10, "reply_timeout"),
            ("pairing", 60, "pair_timeout"),
            ("reserving", 10, "reply_timeout"),
            ("showing", 15, "show_timeout"),
        ):
            with self.subTest(phase):
                state = self.alive(reach(phase), seconds)
                self.assertEqual(self.tick(state, seconds - 0.1).phase, phase)
                expired = self.tick(state, seconds)
                self.assertEqual((expired.phase, expired.error), ("cleaning", code))

    def test_reply_after_the_deadline_does_not_advance(self):
        state = self.alive(reach("showing"), 16)
        state, actions = transition(state, event("shown", MONITORS), 16)
        self.assertEqual((state.phase, actions), ("cleaning", ("cleanup",)))

    def test_silence_over_ten_seconds_in_every_phase(self):
        for phase in ("diagnosing", "pairing", "reserving", "showing", "active"):
            with self.subTest(phase):
                self.assertEqual(self.tick(reach(phase), 10.1).error, "link_lost")

    def test_video_stopped_on_one_monitor_while_the_channel_answers(self):
        state = self.alive(reach("active"), 11, video=MONITORS)
        state, _ = transition(state, event("heartbeat", ("a",)), 18)
        self.assertEqual(self.tick(state, 20).phase, "active")
        self.assertEqual(self.tick(state, 20.1).error, "video_lost")

    def test_video_keeps_it_active(self):
        state = self.alive(reach("active"), 100, video=MONITORS)
        self.assertEqual(self.tick(state, 100).phase, "active")

    def test_link_lost_boundary(self):
        self.assertFalse(session.link_lost(0, 10))
        self.assertTrue(session.link_lost(0, 10.1))


class Stall(unittest.TestCase):
    def test_a_queued_heartbeat_counts_before_silence_is_judged(self):
        state, actions = transition(reach("active"), event("heartbeat", MONITORS), 25)
        self.assertEqual((state.phase, actions), ("active", ()))
        self.assertEqual(transition(state, event("tick", sid=None), 26)[0].phase, "active")

    def test_nor_does_another_queued_message_end_it_before_the_heartbeat(self):
        state, _ = transition(reach("showing"), event("shown", ("a",)), 11)
        self.assertEqual(state.phase, "showing")


class PairingStep(unittest.TestCase):
    def test_every_combination(self):
        for confirmed, running, outcome, expected in (
            (False, False, None, "submit"),
            (True, False, None, "paired"),
            (False, True, None, "wait"),
            (True, True, None, "wait"),
            (False, False, True, "wait"),
            (True, False, True, "paired"),
            (False, False, False, "reject"),
            (True, False, False, "reject"),
        ):
            with self.subTest(confirmed=confirmed, running=running, outcome=outcome):
                step = session.pairing_step(confirmed, running, outcome)
                self.assertEqual(step, expected)


class Contract(unittest.TestCase):
    def test_bar_shows_three_states(self):
        self.assertEqual(set(session.BAR_STATE.values()), {"idle", "connecting", "active"})

    def test_timeouts_are_protocol_error_codes(self):
        codes = {*session._TIMEOUT_CODES.values(), "link_lost", "video_lost"}
        self.assertLessEqual(codes, set(protocol.ERROR_CODES))


if __name__ == "__main__":
    unittest.main()
