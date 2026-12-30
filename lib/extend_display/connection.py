"""One connection on the borrowing side: events in, actions carried out.

`session.transition` decides; this module turns what arrives into events and
does what it asks. Nothing here may block for long, or heartbeats stop: waits
for Sunshine run in the background.
"""

import logging
import secrets
import socket
import subprocess
import time

from . import Rejected, desktop, geometry, protocol, state, sunshine, terms
from . import session as phases
from .background import Task
from .borrower import allowed_choices, busy_ports, effective
from .screens import Display

CONNECTION = "connection"
HEARTBEAT = 2
STARTUP = 5  # seconds the supervisor has to take its lock
# Errors a later offer makes stale: it disproves the first two; Prepare fixes the last.
_STALE_AFTER_AN_OFFER = frozenset({"unreachable", "bad_version", "no_moonlight"})
_PIN_RETRY = 1
_PORT_PATIENCE = 5  # seconds a UDP socket has to leave a screen's port

log = logging.getLogger(__name__)


def error_of(code, **detail):
    return {"code": code, "field": None, "monitor": None, "holder": None, **detail}


def local_name():
    return terms.clean_text(socket.gethostname())


def is_alive(store, clock=time.monotonic):
    """Whether a connection is running, or has just been started."""
    record = store.load(CONNECTION)
    if record.get("phase", "idle") == "idle":
        return False
    starting = 0 <= clock() - record.get("started", 0) < STARTUP
    return store.held(record["key"]) or starting


def stale_after_an_offer(error):
    """Whether this stored error no longer holds once an offer has been read."""
    return bool(error) and error["code"] in _STALE_AFTER_AN_OFFER


def clear_error(store, clock=time.monotonic):
    """Forget how the last connection ended; a live one keeps its record."""
    if not is_alive(store, clock):
        store.save(CONNECTION, {})


def choose_host(borrower, host, clock=time.monotonic):
    """Borrow from `host` from now on; an error about another computer goes."""
    changed = host != borrower.host
    borrower.choose_host(host)
    if changed:
        clear_error(borrower.store, clock)


def expected_settings(offered, choices):
    """What `reserved` must say about an offered monitor; None if that is out of range."""
    wanted = effective(offered, choices)
    in_range = allowed_choices({**offered, "allow_changes": True}, wanted) == wanted
    return wanted if in_range else None


class _Stream:
    """The Sunshine instance of one monitor."""

    def __init__(self, monitor, instance):
        self.monitor = monitor
        self.instance = instance
        self.process = None
        self.api = None
        self.ready = None
        self.pin = f"{secrets.randbelow(10_000):04d}"
        self.asked = False
        self.confirmed = False  # by the lender
        self.paired = False
        self.submission = None
        self.next_submission = 0

    @property
    def submitting(self):
        return self.submission is not None and not self.submission.done

    @property
    def outcome(self):
        """What `Api.submit_pin` answered last; None also while there is no answer."""
        return None if self.submission is None else self.submission.result


class Connection:
    """Driven by `start`, `receive` for each thing that happens and `tick`."""

    def __init__(
        self,
        key,
        host,
        *,
        borrower,
        screens,
        send,
        env,
        clock=time.monotonic,
        popen=subprocess.Popen,
        api=sunshine.Api,
        background=Task,
        busy=busy_ports,
        check_version=sunshine.check_version,
    ):
        self.state = phases.State()
        self._key = key
        self._host = host
        self._borrower = borrower
        self._screens = screens
        self._send_message = send
        self._env = env
        self._clock = clock
        self._popen = popen
        self._new_api = api
        self._background = background
        self._busy = busy
        self._check_version = check_version
        self._session = secrets.token_hex(16)
        self._greeted = False
        self._offered = False
        self._next_beat = 0
        self._streams = []
        self._port_deadline = 0
        self._expected = {}  # monitor id -> wire settings asked for
        self._granted = {}  # monitor id -> wire settings
        self._showing = False
        self._detail = {}
        self.done = False

    def start(self):
        monitors = tuple(self._borrower.selected(self._host))
        self._guard(lambda: self._apply("start", monitors=monitors))

    def receive(self, kind, value=None):
        """("message", dict) ("eof") ("rejected", Rejected) ("reload") or ("stop")."""
        if self.done:
            return
        if kind == "message":
            self._guard(lambda: self._handle(value))
        elif kind == "eof":
            self._guard(lambda: self._apply("failed", code=self._lost()))
        elif kind == "rejected":
            self._guard(lambda: self._apply("failed", code=value.code))
        elif kind == "reload":
            self._guard(lambda: self._apply("config_reloaded"))
        else:
            self._guard(lambda: self._apply("disconnect"))

    def tick(self):
        for step in (lambda: self._apply("tick"), self._beat, self._follow_streams):
            if not self.done:
                self._guard(step)

    def _guard(self, step):
        try:
            step()
        except Rejected as error:
            self._note(error.code, field=error.field, monitor=error.monitor, holder=error.holder)
            self._apply("failed", code=error.code)
        except Exception:
            log.exception("the connection failed")
            self._apply("failed", code="internal")

    def _apply(self, kind, **fields):
        previous = self.state.phase
        event = phases.Event(kind, self._session, **fields)
        self.state, actions = phases.transition(self.state, event, self._clock())
        if self.state.phase != previous:
            try:
                self._record()
            except Exception:  # a full disk must not keep the desktop from coming back
                log.exception("the phase could not be written down")
        for action in actions:
            getattr(self, f"_do_{action}")()

    def _note(self, code, **detail):
        self._detail = {"code": code, **{k: v for k, v in detail.items() if v}}

    def _record(self):
        code = self.state.error
        detail = self._detail if self._detail.get("code") == code else {}
        with self._borrower.store.update(CONNECTION) as record:
            if record.get("key") == self._key:
                record["phase"] = self.state.phase
                record["error"] = code and error_of(**{**detail, "code": code})

    def _send(self, kind, **fields):
        head = {"v": protocol.VERSION, "type": kind, "session": self._session}
        try:
            self._send_message({**head, **fields})
        except desktop.Failed:
            raise Rejected(self._lost()) from None

    def _lost(self):
        """The code for SSH ending: before the first offer there was no link to lose."""
        return "link_lost" if self._offered else "unreachable"

    def _handle(self, message):
        if message["session"] != self._session:
            raise Rejected("bad_message")
        kind = message["type"]
        phase = self.state.phase
        if kind == "heartbeat":
            self._apply("heartbeat", monitors=tuple(message["video"]))
        elif kind == "offer" and phase == "diagnosing":
            self._offered = True
            self._borrower.save_offer(self._host, message)
            monitors = self.state.monitors
            self._send("preferences", monitors=self._borrower.requests(self._host, monitors))
        elif kind == "accepted" and phase == "diagnosing":
            self._apply("diagnosed")
        elif kind == "paired" and phase == "pairing":
            for stream in self._streams:
                if stream.monitor == message["monitor"]:
                    stream.confirmed = True
                    self._follow_pairing(stream)
        elif kind == "reserved" and phase == "reserving":
            self._granted = self._check_granted(message["monitors"])
            self._apply("reserved")
        elif kind == "shown" and phase == "showing":
            self._apply("shown", monitors=(message["monitor"],))
        elif kind == "reclaim":
            self._note("reclaimed", monitor=message["monitor"])
            self._apply("reclaimed", code="reclaimed")
        elif kind in ("error", "close"):
            code = message.get("code", "link_lost")
            self._note(code, monitor=message.get("monitor"), holder=message.get("holder"))
            self._apply("failed", code=code)
        elif phase != "cleaning":
            raise Rejected("bad_message")

    def _check_granted(self, monitors):
        """The lender does not get to choose the size of what is created here."""
        granted = {m["monitor"]: m["settings"] for m in monitors}
        for monitor in self.state.monitors:
            if monitor not in granted:
                raise Rejected("bad_message")
            if granted[monitor] != self._expected.get(monitor):
                raise Rejected("invalid_value", field="settings", monitor=monitor)
        return granted

    def _do_diagnose(self):
        if not self.state.monitors:
            raise Rejected("no_monitors")
        self._check_version()
        self._greeted = True
        forgot = {"forgotten": True} if self._borrower.has_forgotten(self._host) else {}
        self._send("hello", name=local_name(), **forgot)

    def _do_pair(self):
        self._port_deadline = self._clock() + _PORT_PATIENCE
        self._open_streams()

    def _open_streams(self):
        """Start pairing, unless a port is worth a little more waiting; `tick` comes back."""
        busy = self._busy()
        waiting = self._clock() < self._port_deadline
        if waiting and self._borrower.passing_collision(self._host, self.state.monitors, busy):
            return
        outputs = [f"{state.OUTPUT_PREFIX}{n}" for n in range(1, len(self.state.monitors) + 1)]
        instances = self._borrower.instances(
            self._host, self.state.monitors, busy, outputs=outputs
        )
        self._streams = [_Stream(m, i) for m, i in zip(self.state.monitors, instances)]
        # Their outputs do not exist yet, so they must not find a screen to capture.
        env = sunshine.without_screen(self._env)
        for stream in self._streams:
            self._start_sunshine(stream, env)

    def _do_reserve(self):
        self._stop_sunshine()
        offered = {m["monitor"]: m for m in self._borrower.offer(self._host)["monitors"]}
        choices = self._borrower.choices(self._host)
        self._expected = {
            key: expected_settings(offered[key], choices.get(key, {}))
            for key in self.state.monitors
            if key in offered
        }
        self._send("reserve", monitors=self._borrower.requests(self._host, self.state.monitors))

    def _do_show(self):
        choices = self._borrower.choices(self._host)
        displays = []
        for stream in self._streams:
            granted = self._granted[stream.monitor]
            displays.append(
                Display(
                    stream.instance.output,
                    geometry.virtual_size(granted["resolution"], granted["rotation"]),
                    granted["scale"],
                    granted["fps"],
                    choices.get(stream.monitor, {}).get("side", "right"),
                )
            )
        self._screens.create(self._key, displays)
        # A fresh start, so that capture begins with the output in place.
        for stream in self._streams:
            self._start_sunshine(stream, self._env)

    def _do_reapply_layout(self):
        self._screens.apply(self._key)

    def _do_cleanup(self):
        try:
            self._screens.cleanup(self._key, self._stop_streams)
        except Exception:
            log.exception("cleanup failed; it runs again when the unit stops")
        finally:
            self._stop_sunshine()
            self._apply("cleaned")
            self.done = True

    def _stop_streams(self):
        if self._greeted:
            code = {"code": self.state.error} if self.state.error in protocol.ERROR_CODES else {}
            try:
                self._send("close", **code)
            except Rejected:
                pass
        self._stop_sunshine()

    def _start_sunshine(self, stream, env):
        stream.instance.prepare()
        quiet = subprocess.DEVNULL
        stream.process = self._popen(
            stream.instance.argv(), env=env, stdin=quiet, stdout=quiet, stderr=quiet
        )
        stream.api = self._new_api(stream.instance)
        stream.ready = self._background(stream.api.wait_ready)

    def _stop_sunshine(self):
        running = [stream for stream in self._streams if stream.process is not None]
        try:
            sunshine.stop(*(stream.process for stream in running))
        except OSError:
            log.exception("a Sunshine process could not be stopped")
        for stream in running:
            stream.process = stream.ready = None

    def _beat(self):
        now = self._clock()
        if self._greeted and self.state.phase != "cleaning" and now >= self._next_beat:
            self._next_beat = now + HEARTBEAT
            self._send("heartbeat", video=[])

    def _follow_streams(self):
        if self.state.phase == "pairing" and not self._streams:
            self._open_streams()
        running = [s for s in self._streams if s.process is not None]
        for stream in running:
            if stream.process.poll() is not None:
                raise desktop.Failed("Sunshine ended")
            if stream.ready.done and stream.ready.error:
                raise stream.ready.error
        if self.state.phase == "pairing":
            for stream in running:
                if stream.ready.done and not stream.asked:
                    stream.asked = True
                    pair = {"port": stream.instance.port, "pin": stream.pin}
                    self._send("pair", monitor=stream.monitor, **pair)
                elif stream.asked:
                    self._follow_pairing(stream)
        elif self.state.phase == "showing" and not self._showing:
            if running and all(s.ready.done for s in running):
                self._showing = True
                self._send(
                    "show",
                    monitors=[{"monitor": s.monitor, "port": s.instance.port} for s in running],
                )

    def _follow_pairing(self, stream):
        if stream.paired:
            return
        step = phases.pairing_step(stream.confirmed, stream.submitting, stream.outcome)
        if step == "reject":
            raise Rejected("pair_rejected", monitor=stream.monitor)
        if step == "paired":
            stream.paired = True
            if stream.outcome:
                stream.instance.confirm()
            self._borrower.remember_forgotten(self._host, False)
            self._apply("paired", monitors=(stream.monitor,))
        elif step == "submit" and self._clock() >= stream.next_submission:
            # Until the lender's Moonlight asks, there is nothing to answer.
            self._submit(stream)

    def _submit(self, stream):
        stream.next_submission = self._clock() + _PIN_RETRY
        name = self._borrower.offer(self._host).get("name", self._host)
        api, pin = stream.api, stream.pin
        stream.submission = self._background(lambda: api.submit_pin(pin, name))
