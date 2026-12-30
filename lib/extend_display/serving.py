"""One borrower's session on the lending side."""

import html
import logging
import secrets
import shutil
import socket
import subprocess

from . import Rejected, desktop, geometry, moonlight, protocol, reservation, settings, terms
from . import session as phases
from .background import Task
from .lender import SESSIONS
from .setup_texts import language, text

HEARTBEAT = 2
_PAIR_RECHECK = 1
_RECONNECT_WAIT = 5  # less than the borrower's deadline for a reply

log = logging.getLogger(__name__)


class _Display:
    def __init__(self, description, process):
        self.description = description
        self.process = process
        self.video = None
        self.shown = False
        self.last_video = None
        self.arriving = False
        self.gone_since = None


class _Pairing:
    def __init__(self, monitor, port, pin, deadline):
        self.monitor, self.port, self.pin = monitor, port, pin
        self.deadline = deadline
        self.check = None
        self.process = None
        self.exited = False
        self.recheck = 0


class Session:
    """Driven by `receive` for each thing read and `tick` a few times a second."""

    def __init__(
        self,
        key,
        address,
        lender,
        send,
        *,
        popen=subprocess.Popen,
        video=moonlight.Video,
        is_paired=moonlight.is_paired,
        background=Task,
        notify=desktop.run,
        card_speed=terms.card_speed,
        which=shutil.which,
        language=language,
    ):
        self.done = False
        self._key = key
        self._address = address
        self._lender = lender
        self._send_message = send
        self._popen = popen
        self._new_video = video
        self._is_paired = is_paired
        self._background = background
        self._notify = notify
        self._card_speed = card_speed
        self._which = which
        self._language = language
        self._reservation = None  # (message, deadline) not decided yet
        self._session = None
        self._name = None
        self._last_heard = lender.clock()
        self._next_beat = 0
        self._approved = False
        self._notice = None  # id of the notification that asks for an answer
        self._pairings = []
        self._granted = {}  # monitor id -> (description, Settings)
        self._displays = {}  # monitor id -> _Display
        self._show_deadline = None

    def receive(self, item):
        """A message, None at end of input, or the Rejected that reading raised."""
        if self.done:
            return
        try:
            if item is None:
                self.finish()
            elif isinstance(item, Exception):
                raise item
            else:
                self._last_heard = self._lender.clock()
                self._handle(item)
        except Exception as error:
            self._fail(error)

    def reload(self):
        """Hyprland reloaded its configuration, which forgets the rotations we set."""
        if self.done:
            return
        try:
            self._lender.reapply_rotations(self._key)
        except Exception as error:
            self._fail(error)

    def tick(self):
        if self.done:
            return
        try:
            if phases.link_lost(self._last_heard, self._lender.clock()):
                self.finish("link_lost")
                return
            steps = (
                self._obey_reclaim,
                self._decide_reservation,
                self._pair,
                self._place_windows,
                self._beat,
            )
            for step in steps:
                if not self.done:
                    step()
        except Exception as error:
            self._fail(error)

    def finish(self, code=None, *, kind="close", **detail):
        """Tell the borrower why, if there is a why, and give everything back."""
        if self.done:
            return
        self.done = True
        if code:
            try:
                self._send(kind, code=code, **detail)
            except (desktop.Failed, Rejected):
                pass
        for process in [d.process for d in self._displays.values()] + [
            p.process for p in self._pairings
        ]:
            _stop(process)
        self._withdraw_notice()
        try:
            self._lender.cleanup(self._key)
        except Exception:
            log.exception("cleanup failed; it runs again when the unit stops")

    def _fail(self, error):
        if isinstance(error, Rejected):
            if self._session is None:
                self.finish()
                return
            detail = {"monitor": error.monitor, "holder": error.holder}
            self.finish(error.code, kind="error", **{k: v for k, v in detail.items() if v})
        else:
            log.error("the session failed", exc_info=error)
            self.finish("internal" if self._session else None, kind="error")

    def _send(self, kind, **fields):
        self._send_message(
            {"v": protocol.VERSION, "type": kind, "session": self._session, **fields}
        )

    def _handle(self, message):
        kind = message["type"]
        if self._session is None:
            if kind != "hello":
                raise Rejected("bad_message")
            self._open(message)
        elif message["session"] != self._session:
            raise Rejected("bad_message")
        elif kind in ("close", "error"):
            self.finish()
        elif kind == "preferences":
            self._accept(message)
        elif kind == "pair":
            self._queue_pairing(message)
        elif kind == "reserve" and not self._displays:
            self._reservation = (message, self._lender.clock() + _RECONNECT_WAIT)
            self._decide_reservation()
        elif kind == "show" and not self._displays:
            self._show(message)
        elif kind != "heartbeat":
            raise Rejected("bad_message")

    def _open(self, hello):
        self._session, self._name = hello["session"], hello["name"]
        self._lender.reconcile()
        if hello.get("forgotten"):
            self._lender.forget(self._address)
        with self._lender.store.update(SESSIONS) as sessions:
            sessions[self._key] = {"name": self._name, "address": self._address}
        own = self._earlier_sessions()
        holders = self._lender.holders(but={self._key, *own})
        offered = []
        for key, (monitor, lending) in self._lender.monitors(undoing=own).items():
            if lending.lent:
                offer = {
                    "monitor": key,
                    "name": terms.clean_text(monitor.description),
                    **terms.view(lending),
                }
                if key in holders:
                    offer["holder"] = holders[key]
                offered.append(offer)
        name = terms.clean_text(socket.gethostname())
        speed = self._card_speed()
        link = {} if speed is None else {"link_speed": speed}
        self._send("offer", name=name, monitors=offered[: protocol.MAX_MONITORS], **link)

    def _earlier_sessions(self):
        """Live sessions of this same computer: it does not hold anything against itself."""
        return {
            key
            for key, record in self._lender.live_sessions().items()
            if key != self._key and record.get("address") == self._address
        }

    def _decide(self, message, table, monitors):
        requested = [
            (item["monitor"], settings.Overrides(**item["choices"])) for item in message["monitors"]
        ]
        table, granted = reservation.decide(
            table,
            {key: lending for key, (_, lending) in monitors.items()},
            requested,
            owner=self._name,
            session=self._key,
            now=self._lender.clock(),
        )
        granted = {key: (monitors[key][0].description, value) for key, value in granted.items()}
        return table, granted

    def _accept(self, message):
        own = self._earlier_sessions()
        live = self._lender.live_sessions()
        others = {k: v for k, v in live.items() if k not in own}
        monitors = self._lender.monitors(undoing=own)
        _, granted = self._decide(message, terms.reservations(others), monitors)
        self._send("accepted", monitors=_effective(granted))

    def _decide_reservation(self):
        """Reserve now, unless an earlier session of this computer is still finishing."""
        if self._reservation is None:
            return
        message, deadline = self._reservation
        if self._lender.clock() < deadline:
            own = self._earlier_sessions()
            held = self._lender.holders(but=set(self._lender.live_sessions()) - own)
            if any(item["monitor"] in held for item in message["monitors"]):
                return
        self._reservation = None
        self._lender.reconcile()
        with self._lender.store.update(SESSIONS) as sessions:
            if not self._lender.accepts(self._address):
                raise Rejected("pair_rejected")
            live = {k: v for k, v in sessions.items() if self._lender.store.held(k)}
            table, self._granted = self._decide(
                message, terms.reservations(live), self._lender.monitors()
            )
            sessions[self._key]["reservations"] = [
                [r.monitor, r.expires] for r in table if r.session == self._key
            ]
        self._send("reserved", monitors=_effective(self._granted))

    def _queue_pairing(self, message):
        found = self._lender.monitors().get(message["monitor"])
        if found is None or not found[1].lent:
            raise Rejected("not_lent", monitor=message["monitor"])
        if not self._which("moonlight"):  # before anyone is asked to accept
            raise Rejected("no_moonlight")
        if len(self._pairings) >= protocol.MAX_MONITORS:
            raise Rejected("bad_message")
        deadline = self._lender.clock() + phases.PAIR_TIMEOUT
        self._pairings.append(
            _Pairing(message["monitor"], message["port"], message["pin"], deadline)
        )

    def _pair(self):
        if not self._pairings:
            return
        pairing, now = self._pairings[0], self._lender.clock()
        if now >= pairing.deadline:
            raise Rejected("pair_timeout", monitor=pairing.monitor)
        if pairing.check is None:
            if now >= pairing.recheck:
                pairing.exited = bool(pairing.process) and pairing.process.poll() is not None
                pairing.check = self._check_paired(pairing.port)
        if pairing.check is None or not pairing.check.done:
            return
        if pairing.check.result:
            if self._has_approval(pairing):
                self._complete(pairing)
        elif pairing.process is None:
            if self._has_approval(pairing):
                pairing.process = self._launch(
                    moonlight.pair_argv(self._address, pairing.port, pairing.pin)
                )
                pairing.check, pairing.recheck = None, now + _PAIR_RECHECK
        elif pairing.exited:
            raise Rejected("pair_rejected", monitor=pairing.monitor)
        else:
            pairing.check, pairing.recheck = None, now + _PAIR_RECHECK

    def _complete(self, pairing):
        _stop(pairing.process)
        self._pairings.pop(0)
        self._set_request(None)
        if self._approved:
            self._lender.accept(self._address, self._name)
            self._approved = False  # from here on the list decides, so that revoking counts
        self._send("paired", monitor=pairing.monitor)

    def _check_paired(self, port):
        address, env = self._address, self._lender.env
        return self._background(lambda: self._is_paired(address, port, env=env))

    def _has_approval(self, pairing):
        """A person accepts a computer once; until then, ask on this computer."""
        if self._approved or self._lender.accepts(self._address):
            return True
        request = self._lender.store.load(SESSIONS).get(self._key, {}).get("request")
        if request is None:
            self._set_request(
                {"id": secrets.token_hex(8), "expires": pairing.deadline, "answer": None}
            )
            self._announce_request()
        elif request["answer"] is False:
            raise Rejected("pair_rejected", monitor=pairing.monitor)
        elif request["answer"]:
            self._approved = True
            self._set_request(None)
        return self._approved

    def _set_request(self, request):
        with self._lender.store.update(SESSIONS) as sessions:
            sessions[self._key]["request"] = request
        if request is None:
            self._withdraw_notice()

    def _announce_request(self):
        # Notification servers read markup in the body.
        body = text(self._language(), "pair_request", html.escape(self._name))
        argv = ["notify-send", "--app-name=Extend Display", "--expire-time=60000", "--print-id"]
        try:
            shown = self._notify([*argv, "--", "Extend Display", body], env=self._lender.env)
            self._notice = int(shown)
        except (desktop.Failed, ValueError):
            log.warning("the pairing request could not be notified")

    def _withdraw_notice(self):
        """Once nobody is waiting for an answer; it would stay on top of the picture."""
        if self._notice is None:
            return
        service = "org.freedesktop.Notifications"
        argv = ["gdbus", "call", "--session", "--dest", service]
        argv += ["--object-path", "/org/freedesktop/Notifications"]
        argv += ["--method", f"{service}.CloseNotification", str(self._notice)]
        self._notice = None
        try:
            self._notify(argv, env=self._lender.env)
        except desktop.Failed:
            log.warning("the pairing notification could not be closed")

    def _show(self, message):
        wanted = message["monitors"]
        if len({item["monitor"] for item in wanted}) != len(wanted):
            raise Rejected("bad_message")
        for item in wanted:
            key = item["monitor"]
            if key not in self._granted:
                raise Rejected("not_lent", monitor=key)
        self._show_deadline = self._lender.clock() + phases.SHOW_TIMEOUT
        for item in wanted:
            key = item["monitor"]
            description, chosen = self._granted[key]
            monitor = self._lender.hyprland.monitor_described(description)
            if monitor is None:
                raise Rejected("show_timeout", monitor=key)
            self._lender.rotate(self._key, monitor, chosen.rotation)
            argv = moonlight.stream_argv(
                self._address,
                item["port"],
                resolution=geometry.virtual_size(chosen.resolution, chosen.rotation),
                fps=chosen.fps,
            )
            try:
                self._displays[key] = _Display(description, self._launch(argv))
            except OSError:
                log.exception("moonlight did not start")
                raise Rejected("show_timeout", monitor=key) from None

    def _launch(self, argv):
        quiet = subprocess.DEVNULL
        return self._popen(argv, env=self._lender.env, stdin=quiet, stdout=quiet, stderr=quiet)

    def _place_windows(self):
        waiting = {key: d for key, d in self._displays.items() if not d.shown}
        for key, display in waiting.items():
            if display.process.poll() is not None or self._lender.clock() >= self._show_deadline:
                raise Rejected("show_timeout", monitor=key)
            try:
                placed = self._place(display)
            except desktop.Failed:
                log.warning("hyprland did not answer while placing a window")
                continue
            if not placed:
                continue
            if display.video is None:
                display.video = self._new_video(display.process.pid)
            if display.video.arriving():
                display.shown = display.arriving = True
                display.last_video = self._lender.clock()
                self._send("shown", monitor=key)

    def _place(self, display):
        """Whether the stream window is full screen on its monitor; moves it if not."""
        hyprland = self._lender.hyprland
        monitor = hyprland.monitor_described(display.description)
        window = next(
            (
                w
                for w in hyprland.windows()
                if moonlight.is_stream_window(w, display.process.pid)
            ),
            None,
        )
        if monitor is None or window is None:
            return False
        if window.monitor == monitor.id and window.fullscreen:
            return True
        hyprland.move_window(window.address, monitor=monitor.name)
        hyprland.fullscreen(window.address)
        return False

    def _obey_reclaim(self):
        record = self._lender.store.load(SESSIONS).get(self._key, {})
        for key in record.get("reclaim", ()):
            if key not in self._granted:
                continue
            description, _ = self._granted.pop(key)
            if display := self._displays.pop(key, None):
                _stop(display.process)
            self._send("reclaim", monitor=key)
            # Restored before it is released: the next borrower must find it as it was.
            self._lender.restore(self._key, description)
            with self._lender.store.update(SESSIONS) as sessions:
                mine = sessions[self._key]
                mine["reclaim"] = [m for m in mine.get("reclaim", ()) if m != key]
                mine["reservations"] = [r for r in mine.get("reservations", ()) if r[0] != key]

    def _beat(self):
        now = self._lender.clock()
        if self._session is None or now < self._next_beat:
            return
        self._next_beat = now + HEARTBEAT
        for key, display in self._displays.items():
            if not display.shown:
                continue
            display.arriving = display.process.poll() is None and display.video.arriving()
            if display.arriving:
                display.last_video = now
            # A cut stream leaves Moonlight alive behind a dialog: ending it is on us.
            elif display.process.poll() is not None or now - display.last_video > (
                phases.VIDEO_TIMEOUT
            ):
                self.finish("video_lost")
                return
        self._renew(now)
        if self.done:
            return
        self._send("heartbeat", video=[k for k, d in self._displays.items() if d.arriving])
        # Last: a Hyprland that hangs must not hold back the heartbeat or the reservation.
        self._watch_monitors(now)

    def _watch_monitors(self, now):
        if not self._displays:
            return
        try:
            described = [m.description for m in self._lender.hyprland.monitors()]
            for key, display in self._displays.items():
                if described.count(display.description) != 1:
                    if display.gone_since is None:
                        display.gone_since = now
                    elif terms.monitor_gone(display.gone_since, now):
                        self.finish("monitor_gone", kind="error", monitor=key)
                        return
                elif display.gone_since is not None:
                    display.gone_since = None
                    if display.shown:  # Hyprland moved the window elsewhere meanwhile
                        self._place(display)
        except desktop.Failed:
            log.warning("hyprland did not answer while looking for a monitor")

    def _renew(self, now):
        if not self._granted:
            return
        with self._lender.store.update(SESSIONS) as sessions:
            mine = {self._key: sessions[self._key]}
            table = reservation.renew(terms.reservations(mine), self._key, now)
            sessions[self._key]["reservations"] = [[r.monitor, r.expires] for r in table]
        if len(table) < len(self._granted):
            self.finish("link_lost")


def _effective(granted):
    return [
        {"monitor": key, "settings": terms.wire(value)} for key, (_, value) in granted.items()
    ]


def _stop(process):
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    except OSError:
        log.exception("a Moonlight process could not be stopped")
