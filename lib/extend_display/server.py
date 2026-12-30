"""Commands and processes of the lending side.

`serve` is what SSH runs. It becomes `systemd-run`, which hands the SSH streams to
a unit whose ExecStopPost cleans up however the session ends. Moonlight lives in
that unit's control group, so it cannot outlive it.
"""

import logging
import os
import queue
import re
import secrets
import sys
import threading
from pathlib import Path

from . import Rejected, desktop, peer
from .lender import LENDING, Lender
from .serving import Session

_TICK = 0.2
_RELOAD = object()  # in the inbox, among what the borrower sends
_UNIT = "extend-display-lend-{}.service"
_KEY = re.compile(r"[0-9a-f]{16}")

log = logging.getLogger(__name__)


def lend_status():
    return Lender().status()


def lend(monitor_id, key, value):
    Lender().lend(monitor_id, key, value)


def answer(request_id, accepted):
    Lender().answer(request_id, accepted)


def reclaim(monitor_id):
    Lender().reclaim(monitor_id)


def supervised_argv(key, environ, *, python=sys.executable):
    """The session as a unit that owns the SSH streams and always gets cleaned up."""
    if not _KEY.fullmatch(key):
        raise ValueError("not a session key")
    module = f"{python} -P -m extend_display.server"
    return [
        "systemd-run",
        "--user",
        "--pipe",
        "--wait",
        "--collect",
        "--quiet",
        "--service-type=exec",
        f"--unit={_UNIT.format(key)}",
        "--property=UMask=0077",
        "--property=KillMode=control-group",
        "--property=TimeoutStopSec=20",
        f"--property=ExecStopPost={module} cleanup {key}",
        f"--setenv=PYTHONPATH={Path(__file__).resolve().parents[1]}",
        f"--setenv=SSH_CONNECTION={environ['SSH_CONNECTION']}",
        "--",
        *module.split(),
        "session",
        key,
    ]


def serve(environ=os.environ, *, execute=os.execvpe):
    """What SSH runs: replace this process with the supervised session."""
    peer.client_address(environ)
    env = dict(environ)
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    argv = supervised_argv(secrets.token_hex(8), env)
    execute(argv[0], argv, env)


def _claim_streams(store):
    """Keep the SSH streams to ourselves: children and stray output get other ones."""
    reader = os.fdopen(os.dup(0), "rb")
    writer = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    journal = store.open_log(LENDING)
    os.dup2(null, 0)
    os.dup2(journal, 1)
    os.dup2(journal, 2)
    os.close(null)
    os.close(journal)
    return reader, writer


def _read(channel, inbox):
    while True:
        try:
            item = channel.receive()
        except (Rejected, desktop.Failed) as error:
            item = None if isinstance(error, desktop.Failed) else error
        inbox.put(item)
        if item is None or isinstance(item, Exception):
            return


def _watch_reloads(lender, inbox):
    try:
        for name, _ in lender.hyprland.events():
            if name == "configreloaded":
                inbox.put(_RELOAD)
    except (Rejected, desktop.Failed):
        log.warning("Hyprland events are not available")


def _deliver(session, item):
    if item is _RELOAD:
        session.reload()
    else:
        session.receive(item)


def _run_session(key):
    lender = Lender()
    channel = peer.Channel(*_claim_streams(lender.store))
    lender.store.hold(key)
    session = Session(key, peer.client_address(os.environ), lender, channel.send)
    inbox = queue.Queue()
    for target, source in ((_read, channel), (_watch_reloads, lender)):
        threading.Thread(target=target, args=(source, inbox), daemon=True).start()
    while not session.done:
        try:
            _deliver(session, inbox.get(timeout=_TICK))
        except queue.Empty:
            pass
        session.tick()


def main(argv):
    role, key = argv
    if not _KEY.fullmatch(key):
        raise ValueError("not a session key")
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")
    if role == "cleanup":
        lender = Lender()
        _claim_streams(lender.store)
        lender.cleanup(key)
    else:
        _run_session(key)


if __name__ == "__main__":
    main(sys.argv[1:])
