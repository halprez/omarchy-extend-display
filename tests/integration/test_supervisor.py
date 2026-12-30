"""`client.main` itself: its loop, threads, pipes and signal handler.

Only what it would start is replaced: SSH, Sunshine, Hyprland and the lender,
which here is a script at the other end of two real pipes.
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

from extend_display import client, desktop, peer
from extend_display.borrower import Borrower
from extend_display.connection import CONNECTION, Connection
from extend_display.screens import DESKTOP, Display, Screens
from extend_display.state import Store

from ..unit.borrower_case import Desktop, offer, offered
from ..unit.lender_case import WIDE_ID, Process
from ..unit.test_client import Now

KEY = "7" * 16
DEADLINE = 5


class Hyprland(Desktop):
    def __init__(self):
        super().__init__()
        self.changes = queue.Queue()

    def events(self):
        while True:
            yield self.changes.get(), ""


class Lender:
    """Says yes to everything."""

    SETTINGS = {"resolution": [1920, 1080], "rotation": 0, "scale": 1, "fps": 60}

    def __init__(self):
        up, down = os.pipe(), os.pipe()
        self.stdin, self.stdout = os.fdopen(up[1], "wb"), os.fdopen(down[0], "rb", buffering=0)
        self.reader = os.fdopen(up[0], "rb", buffering=0)
        self.writer = os.fdopen(down[1], "wb")
        self.heard = []
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        channel = peer.Channel(self.reader, self.writer)
        settings = [{"monitor": WIDE_ID, "settings": self.SETTINGS}]
        answers = {
            "hello": ("offer", offer(offered())),
            "preferences": ("accepted", {"monitors": settings}),
            "pair": ("paired", {"monitor": WIDE_ID}),
            "reserve": ("reserved", {"monitors": settings}),
            "show": ("shown", {"monitor": WIDE_ID}),
        }
        self.channel = channel
        while message := channel.receive():
            self.session = message["session"]
            self.heard.append(message["type"])
            if message["type"] == "close":
                break
            if message["type"] in answers:
                kind, fields = answers[message["type"]]
                head = {"v": 1, "type": kind, "session": message["session"]}
                channel.send({**head, **fields})
        self.hang_up()

    def say(self, kind, **fields):
        self.channel.send({"v": 1, "type": kind, "session": self.session, **fields})

    def hang_up(self):
        if not self.writer.closed:
            self.writer.close()

    # What `subprocess.Popen` gives back for SSH
    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        borrower = Borrower(self.store)
        borrower.choose_host("desk")
        borrower.save_offer("desk", offer(offered()))
        borrower.choose(WIDE_ID, "selected", "yes")
        self.store.save(CONNECTION, {"key": KEY, "host": "desk", "phase": "diagnosing"})
        self.hyprland = Hyprland()
        self.lender = None
        self.sunshines = []
        self.skipped = 0  # seconds the connection's clock jumped
        self.inbox = queue.SimpleQueue()
        inboxes = types.SimpleNamespace(SimpleQueue=lambda: self.inbox, Empty=queue.Empty)
        connection = functools.partial(
            Connection,
            popen=self.sunshine,
            api=lambda instance: types.SimpleNamespace(wait_ready=lambda: None),
            background=Now,
            busy=set,
            check_version=lambda: None,
            clock=lambda: time.monotonic() + self.skipped,
        )
        for target, name, value in (
            (client.state, "Store", lambda: self.store),
            (client, "Screens", self.screens),
            (client, "Connection", connection),
            (client.subprocess, "Popen", self.ssh),
            (desktop, "session_environment", dict),
            (client.logging, "basicConfig", lambda stream, **_: stream.close()),
            (client, "queue", inboxes),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))

    def screens(self, store):
        return Screens(store, connect=lambda: self.hyprland, sleep=lambda _: None)

    def ssh(self, argv, **options):
        self.lender = Lender()
        for pipe in (self.lender.stdin, self.lender.stdout, self.lender.reader):
            self.addCleanup(pipe.close)
        return self.lender

    def sunshine(self, argv, **options):
        self.sunshines.append(Process(argv, 1000 + len(self.sunshines)))
        return self.sunshines[-1]

    def phase(self):
        return self.store.load(CONNECTION).get("phase")

    def supervise(self, once_active):
        """Run the supervisor in this thread; `once_active` acts from another one."""
        failures = []

        def wait_for(condition):
            deadline = time.monotonic() + DEADLINE
            while not condition():
                if time.monotonic() > deadline:
                    raise AssertionError("still waiting")
                time.sleep(0.01)

        def act():
            try:
                wait_for(lambda: self.phase() == "active")
                once_active(wait_for)
            except BaseException as error:
                failures.append(error)
                self.lender.hang_up()  # so that the supervisor ends

        actor = threading.Thread(target=act)
        actor.start()
        client.main(["run", KEY])
        actor.join()
        self.lender.thread.join(DEADLINE)
        self.assertEqual(failures, [])

    def assert_given_back(self, code):
        record = self.store.load(CONNECTION)
        self.assertEqual(record["phase"], "idle")
        self.assertEqual(record["error"] and record["error"]["code"], code)
        self.assertEqual(self.hyprland.positions(), {"eDP-1": (0, 0)})
        self.assertEqual(self.store.load(DESKTOP), {})
        self.assertEqual([p.argv for p in self.sunshines if p.poll() is None], [])

    def test_sigterm_disconnects(self):
        def terminate(wait_for):
            self.assertTrue(self.store.held(KEY))
            os.kill(os.getpid(), signal.SIGTERM)

        self.supervise(terminate)

        self.assert_given_back(None)
        self.assertEqual(self.lender.heard[-1], "close")

    def test_the_end_of_ssh_ends_the_connection(self):
        started = time.monotonic()

        self.supervise(lambda wait_for: self.lender.hang_up())

        self.assert_given_back("link_lost")
        self.assertLess(time.monotonic() - started, DEADLINE)  # not by ten seconds of silence

    def test_a_reload_of_hyprland_lays_out_again(self):
        def reload(wait_for):
            self.hyprland.log.clear()
            self.hyprland.changes.put("configreloaded")
            wait_for(lambda: any(entry[0] == "place" for entry in self.hyprland.log))
            os.kill(os.getpid(), signal.SIGTERM)

        self.supervise(reload)

        self.assert_given_back(None)

    def test_what_arrived_during_a_stall_is_heard_before_judging_the_silence(self):
        queued = threading.Event()

        def stall(connection):
            self.skipped += 11
            self.lender.say("heartbeat", video=[WIDE_ID])
            deadline = time.monotonic() + DEADLINE
            while self.inbox.empty() and time.monotonic() < deadline:
                time.sleep(0.01)
            queued.set()

        patch = mock.patch.object(Connection, "_do_reapply_layout", stall)
        patch.start()
        self.addCleanup(patch.stop)

        def reload(wait_for):
            self.hyprland.changes.put("configreloaded")
            self.assertTrue(queued.wait(DEADLINE))
            os.kill(os.getpid(), signal.SIGTERM)

        self.supervise(reload)

        self.assert_given_back(None)  # not `link_lost`

    def test_cleanup_gives_back_what_a_dead_supervisor_left(self):
        self.screens(self.store).create(KEY, [Display("EXTD-1", (1920, 1080), 1, 60, "left")])
        self.assertNotEqual(self.store.load(DESKTOP), {})

        client.main(["cleanup", KEY])

        self.assert_given_back("internal")


if __name__ == "__main__":
    unittest.main()
