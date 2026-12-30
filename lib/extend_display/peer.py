"""The other computer: the SSH control channel and the link that leads to it."""

import ipaddress
import json
import re
from pathlib import Path

from . import Rejected
from .desktop import Failed, run
from .protocol import MAX_LINE, encode, parse

# Relative to the home SSH starts in, so it reads the same in any login shell.
REMOTE_COMMAND = ".config/omarchy/plugins/halprez.extend-display/bin/extend-display serve"

_DESTINATION = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9_:][A-Za-z0-9_.:-]*")
_MAX_DESTINATION = 255
_OPTIONS = (
    "BatchMode=yes",
    "StrictHostKeyChecking=yes",
    "ConnectTimeout=5",
    "ServerAliveInterval=2",
    "ServerAliveCountMax=5",
    "ClearAllForwardings=yes",
    "ForwardAgent=no",
    "ForwardX11=no",
    "PermitLocalCommand=no",
    "ControlMaster=no",
    "ControlPath=none",
)


def valid_destination(destination):
    """A `host` or `user@host` that SSH cannot mistake for an option."""
    if len(destination) > _MAX_DESTINATION or not _DESTINATION.fullmatch(destination):
        raise Rejected("invalid_value", field="destination")
    return destination


def ssh_argv(destination):
    options = [word for option in _OPTIONS for word in ("-o", option)]
    return ["ssh", "-T", *options, "--", valid_destination(destination), REMOTE_COMMAND]


class Channel:
    """Protocol messages over a pair of binary streams, one per line.

    Reading blocks: whoever reads enforces the deadlines.
    """

    def __init__(self, reader, writer):
        self._reader = reader
        self._writer = writer

    def send(self, message):
        line = encode(message)
        try:
            self._writer.write(line)
            self._writer.flush()
        except (OSError, ValueError):
            raise Failed("the control channel is closed") from None

    def receive(self):
        """The next message, or None once the other side has closed."""
        try:
            line = self._reader.readline(MAX_LINE + 1)
        except (OSError, ValueError):
            raise Failed("the control channel is closed") from None
        if not line:
            return None
        if not line.endswith(b"\n"):  # cut short, or longer than allowed
            raise Rejected("bad_message")
        return parse(line)


def client_address(environ):
    """On the remote side, the address the SSH connection came from."""
    try:
        address = ipaddress.ip_address(environ["SSH_CONNECTION"].split()[0])
    except (KeyError, IndexError, ValueError):
        raise Failed("not running under SSH") from None
    return str(getattr(address, "ipv4_mapped", None) or address)


def address_of(destination, *, run=run):
    """The IP address SSH would connect to for `destination`."""
    config = run(["ssh", "-G", "--", valid_destination(destination)])
    host = re.search(r"^hostname (\S+)$", config, re.MULTILINE)
    if host is None or host[1].startswith("-"):
        raise Failed("ssh did not say which host it would use")
    answers = run(["getent", "ahosts", host[1]]).split()
    if not answers:
        raise Failed("the host has no address")
    return answers[0]


def link_speed(address, *, run=run, sys=Path("/sys/class/net")):
    """Mb/s of the local network card that routes to `address`, or None if unknown.

    Virtual interfaces (VPN, bridge) report made-up speeds, and Wi-Fi none.
    """
    address = str(ipaddress.ip_address(address))
    try:
        (route,) = json.loads(run(["ip", "-j", "route", "get", address]))
        device = sys / Path(route["dev"]).name
        if not (device / "device").exists():
            return None
        speed = int((device / "speed").read_text())
    except (Failed, OSError, ValueError, KeyError, TypeError):
        return None
    return speed if speed > 0 else None
