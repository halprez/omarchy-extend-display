"""`server.main` itself: its loop, threads, pipes and signal handler.

Only what it would start or ask is replaced: Moonlight, Hyprland and the borrower,
which here is the test at the other end of two real pipes.
"""

import functools
import os
import queue
import signal
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from extend_display import peer, server, serving
from extend_display.lender import SESSIONS, Lender
from extend_display.state import Store

from ..fakes.desktops import LenderDesktop
from ..unit.lender_case import WIDE_ID, Process

KEY = "7" * 16
ADDRESS = "192.0.2.7"
SESSION = "a" * 32
DEADLINE = 5


class Hyprland(LenderDesktop):
    def __init__(self):
        super().__init__()
        self.changes = queue.Queue()

    def events(self):
        while True:
            yield self.changes.get(), ""


class Borrower:
    """The other end of the SSH streams."""

    def __init__(self):
        up, down = os.pipe(), os.pipe()
        self.streams = os.fdopen(up[0], "rb", buffering=0), os.fdopen(down[1], "wb")
        self.reader = os.fdopen(down[0], "rb", buffering=0)
        self.writer = os.fdopen(up[1], "wb")
        self.channel = peer.Channel(self.reader, self.writer)

    def say(self, kind, **fields):
        self.channel.send({"v": 1, "type": kind, "session": SESSION, **fields})

    def hear(self, kind):
        """The next message of this type."""
        deadline = time.monotonic() + DEADLINE
        while time.monotonic() < deadline:
            message = self.channel.receive()
            if message is None:
                break
            if message["type"] == kind:
                return message
        raise AssertionError(f"no {kind} arrived")

    def close(self):
        for stream in (self.writer, self.reader, *self.streams):
            stream.close()


class ServerSupervisorTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.desk = Hyprland()
        self.skipped = 0  # seconds the clock jumped
        self.lender = Lender(
            Store(Path(directory.name)),
            connect=lambda: ({}, self.desk),
            clock=lambda: time.monotonic() + self.skipped,
        )
        self.lender.lend(WIDE_ID, "lent", "yes")
        self.lender.accept(ADDRESS, "laptop")
        self.borrower = Borrower()
        self.addCleanup(self.borrower.close)
        self.paired = lambda: True
        self.inbox = queue.SimpleQueue()
        inboxes = types.SimpleNamespace(SimpleQueue=lambda: self.inbox, Empty=queue.Empty)
        session = functools.partial(
            serving.Session,
            popen=lambda argv, **options: Process(argv, 1000),
            is_paired=lambda address, port, env: self.paired(),
            which=lambda program: f"/usr/bin/{program}",
            card_speed=lambda: None,
        )
        for target, name, value in (
            (server, "Lender", lambda: self.lender),
            (server, "Session", session),
            (server, "_claim_streams", lambda store: self.borrower.streams),
            (server.logging, "basicConfig", lambda **_: None),
            (server, "queue", inboxes),
            (server, "_TICK", 0.02),
            (serving, "HEARTBEAT", 0.05),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        environ = mock.patch.dict(os.environ, {"SSH_CONNECTION": f"{ADDRESS} 50000 x 22"})
        environ.start()
        self.addCleanup(environ.stop)
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))

    def supervise(self, act):
        """Run the session in this thread; `act` plays the borrower from another one."""
        failures = []

        def play():
            try:
                self.borrower.say("hello", name="laptop")
                self.borrower.hear("offer")
                act()
            except BaseException as error:
                failures.append(error)
                self.borrower.writer.close()  # so that the session ends

        actor = threading.Thread(target=play, daemon=True)
        started = time.monotonic()
        actor.start()
        server.main(["session", KEY])
        lasted = time.monotonic() - started
        self.borrower.streams[1].close()  # an actor still listening hears the end
        actor.join(DEADLINE)
        self.assertFalse(actor.is_alive())
        self.assertEqual(failures, [])
        self.assertLess(lasted, DEADLINE)  # not ended by ten seconds of silence

    def turn_the_monitor(self):
        monitors = [{"monitor": WIDE_ID, "choices": {"rotation": 90}}]
        self.borrower.say("reserve", monitors=monitors)
        self.borrower.hear("reserved")
        self.borrower.say("show", monitors=[{"monitor": WIDE_ID, "port": 48089}])
        self.wait_for(lambda: self.desk.transforms()[0] == 1)

    def wait_for(self, condition):
        deadline = time.monotonic() + DEADLINE
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError("still waiting")
            time.sleep(0.01)

    def assert_given_back(self):
        self.assertEqual(self.desk.transforms(), [0, 1])
        self.assertEqual(self.lender.store.load(SESSIONS), {})

    def test_sigterm_gives_everything_back(self):
        def terminate():
            self.turn_the_monitor()
            self.assertTrue(self.lender.store.held(KEY))
            os.kill(os.getpid(), signal.SIGTERM)

        self.supervise(terminate)

        self.assert_given_back()

    def test_the_end_of_ssh_gives_everything_back(self):
        def hang_up():
            self.turn_the_monitor()
            self.borrower.writer.close()

        self.supervise(hang_up)

        self.assert_given_back()

    def test_a_reload_of_hyprland_turns_the_monitor_again(self):
        def reload():
            self.turn_the_monitor()
            self.desk.reload([0, 1])
            self.desk.changes.put("configreloaded")
            self.wait_for(lambda: self.desk.transforms()[0] == 1)
            self.borrower.say("close")

        self.supervise(reload)

        self.assert_given_back()

    def test_what_arrived_during_a_stall_is_heard_before_judging_the_silence(self):
        reapply = self.lender.reapply_rotations
        queued = threading.Event()

        def stall(key):
            self.skipped += 11
            self.borrower.say("heartbeat", video=[])
            self.wait_for(lambda: not self.inbox.empty())
            queued.set()
            reapply(key)

        self.lender.reapply_rotations = stall

        def act():
            self.desk.changes.put("configreloaded")
            self.assertTrue(queued.wait(DEADLINE))
            self.borrower.say("close")

        self.supervise(act)

        said = [message["type"] for message in iter(self.borrower.channel.receive, None)]
        self.assertNotIn("close", said)  # it would carry `link_lost`

    def test_a_slow_moonlight_list_does_not_stop_the_heartbeats(self):
        answer = threading.Event()
        self.addCleanup(answer.set)
        self.paired = lambda: answer.wait(DEADLINE)

        def pair():
            self.borrower.say("pair", monitor=WIDE_ID, port=48089, pin="1234")
            for _ in range(2):
                self.borrower.hear("heartbeat")
            self.assertFalse(answer.is_set())
            started = time.monotonic()
            answer.set()
            self.borrower.hear("paired")
            self.assertLess(time.monotonic() - started, DEADLINE)
            self.borrower.say("close")

        self.supervise(pair)

    def test_cleanup_gives_back_what_a_dead_session_left(self):
        with self.lender.store.update(SESSIONS) as sessions:
            sessions[KEY] = {"name": "laptop", "reservations": [[WIDE_ID, 999]]}
        self.lender.rotate(KEY, self.desk.screens[0], 90)

        server.main(["cleanup", KEY])

        self.assert_given_back()


if __name__ == "__main__":
    unittest.main()
