"""Borrowing computers and a lending one, joined by real pipes and the real protocol.

Real: Commands, Connection, Session, Screens, Lender, the state files, the codec,
`sunshine.Instance` and `Api`, `moonlight.Video` and the argv both sides build.
Imaginary: Hyprland, the Sunshine and Moonlight processes, systemd, SSH and time.
Nothing runs concurrently: `World.run` advances everything in a fixed order.
"""

import itertools
import json
import logging
import os
import re
import secrets
import select
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from extend_display import client, desktop, hypr, moonlight, peer, sunshine
from extend_display.borrower import Borrower
from extend_display.cli import Commands
from extend_display.connection import CONNECTION, Connection
from extend_display.lender import SESSIONS, Lender
from extend_display.screens import DESKTOP, Screens
from extend_display.serving import Session
from extend_display.state import Store

from ..unit.lender_case import TALL_ID, WIDE_ID, Clock, Done
from .desktops import BorrowerDesktop, LenderDesktop

STEP = 0.5


class _Now:
    def __init__(self, call):
        self.done, self.result, self.error = True, None, None
        try:
            self.result = call()
        except Exception as error:
            self.error = error


class _Process:
    def __init__(self, argv, pid):
        self.argv, self.pid, self.returncode = argv, pid, None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.end(-15)

    def kill(self):
        self.end(-9)

    def wait(self, timeout=None):
        return self.returncode

    def end(self, code):
        if self.returncode is None:
            self.returncode = code


class Pipe:
    """One direction of an SSH channel."""

    def __init__(self):
        read, write = os.pipe()
        self.reader = os.fdopen(read, "rb", buffering=0)
        self.writer = os.fdopen(write, "wb")
        self.channel = peer.Channel(self.reader, self.writer)
        self.finished = False

    def pending(self):
        return not self.finished and bool(select.select([self.reader], [], [], 0)[0])

    def read(self):
        message = self.channel.receive()
        self.finished = message is None
        return message

    def close(self):
        self.writer.close()


class SessionUnit:
    """`extend-display-lend-<key>.service`."""

    def __init__(self, world, address):
        self.world, self.key = world, secrets.token_hex(8)
        self.up, self.down = Pipe(), Pipe()  # to the lender, to the borrower
        self.cut_up = self.cut_down = False
        self.ended = False
        self.alive = world.lender.store.hold(self.key)
        self.moonlights = []
        self.session = Session(
            self.key,
            address,
            world.lender,
            self.down.channel.send,
            popen=lambda argv, **options: world.moonlight(self, argv),
            video=lambda pid: moonlight.Video(pid, proc=world.proc),
            is_paired=lambda host, port, env: moonlight.is_paired(
                host, port, run=world.moonlight_list
            ),
            background=Done,
            notify=lambda argv, env: world.notifications.append(argv),
            card_speed=lambda: 1000,
        )

    def deliver(self):
        message = self.up.read()
        if not self.cut_up:
            with self.world.named("desk"):
                self.session.receive(message)

    def exit(self, *, stop_post=True):
        """The process is gone; systemd kills what is left and runs ExecStopPost."""
        if self.ended:
            return
        self.ended = True
        os.close(self.alive)
        self.down.close()
        for process in self.moonlights:
            process.end(-9)
        if stop_post:
            self.world.lender.cleanup(self.key)

    die = exit


class Computer:
    """A borrowing computer: its state, desktop, commands and supervisor."""

    def __init__(self, world, name, address):
        self.world, self.name, self.address = world, name, address
        self.store = Store(world.directory / name)
        self.desktop = BorrowerDesktop()
        self.screens = Screens(self.store, connect=lambda: self.desktop, sleep=lambda _: None)
        self.connection = self.unit = self.lock = self.key = None
        self.sunshines, self.stopped = [], []
        self.paired = {}  # instance directory -> computers paired with it
        self.passwords = {}
        self.frozen = False  # Sunshine alive but sending no frames
        self.commands = Commands(
            self.store,
            screens=self.screens,
            lender=Lender(self.store, connect=lambda: ({}, _Nothing()), clock=world.clock),
            run=self._systemctl,
            read_offer=self._read_offer,
            environ={},
            ssh_config=world.directory / "no-ssh-config",
            missing=lambda **_: [],
            card_speed=lambda: 1000,
            popen=self._sunshine,
            api=self._api,
            busy=set,
            clock=world.clock,
        )

    # Commands, as the panel runs them

    def use(self, *monitors, **choices):
        for monitor in monitors:
            self.commands.use(monitor, "selected", "yes")
            for key, value in choices.items():
                self.commands.use(monitor, key, value)

    def connect(self, *monitors, **choices):
        """Choose the lender if needed, select, press Connect and let it settle."""
        if not Borrower(self.store).host:
            self.commands.server("desk")
        self.use(*monitors, **choices)
        self.commands.connect()
        self.world.run(until=lambda: self.phase in ("active", "idle"))

    def disconnect(self):
        self.commands.disconnect()
        self.world.run(until=lambda: self.unit is None or self.unit.ended)

    def status(self):
        return self.commands.status()["use"]

    @property
    def record(self):
        return self.store.load(CONNECTION)

    @property
    def phase(self):
        return self.record.get("phase", "idle")

    @property
    def error(self):
        """(code, monitor, holder) of the last failure, or None."""
        error = self.record.get("error")
        return error and (error["code"], error["monitor"], error["holder"])

    # What systemd and SSH do

    def _systemctl(self, argv, **options):
        if argv[0] == "systemd-run":
            self._start(argv[-1])
        elif argv[0] == "systemctl":
            self.deliver_stop()
        elif argv[0] == "hyprctl":
            return json.dumps([{"instance": "x", "wl_socket": "y"}])
        return ""

    def _start(self, key):
        """What `client.run` does with its unit, without its threads."""
        self.key = key
        self.lock = self.store.hold(key)
        self.screens.reconcile()
        self.unit = self.world.open_session(self.address)
        self.connection = Connection(
            key,
            self.record["host"],
            borrower=Borrower(self.store),
            screens=self.screens,
            send=self.unit.up.channel.send,
            env={},
            clock=self.world.clock,
            popen=self._sunshine,
            api=self._api,
            background=_Now,
            busy=set,
            check_version=lambda: None,
        )
        with self.world.named(self.name):
            self.connection.start()

    def running(self):
        return self.lock is not None

    def deliver_stop(self):
        with self.world.named(self.name):
            self.connection.receive("stop")
        self.reap()

    def deliver(self):
        message = self.unit.down.read()
        if self.unit.cut_down:
            return
        with self.world.named(self.name):
            if message is None:
                self.connection.receive("eof")
            else:
                self.connection.receive("message", message)

    def reload(self):
        self.desktop.reload()
        if self.running():
            with self.world.named(self.name):
                self.connection.receive("reload")

    def tick(self):
        with self.world.named(self.name):
            self.connection.tick()

    def reap(self):
        if self.running() and self.connection.done:
            self.exit()

    def exit(self, *, stop_post=True):
        """The supervisor's unit ends; systemd kills the rest and runs ExecStopPost."""
        for process in self.sunshines:
            process.end(-9)
        os.close(self.lock)
        self.lock = None
        self.unit.up.close()
        if stop_post:
            self._cleanup_entrypoint()

    die = exit

    def _cleanup_entrypoint(self):
        """`python -m extend_display.client cleanup KEY`, on this computer."""
        screens = Screens(self.store, connect=lambda: self.desktop, sleep=lambda _: None)
        with (
            mock.patch.object(client.state, "Store", lambda: self.store),
            mock.patch.object(client, "Screens", lambda store: screens),
            mock.patch.object(client.logging, "basicConfig", lambda stream, **_: stream.close()),
        ):
            client.main(["cleanup", self.key])

    def _read_offer(self, host):
        """The real `read_offer`, against a real lending session."""
        unit = self.world.open_session(self.address)
        world = self.world

        class Input:
            def write(self, line):
                unit.up.writer.write(line)
                unit.up.writer.flush()
                unit.deliver()
                world.reap_sessions()

            def flush(self):
                pass

            def close(self):
                unit.up.close()
                unit.deliver()
                world.reap_sessions()

        process = types.SimpleNamespace(
            stdin=Input(), stdout=unit.down.reader, wait=lambda timeout=None: 0, kill=lambda: None
        )
        with self.world.named(self.name):
            return client.read_offer(host, popen=lambda argv, **options: process)

    # Sunshine

    def _sunshine(self, argv, **options):
        process = _Process(argv, self.world.pid())
        config = dict(
            line.split(" = ", 1) for line in Path(argv[1]).read_text().splitlines()
        )
        process.port = int(config["port"])
        process.output = config["output_name"]
        process.directory = Path(argv[1]).parent
        process.request = None  # the PIN a Moonlight is asking with
        self.sunshines.append(process)
        return process

    def sunshine_at(self, port):
        return next((p for p in self.sunshines if p.port == port and p.poll() is None), None)

    def _api(self, instance):
        def connect(timeout):
            return _SunshineWeb(self, instance.web_port - 1)

        return sunshine.Api(instance, connect=connect, clock=self.world.clock, sleep=lambda _: None)


class _SunshineWeb:
    """The HTTPS API of one running instance."""

    def __init__(self, computer, port):
        self.computer, self.port = computer, port

    def request(self, method, path, payload, headers):
        process = self.computer.sunshine_at(self.port)
        if process is None:
            raise ConnectionRefusedError
        self.status, self.body = 200, {"status": True}
        directory = process.directory
        if path == "/api/password":
            self.computer.passwords[directory] = json.loads(payload)["newPassword"]
        elif directory not in self.computer.passwords:
            self.status = 307
        elif path == "/api/csrf-token":
            self.body = {"csrf_token": "t"}
        elif path == "/api/clients/unpair-all":
            self.computer.paired.pop(directory, None)
        elif method == "GET":
            self.body = {"pairings": [{"id": "1"}] if process.request else []}
        else:
            asked = process.request
            self.body = {"status": bool(asked) and asked.pin == json.loads(payload)["pin"]}
            if self.body["status"]:
                self.computer.paired.setdefault(directory, set()).add("desk")
                process.request = None

    def getresponse(self):
        return types.SimpleNamespace(status=self.status, read=lambda: json.dumps(self.body))

    def close(self):
        pass


class _Nothing:
    def monitors(self):
        return ()


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class World:
    def __init__(self, directory, **lender_desktop):
        self.directory = Path(directory)
        self.clock = Clock()
        self.proc = self.directory / "proc"
        self.desk = LenderDesktop(**lender_desktop)
        self.desk.alive = self._running
        self.lender = Lender(
            Store(self.directory / "desk"), connect=lambda: ({}, self.desk), clock=self.clock
        )
        self.person = True  # answer to the pairing question; None: nobody answers
        self.moonlight_opens = True
        self.computers, self.sessions = [], []
        self.moonlights, self.notifications, self.asked = [], [], []
        self.hostname = "desk"
        self._pids = itertools.count(1000)
        self._frames = 0
        self._transforms = [0, lender_desktop.get("tall_transform", 1)]
        self.lend = self._lender_command("lend")
        self.reclaim = self._lender_command("reclaim")

    def _lender_command(self, name):
        commands = Commands(self.lender.store, lender=self.lender)
        return getattr(commands, name)

    def computer(self, name="laptop", address="192.0.2.7"):
        computer = Computer(self, name, address)
        self.computers.append(computer)
        return computer

    def named(self, hostname):
        """Run code as if on the computer called `hostname`."""
        return mock.patch.object(self, "hostname", hostname)

    def pid(self):
        return next(self._pids)

    def open_session(self, address):
        with self.named("desk"):
            unit = SessionUnit(self, address)
        self.sessions.append(unit)
        return unit

    def live_sessions(self):
        return [s for s in self.sessions if not s.ended]

    def reap_sessions(self):
        for unit in self.live_sessions():
            if unit.session.done:
                unit.exit()

    def reload_lender(self):
        """A Hyprland reload there: rotations set by rules are gone, sessions are told."""
        self.desk.reload(self._transforms)
        for unit in self.live_sessions():
            with self.named("desk"):
                unit.session.reload()

    # Moonlight, on the lender

    def moonlight(self, unit, argv):
        process = _Process(argv, self.pid())
        process.host, _, port = argv[2].rpartition(":")
        process.port = int(port)
        unit.moonlights.append(process)
        self.moonlights.append(process)
        borrower = next(c for c in self.computers if c.address == process.host)
        instance = borrower.sunshine_at(process.port)
        if argv[1] == "pair":
            instance.request = types.SimpleNamespace(pin=argv[-1])
        elif self.moonlight_opens:
            title = "Display - Moonlight"
            window = hypr.Window(f"0x{process.pid:x}", process.pid, title, 99, 1, False)
            self.desk.clients.append(window)
        return process

    def moonlight_list(self, argv, **options):
        host, _, port = argv[-1].rpartition(":")
        borrower = next(c for c in self.computers if c.address == host)
        instance = borrower.sunshine_at(int(port))
        if instance is None or "desk" not in borrower.paired.get(instance.directory, ()):
            raise desktop.Failed("moonlight exited with 1")
        return ""

    def streams(self):
        """The Moonlight streams still running."""
        return [p for p in self.moonlights if p.argv[1] == "stream" and p.poll() is None]

    def _running(self, pid):
        return any(p.pid == pid and p.poll() is None for p in self.moonlights)

    def _send_frames(self):
        """Advance the decoder thread of every stream that has an image to show."""
        self._frames += 1
        for unit in self.live_sessions():
            for process in unit.moonlights:
                borrower = next(c for c in self.computers if c.address == process.host)
                source = borrower.sunshine_at(process.port)
                if unit.cut_down or borrower.frozen or process.poll() is not None:
                    continue
                if source is None or source.output not in {
                    m.name for m in borrower.desktop.screens
                }:
                    continue
                task = self.proc / str(process.pid) / "task" / "1"
                task.mkdir(parents=True, exist_ok=True)
                (task / "comm").write_text("FFDecoder\n")
                (task / "status").write_text(f"voluntary_ctxt_switches:\t{self._frames}\n")

    # Time

    def steps(self):
        """One thing at a time: each delivery and each tick, then a yield."""
        self.clock.now += STEP
        self._send_frames()
        for unit in self.live_sessions():
            while not unit.ended and unit.up.pending():
                unit.deliver()
                self.reap_sessions()
                yield
            if not unit.ended:
                unit.session.tick()
                self.reap_sessions()
                yield
        self._answer()
        for computer in self.computers:
            while computer.running() and computer.unit.down.pending():
                computer.deliver()
                computer.reap()
                yield
            if computer.running():
                computer.tick()
                computer.reap()
                yield

    def run(self, seconds=90, *, until=None):
        """Let `seconds` pass, or stop as soon as `until` holds. Returns the time spent."""
        start = self.clock.now
        while self.clock.now - start < seconds:
            if until and until():
                break
            for _ in self.steps():
                if until and until():
                    return self.clock.now - start
        if until and not until():
            raise AssertionError(f"still waiting after {seconds} s")
        return self.clock.now - start

    def _answer(self):
        """Whoever sits at the lender answers what the panel shows there."""
        request = self.lender.status()["request"]
        if request and request["id"] not in self.asked:
            self.asked.append(request["id"])
        if request and self.person is not None:
            self.lender.answer(request["id"], self.person)

    def cut(self, *, up=True, down=True):
        for unit in self.live_sessions():
            unit.cut_up, unit.cut_down = up, down


class Case(unittest.TestCase):
    """A lender sharing its wide monitor, and one computer that borrows."""

    lends = (WIDE_ID,)
    lender_desktop = {}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.world = World(directory.name, **self.lender_desktop)
        self.records = _Records()
        log = logging.getLogger("extend_display")
        log.addHandler(self.records)
        self.addCleanup(log.removeHandler, self.records)
        self.addCleanup(setattr, log, "propagate", log.propagate)
        log.propagate = False
        hostname = mock.patch("socket.gethostname", lambda: self.world.hostname)
        hostname.start()
        self.addCleanup(hostname.stop)
        self.addCleanup(self._close)
        for monitor in self.lends:
            self.world.lend(monitor, "lent", "yes")
        self.laptop = self.world.computer()

    def _close(self):
        for computer in self.world.computers:
            if computer.running():
                computer.exit(stop_post=False)
        for unit in self.world.sessions:
            unit.exit(stop_post=False)
            unit.up.close()
            unit.up.reader.close()
            unit.down.reader.close()

    def assert_given_back(self, *computers):
        """Both desktops are as before and no process or reservation is left."""
        for computer in computers or (self.laptop,):
            self.assertEqual(computer.phase, "idle")
            self.assertEqual(computer.desktop.virtual(), {})
            self.assertEqual(computer.desktop.positions(), {"eDP-1": (0, 0)})
            self.assertEqual(computer.desktop.stranded, [])
            for window in computer.desktop.windows():
                self.assertEqual(computer.desktop.on(window.address), "eDP-1")
            self.assertEqual(computer.store.load(DESKTOP), {})
            self.assertEqual([p.argv for p in computer.sunshines if p.poll() is None], [])
        self.assertEqual(self.world.live_sessions(), [])
        self.assertEqual(self.world.lender.store.load(SESSIONS), {})
        self.assertEqual([p.argv for p in self.world.moonlights if p.poll() is None], [])
        self.assertEqual(
            self.world.desk.transforms(), [0, self.lender_desktop.get("tall_transform", 1)]
        )


BOTH = (WIDE_ID, TALL_ID)
