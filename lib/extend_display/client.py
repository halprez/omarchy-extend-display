"""The borrowing side's processes: the SSH channel and the supervised unit.

A connection is one user unit running `run`; its ExecStopPost runs `cleanup`,
so the desktop is given back however the supervisor ends.
"""

import logging
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
from pathlib import Path

from . import Rejected, desktop, peer, protocol, state
from .borrower import Borrower
from .connection import CONNECTION, Connection, error_of, local_name
from .screens import Screens

OFFER_TIMEOUT = 12
_TICK = 0.2
_UNIT = "extend-display-use-{}.service"
_KEY = re.compile(r"[0-9a-f]{16}")

log = logging.getLogger(__name__)


def unit_name(key):
    if not _KEY.fullmatch(key):
        raise ValueError("not a connection key")
    return _UNIT.format(key)


def unit_argv(key, environ, *, python=sys.executable):
    """The supervisor as a user unit that is always cleaned up after."""
    unit = unit_name(key)
    module = f"{python} -P -m extend_display.client"
    passed = {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    passed |= {name: environ[name] for name in ("PATH", "SSH_AUTH_SOCK") if name in environ}
    return [
        "systemd-run",
        "--user",
        "--collect",
        "--quiet",
        "--service-type=exec",
        f"--unit={unit}",
        "--property=UMask=0077",
        # SIGTERM reaches the supervisor only: it moves windows before stopping Sunshine.
        "--property=KillMode=mixed",
        "--property=TimeoutStopSec=20",
        f"--property=ExecStopPost={module} cleanup {key}",
        *(f"--setenv={name}={value}" for name, value in passed.items()),
        "--",
        *module.split(),
        "run",
        key,
    ]


def record_end(store, key, code=None):
    """Mark a connection as over, keeping the error it already recorded."""
    with store.update(CONNECTION) as record:
        if record.get("key") == key and record.get("phase") != "idle":
            record["phase"] = "idle"
            record["error"] = record.get("error") or (code and error_of(code))


def _try_record_end(store, key, code):
    """A record that cannot be written never stops what comes after."""
    try:
        record_end(store, key, code)
    except OSError:
        log.exception("the end of the connection could not be written down")


def read_offer(host, *, popen=subprocess.Popen, timeout=OFFER_TIMEOUT):
    """The lender's `offer`, over a session that only says hello and closes."""
    session = secrets.token_hex(16)
    process = popen(
        peer.ssh_argv(host),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    expired = threading.Event()

    def give_up():
        expired.set()
        process.kill()

    timer = threading.Timer(timeout, give_up)
    timer.start()
    try:
        channel = peer.Channel(process.stdout, process.stdin)
        head = {"v": protocol.VERSION, "session": session}
        channel.send({**head, "type": "hello", "name": local_name()})
        while message := channel.receive():
            if message["session"] != session:
                raise Rejected("bad_message")
            if message["type"] == "offer":
                channel.send({**head, "type": "close"})
                return message
            if message["type"] in ("error", "close"):
                raise Rejected(message.get("code", "link_lost"))
    except desktop.Failed:
        pass
    except Rejected as error:
        if not expired.is_set():  # a line cut short by our own kill
            raise error
    finally:
        timer.cancel()
        _end(process)
    raise Rejected("reply_timeout" if expired.is_set() else "unreachable")


def _end(process):
    try:
        process.stdin.close()
        process.wait(3)
    except (OSError, subprocess.TimeoutExpired):
        process.kill()
        process.wait()


def _read(channel, inbox):
    while True:
        try:
            message = channel.receive()
        except Rejected as error:
            inbox.put(("rejected", error))
            return
        except desktop.Failed:
            message = None
        inbox.put(("eof", None) if message is None else ("message", message))
        if message is None:
            return


def _watch_reloads(hyprland, inbox):
    try:
        for name, _ in hyprland.events():
            if name == "configreloaded":
                inbox.put(("reload", None))
    except desktop.Failed:
        log.warning("Hyprland events are not available")


def run(key, store, inbox):
    """The supervisor's loop, until the connection has been cleaned up."""
    borrower = Borrower(store)
    record = store.load(CONNECTION)
    if record.get("key") != key:
        return
    host = record["host"]
    env = desktop.session_environment()
    screens = Screens(store)
    screens.reconcile()
    journal = store.open_log(CONNECTION)
    ssh = subprocess.Popen(
        peer.ssh_argv(host), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=journal
    )
    try:
        channel = peer.Channel(ssh.stdout, ssh.stdin)
        connection = Connection(
            key, host, borrower=borrower, screens=screens, send=channel.send, env=env
        )
        for target, source in ((_read, channel), (_watch_reloads, screens.hyprland)):
            threading.Thread(target=target, args=(source, inbox), daemon=True).start()
        connection.start()
        while not connection.done:
            try:
                connection.receive(*inbox.get(timeout=_TICK))
                if not inbox.empty():
                    continue  # silence is only judged once everything read is handled
            except queue.Empty:
                pass
            connection.tick()
    finally:
        _end(ssh)


def main(argv):
    role, key = argv
    unit_name(key)
    store = state.Store()
    logging.basicConfig(
        stream=os.fdopen(store.open_log(CONNECTION), "a"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if role == "cleanup":
        # First the record: whatever happens next, the connection is over.
        _try_record_end(store, key, "internal")
        try:
            Screens(store).cleanup(key)
        except OSError:  # every step has run; only the record of it could not be saved
            log.exception("the cleanup could not be written down")
        store.forget(key)
        return
    inbox = queue.SimpleQueue()  # safe to feed from a signal handler
    signal.signal(signal.SIGTERM, lambda *_: inbox.put(("stop", None)))
    store.hold(key)
    try:
        run(key, store, inbox)
    except Exception as error:
        log.exception("the supervisor failed")
        _try_record_end(store, key, error.code if isinstance(error, Rejected) else "internal")


if __name__ == "__main__":
    main(sys.argv[1:])
