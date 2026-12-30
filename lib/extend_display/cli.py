"""The commands of docs/protocol.md.

Success prints nothing but `status --json`; failure prints one error code to
standard error and exits 1.
"""

import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from . import (
    Rejected,
    client,
    connection,
    desktop,
    ports,
    protocol,
    server,
    setup_plan,
    state,
    sunshine,
    terms,
)
from . import session as phases
from .borrower import Borrower, busy_ports, effective, fps_options, hosts_in, slow_link
from .lender import Lender
from .screens import Screens, rect_of

_STARTUP = 5  # seconds the supervisor has to take its lock
_COMMANDS = "commands"


class Commands:
    def __init__(
        self,
        store=None,
        *,
        screens=None,
        lender=None,
        run=desktop.run,
        read_offer=client.read_offer,
        environ=os.environ,
        ssh_config=None,
        which=shutil.which,
        missing=setup_plan.missing,
        card_speed=terms.card_speed,
        popen=subprocess.Popen,
        api=sunshine.Api,
        busy=busy_ports,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.store = store or state.Store()
        self.borrower = Borrower(self.store)
        self.screens = screens or Screens(self.store)
        self.lender = lender or Lender(self.store)
        self._run = run
        self._read_offer = read_offer
        self._environ = environ
        self._ssh_config = ssh_config or Path.home() / ".ssh/config"
        self._which = which
        self._missing = missing
        self._card_speed = card_speed
        self._popen = popen
        self._api = api
        self._busy = busy
        self._clock = clock
        self._sleep = sleep

    def status(self):
        """Everything the panel draws, from local state only."""
        record = self.store.load(connection.CONNECTION)
        phase, error = record.get("phase", "idle"), record.get("error")
        if phase != "idle" and not self._alive():
            phase, error = "idle", error or connection.error_of("internal")
        lend = self.lender.status()
        lending = any(monitor["lent"] for monitor in lend["monitors"])
        return {
            "v": protocol.VERSION,
            "use": {
                "state": phases.BAR_STATE[phase],
                "phase": phase,
                **self._borrowing(phase),
                "error": error,
                "input": self.borrower.input,
            },
            "lend": lend,
            "setup": {"missing": self._missing(lending=lending, store=self.store, which=self._which)},
        }

    def server(self, host):
        with self._exclusive():
            if self._alive() and host != self.store.load(connection.CONNECTION)["host"]:
                raise Rejected("invalid_value", field="destination")
            changed = host != self.borrower.host
            self.borrower.choose_host(host)
            if changed:
                self._clear_error()
            self._refresh(host)

    def refresh(self):
        with self._exclusive():
            self._refresh(self._host())

    def use(self, monitor, key, value):
        self.borrower.choose(monitor, key, value)

    def input(self, reply):
        if reply not in ("yes", "no"):
            raise Rejected("invalid_value", field="input")
        self.borrower.set_input(reply == "yes")

    def connect(self):
        with self._exclusive():
            self._connect()

    def disconnect(self):
        with self._exclusive():
            self._disconnect()

    def toggle(self):
        with self._exclusive():
            self._disconnect() if self._alive() else self._connect()

    def forget(self):
        """Unpair every identity made for the chosen lender; the identities stay."""
        with self._exclusive():
            host = self._host()
            if self._alive():
                self._disconnect(wait=True)
            self._clear_error()
            # Before unpairing: whatever fails next, the lender has to ask again.
            self.borrower.remember_forgotten(host)
            # Without a graphical session it waits for the next connect or disconnect.
            with suppress(Rejected, desktop.Failed):
                self.screens.reconcile()
            known = self.borrower.known(host)
            if not known:
                return
            env = sunshine.without_screen(self._environ)
            busy = self._busy()
            with _unwinding_on_sigterm():
                for key, port in known.items():
                    if not busy.isdisjoint(ports.Ports(port).used):
                        others = (ports.Ports(base).used for base in known.values())
                        port = ports.allocate(1, busy.union(*others))[0].base  # only for this call
                    instance = self.borrower.instance(key, port, state.OUTPUT_PREFIX + "1")
                    self._unpair(instance, env)

    def lend(self, monitor, key, value):
        self.lender.lend(monitor, key, value)

    def answer(self, request, reply):
        if reply not in ("yes", "no"):
            raise Rejected("invalid_value", field="answer")
        self.lender.answer(request, reply == "yes")

    def reclaim(self, monitor):
        self.lender.reclaim(monitor)

    def revoke(self, computer):
        self.lender.revoke(computer)

    @contextmanager
    def _exclusive(self):
        with self.store.update(_COMMANDS):
            yield

    def _clear_error(self):
        """Forget how the last connection ended; a live one keeps its record."""
        if not self._alive():
            self.store.save(connection.CONNECTION, {})

    def _host(self):
        if not self.borrower.host:
            raise Rejected("no_server")
        return self.borrower.host

    def _refresh(self, host):
        self.borrower.save_offer(host, self._read_offer(host))

    def _alive(self):
        record = self.store.load(connection.CONNECTION)
        if record.get("phase", "idle") == "idle":
            return False
        starting = 0 <= self._clock() - record.get("started", 0) < _STARTUP
        return self.store.held(record["key"]) or starting

    def _connect(self):
        if self._alive():
            return
        self.screens.reconcile()
        host = self._host()
        if not self.borrower.selected(host):
            raise Rejected("no_monitors")
        key = secrets.token_hex(8)
        record = {"key": key, "host": host, "phase": "diagnosing", "error": None}
        self.store.save(connection.CONNECTION, {**record, "started": self._clock()})
        try:
            self._run(client.unit_argv(key, self._environ), timeout=10)
            self._await_supervisor(key)
        except desktop.Failed:
            client.record_end(self.store, key, "internal")
            raise

    def _await_supervisor(self, key):
        deadline = self._clock() + _STARTUP
        while not self.store.held(key):
            if self.store.load(connection.CONNECTION).get("phase") == "idle":
                return  # it has already finished, and said why
            if self._clock() >= deadline:
                raise desktop.Failed("the supervisor did not start")
            self._sleep(0.05)

    def _disconnect(self, *, wait=False):
        if not self._alive():
            self.screens.reconcile()
            return
        unit = client.unit_name(self.store.load(connection.CONNECTION)["key"])
        flags = [] if wait else ["--no-block"]
        self._run(["systemctl", "--user", "stop", *flags, unit], timeout=30)

    def _unpair(self, instance, env):
        instance.prepare()
        quiet = subprocess.DEVNULL
        process = self._popen(
            instance.argv(), env=env, stdin=quiet, stdout=quiet, stderr=quiet
        )
        try:
            api = self._api(instance)
            api.wait_ready()
            api.unpair()
        finally:
            sunshine.stop(process)

    def _borrowing(self, phase):
        host = self.borrower.host
        offer = self.borrower.offer(host)
        choices = self.borrower.choices(host)
        connected = phase != "idle"
        monitors = []
        for index, offered in enumerate(offer["monitors"]):
            chosen = choices.get(offered["monitor"], {})
            holder = offered.get("holder")
            if connected and holder == connection.local_name():
                holder = None
            monitors.append(
                {
                    "id": offered["monitor"],
                    "name": offered["name"],
                    "settings": effective(offered, chosen),
                    "allow_changes": offered["allow_changes"],
                    "modes": offered["modes"],
                    "fps_options": fps_options(offered),
                    "selected": chosen.get("selected", False),
                    "side": chosen.get("side", "right"),
                    "order": chosen.get("order", index),
                    "holder": holder,
                }
            )
        hosts = self._suggested_hosts()
        return {
            "server": host and {"host": host, "name": offer.get("name", host)},
            "slow_link": slow_link(self._card_speed(), offer.get("link_speed")),
            "hosts": hosts if host is None or host in hosts else [*hosts, host],
            "own": self._own(),
            "monitors": monitors,
        }

    def _suggested_hosts(self):
        try:
            return hosts_in(self._ssh_config.read_text(errors="replace"))
        except OSError:
            return []

    def _own(self):
        try:
            own = self.screens.own()
        except (Rejected, desktop.Failed):
            return []
        shown = []
        for number, monitor in enumerate(own, 1):
            rect = rect_of(monitor)
            shown.append(
                {
                    "id": f"own-{number}",
                    "name": terms.clean_text(monitor.description, monitor.name),
                    "x": rect.x,
                    "y": rect.y,
                    "width": rect.width,
                    "height": rect.height,
                }
            )
        return shown


@contextmanager
def _unwinding_on_sigterm():
    """Being told to stop runs the `finally` blocks, so no child is left behind."""

    def stop(number, _frame):
        signal.signal(number, signal.SIG_IGN)  # a second one must not cut that short
        raise SystemExit(128 + number)

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


# command -> number of arguments
_ARGUMENTS = {
    "status": 1,
    "server": 1,
    "refresh": 0,
    "use": 3,
    "input": 1,
    "connect": 0,
    "disconnect": 0,
    "toggle": 0,
    "lend": 3,
    "answer": 2,
    "reclaim": 1,
    "revoke": 1,
    "forget": 0,
    "serve": 0,
}


def main(argv, *, commands=Commands):
    store = None
    try:
        name, *arguments = argv or [""]
        if _ARGUMENTS.get(name) != len(arguments) or (name == "status" and arguments != ["--json"]):
            raise Rejected("invalid_value", field="command")
        if name == "serve":
            server.serve()
            return 0
        app = commands()
        store = app.store
        if name == "status":
            print(json.dumps(app.status()))
        else:
            getattr(app, name)(*arguments)
    except Rejected as error:
        print(error.code, file=sys.stderr)
        return 1
    except Exception:
        _log_failure(store)
        print("internal", file=sys.stderr)
        return 1
    return 0


def _log_failure(store):
    try:
        with os.fdopen((store or state.Store()).open_log("cli"), "a") as journal:
            handler = logging.StreamHandler(journal)
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            log = logging.getLogger(__name__)
            log.addHandler(handler)
            log.propagate = False
            log.exception("a command failed")
            log.removeHandler(handler)
    except OSError:
        pass
