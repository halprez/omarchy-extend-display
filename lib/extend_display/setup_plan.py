"""What preparing a computer takes: facts in, changes out.

Reads local files only, so `status` can ask it what is missing every few seconds.
"""

import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import ports, protocol
from .borrower import INSTANCES, Borrower
from .state import Store

SETUP = "setup"
COMMENT = "extend-display"
UFW_CONF = Path("/etc/ufw/ufw.conf")


@dataclass(frozen=True)
class Facts:
    """What the diagnosis found. `None` means the question does not arise."""

    borrows: bool
    lends: bool
    sunshine: bool
    moonlight: bool
    peer_moonlight: bool | None = None
    peer_plugin: str | None = None  # "ok", "absent" or "outdated"
    firewall: str | None = None  # "open" or "close"


def plan_changes(facts):
    """The changes to make, in the order they have to be made."""
    wanted = {
        "sunshine": facts.borrows and not facts.sunshine,
        "moonlight": facts.lends and not facts.moonlight,
        "peer_moonlight": facts.peer_moonlight is False,
        "peer_plugin": facts.peer_plugin == "absent",
        "peer_update": facts.peer_plugin == "outdated",
        # Last: the ports depend on what the other computer lends.
        "firewall_open": facts.firewall == "open",
        "firewall_close": facts.firewall == "close",
    }
    return [step for step, needed in wanted.items() if needed]


def rules_for(address, bases):
    """{(address, protocol, port)} that lets `address` reach these Sunshine instances."""
    return {
        (address, proto, port)
        for found in map(ports.Ports, bases)
        for proto, numbers in (("tcp", found.tcp_open), ("udp", found.udp_open))
        for port in numbers
    }


def firewall_change(host, offered, instances, address, recorded, existing):
    """"open", "close" or None, comparing the recorded rules with what is needed now.

    `address` is None when no rule is needed.
    """
    bases, unassigned = [], False
    if address:
        for monitor in offered:
            unassigned |= protocol.opaque_id(host, monitor) not in instances
        bases = [e["port"] for e in instances.values() if e["host"] == host]
    required = rules_for(address, bases)
    if unassigned or required - recorded - existing:
        return "open"
    return "close" if recorded - required else None


def missing(*, lending, store=None, which=shutil.which, ufw_conf=UFW_CONF):
    """What `status` reports as missing: local checks and what Prepare recorded.

    A computer borrows if it has chosen a server, or has chosen nothing yet.
    """
    store = store or Store()
    borrower = Borrower(store)
    host = borrower.host
    borrows = bool(host) or not lending
    found = []
    if borrows and not which("sunshine"):
        found.append("sunshine")
    record = store.load(SETUP)
    known = record.get("peers", {}).get(host, {}) if host else {}
    if (lending and not which("moonlight")) or known.get("no_moonlight"):
        found.append("moonlight")
    offer = borrower.offer(host) if host else {}
    if host and "name" not in offer and not known.get("ssh_failed"):
        found.append("plugin")
    if borrows and (not which("ssh") or ("name" not in offer and known.get("ssh_failed"))):
        found.append("ssh")
    if host and offer["monitors"] and ufw_enabled(ufw_conf):
        if _firewall_gap(store, record, host, offer):
            found.append("firewall")
    return found


def _firewall_gap(store, record, host, offer):
    route = record.get("routes", {}).get(host)
    if route is None:
        return True
    if route["bypass"]:
        return False
    offered = [m["monitor"] for m in offer["monitors"]]
    return "open" == firewall_change(
        host,
        offered,
        store.load(INSTANCES),
        route["address"],
        recorded_rules(record, "rules"),
        recorded_rules(record, "existing"),
    )


def recorded_rules(record, key):
    return {tuple(rule) for rule in record.get(key, ())}


def ufw_enabled(conf=UFW_CONF):
    try:
        lines = Path(conf).read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    return any(line.strip().lower() == "enabled=yes" for line in lines)


def ufw_argv(rule, *, delete=False):
    address, proto, port = rule
    head = ["sudo", "ufw", *(["delete"] if delete else [])]
    body = ["allow", "from", address, "to", "any", "port", str(port), "proto", proto]
    return [*head, *body, *([] if delete else ["comment", COMMENT])]


def added_rules(listing):
    """From `ufw show added`: (rules with our comment, the same kind without it)."""
    ours, others = set(), set()
    for line in listing.splitlines():
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        shape = words[:3] + words[4:7] + words[8:9]
        if shape != ["ufw", "allow", "from", "to", "any", "port", "proto"]:
            continue
        if not words[7].isdecimal():
            continue
        rule = (words[3], words[9], int(words[7]))
        (ours if words[10:] == ["comment", COMMENT] else others).add(rule)
    return ours, others


def ssh_problem(stderr):
    if "IDENTIFICATION HAS CHANGED" in stderr:
        return "ssh_changed"
    if "Host key verification failed" in stderr:
        return "ssh_trust"
    if "Permission denied" in stderr:
        return "ssh_denied"
    return "ssh_unreachable"
