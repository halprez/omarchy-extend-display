"""What this computer borrows: the chosen lender, its offer and the choices about it.

Also the identity of each private Sunshine instance: Moonlight on the lender
remembers which identity answers at each port, so the two are kept together.
"""

import logging
import re
from pathlib import Path

from . import Rejected, peer, ports, protocol, settings, state, sunshine, terms
from .geometry import SIDES

USE = "use"
INSTANCES = "instances"
SLOW_LINK = 100  # Mb/s
_SETTINGS = ("resolution", "rotation", "scale", "fps")
_LISTENING = "0A"

log = logging.getLogger(__name__)


def hosts_in(ssh_config):
    """Destinations named by the `Host` lines of an SSH config, patterns left out."""
    hosts = []
    for line in ssh_config.splitlines():
        found = re.match(r"\s*host(?:\s+|\s*=\s*)(.+)", line, re.IGNORECASE)
        for name in found[1].split("#")[0].split() if found else ():
            name = name.strip('"')
            if not any(c in name for c in "*?!") and _is_destination(name):
                hosts.append(name)
    return list(dict.fromkeys(hosts))


def allowed_choices(offered, choices):
    """The stored setting choices that can still be asked of this monitor."""
    if not offered["allow_changes"]:
        return {}
    kept = {}
    for key in _SETTINGS:
        if key in choices:
            try:
                _resolve(offered, {key: choices[key]})
            except (Rejected, TypeError, ValueError):
                continue
            kept[key] = choices[key]
    return kept


def effective(offered, choices):
    try:
        return terms.wire(_resolve(offered, allowed_choices(offered, choices)))
    except Rejected:  # the lender offers values outside our ranges: show them as they are
        return dict(offered["settings"])


def fps_options(offered):
    return list(settings.allowed_fps(_monitor(offered)))


def changed(offered, choices, key, text):
    """`choices` after `use MONITOR KEY VALUE`; `default` drops the choice."""
    if key in _SETTINGS:
        value = terms.parse_value(key, text)
    elif text == "default" and key in ("selected", "side", "order"):
        value = None
    elif key == "selected" and text in ("yes", "no"):
        value = text == "yes"
    elif key == "side" and text in SIDES:
        value = text
    elif key == "order" and text.isdecimal() and int(text) < protocol.MAX_MONITORS:
        value = int(text)
    else:
        raise Rejected("invalid_value", field=key)
    if value is None:
        return {k: v for k, v in choices.items() if k != key}
    if key in _SETTINGS:
        _resolve(offered, {key: value})
    return {**choices, key: value}


def reordered(offered, choices, monitor, position):
    """`choices` of a lender once `monitor` is put at `position` among its screens.

    Chosen screens go first, as they are drawn. Without a position, every screen
    goes back to the order of the offer.
    """
    ids = [entry["monitor"] for entry in offered]
    mine = {key: dict(choices.get(key, {})) for key in ids}
    if position is None:
        for chosen in mine.values():
            chosen.pop("order", None)
    else:
        ranked = sorted(
            ids,
            key=lambda key: (
                mine[key].get("selected") is not True,
                mine[key].get("order", ids.index(key)),
                ids.index(key),
            ),
        )
        ranked.remove(monitor)
        ranked.insert(position, monitor)
        for order, key in enumerate(ranked):
            mine[key]["order"] = order
    return {**choices, **mine}


def within_limits(offered):
    """The offered monitors without what is too big or too fast to be created here."""
    return [
        {**entry, "modes": [mode for mode in entry["modes"] if settings.is_lendable(*mode)]}
        for entry in offered
        if settings.is_lendable(*entry["settings"]["resolution"], entry["settings"]["fps"])
    ]


def selected(offered, choices):
    """Ids of the chosen monitors, nearest to the own screen first."""
    chosen = [
        (choices.get(monitor["monitor"], {}).get("order", index), index, monitor["monitor"])
        for index, monitor in enumerate(offered)
        if choices.get(monitor["monitor"], {}).get("selected") is True
    ]
    return [monitor for _, _, monitor in sorted(chosen)]


def slow_link(*speeds):
    """Whether the slowest known wired card runs at 100 Mb/s or less."""
    known = [speed for speed in speeds if speed is not None]
    return bool(known) and min(known) <= SLOW_LINK


def assign_port(entry, others, busy):
    """The instance entry with a usable port, its old one kept unless it is busy.

    Ports that any identity has ever had are never given to another one.
    """
    if entry.get("port") and busy.isdisjoint(ports.Ports(entry["port"]).used):
        return entry
    taken = set(busy)
    for other in (*others, entry):
        for base in (other.get("port"), *other.get("retired", ())):
            if base:
                taken.update(ports.Ports(base).used)
    retired = [*entry.get("retired", ()), *([entry["port"]] if entry.get("port") else ())]
    return {**entry, "port": ports.allocate(1, taken)[0].base, "retired": retired}


def passing_collision(entry, busy):
    """Whether only UDP sockets are on the instance's port: they tend to go soon."""
    if not entry.get("port"):
        return False
    taken = busy & ports.Ports(entry["port"]).used
    return bool(taken) and all(kind == "udp" for kind, _ in taken)


def busy_ports(proc=Path("/proc")):
    """(protocol, port) of every local TCP listener and UDP socket."""
    busy = set()
    for table in ("tcp", "tcp6", "udp", "udp6"):
        kind = table[:3]
        try:
            lines = (proc / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for fields in map(str.split, lines):
            if kind == "udp" or fields[3] == _LISTENING:
                busy.add((kind, int(fields[1].rsplit(":", 1)[1], 16)))
    return busy


class Borrower:
    def __init__(self, store=None):
        self.store = store or state.Store()

    @property
    def host(self):
        return self.store.load(USE).get("host")

    @property
    def input(self):
        """Whether the lender's keyboard and mouse may control this computer."""
        return self.store.load(USE).get("input", True)

    def set_input(self, allowed):
        with self.store.update(USE) as use:
            use["input"] = allowed

    def offer(self, host):
        """The last offer read from `host`: name, monitors and maybe link_speed."""
        return self.store.load(USE).get("offers", {}).get(host, {"monitors": []})

    def choices(self, host):
        """{monitor id: choices} made about the monitors of `host`."""
        return self.store.load(USE).get("choices", {}).get(host, {})

    def choose_host(self, host):
        with self.store.update(USE) as use:
            use["host"] = peer.valid_destination(host)

    def has_forgotten(self, host):
        """Whether `forget` was asked about `host` and no pairing has happened since."""
        return host in self.store.load(USE).get("forgotten", [])

    def remember_forgotten(self, host, forgotten=True):
        with self.store.update(USE) as use:
            others = [other for other in use.get("forgotten", []) if other != host]
            use["forgotten"] = [*others, host] if forgotten else others

    def save_offer(self, host, message):
        kept = {key: message[key] for key in ("name", "monitors", "link_speed") if key in message}
        kept["monitors"] = within_limits(kept["monitors"])
        with self.store.update(USE) as use:
            use.setdefault("offers", {})[host] = kept

    def choose(self, monitor, key, text):
        host = self.host
        offered = {m["monitor"]: m for m in self.offer(host)["monitors"]}
        if monitor not in offered:
            raise Rejected("invalid_value", field="monitor")
        with self.store.update(USE) as use:
            mine = use.setdefault("choices", {}).setdefault(host, {})
            mine[monitor] = changed(offered[monitor], mine.get(monitor, {}), key, text)
            if key == "order":
                position = mine[monitor].get("order")
                mine.update(reordered(list(offered.values()), mine, monitor, position))

    def selected(self, host):
        return selected(self.offer(host)["monitors"], self.choices(host))

    def requests(self, host, monitors):
        """The `monitors` field of `preferences` and `reserve`."""
        offered = {m["monitor"]: m for m in self.offer(host)["monitors"]}
        choices = self.choices(host)
        return [
            {
                "monitor": key,
                "choices": allowed_choices(offered[key], choices.get(key, {}))
                if key in offered
                else {},
            }
            for key in monitors
        ]

    def passing_collision(self, host, monitors, busy):
        """Whether the port of one of these monitors is worth waiting for."""
        entries = self.store.load(INSTANCES)
        return any(
            passing_collision(entries.get(protocol.opaque_id(host, monitor), {}), busy)
            for monitor in monitors
        )

    def instances(self, host, monitors, busy, *, outputs):
        """The Sunshine instance of each monitor, with its stable identity and port."""
        keys = [protocol.opaque_id(host, monitor) for monitor in monitors]
        with self.store.update(INSTANCES) as entries:
            for key, monitor in zip(keys, monitors):
                entry = entries.get(key, {"host": host, "monitor": monitor})
                others = [value for other, value in entries.items() if other != key]
                entries[key] = assign_port(entry, others, busy)
                if entry.get("port") not in (None, entries[key]["port"]):
                    log.warning(
                        "port %s is busy; this screen now uses %s. The firewall rule has to "
                        "follow (run Prepare again)",
                        entry["port"],
                        entries[key]["port"],
                    )
            found = [entries[key]["port"] for key in keys]
        return [
            self.instance(key, port, output) for key, port, output in zip(keys, found, outputs)
        ]

    def instance(self, key, port, output):
        return sunshine.Instance(
            self.store.directory / "instances" / key,
            name=f"extend-display-{key[:8]}",
            output=output,
            port=port,
            control=self.input,
        )

    def known(self, host):
        """{instance key: port} of every identity made for `host`."""
        return {
            key: entry["port"]
            for key, entry in self.store.load(INSTANCES).items()
            if entry["host"] == host
        }

    def firewall_ports(self, host):
        """{"tcp": [...], "udp": [...]} that `host` must be able to reach on this computer.

        Gives every offered monitor its port now, so the first connection uses
        the ports that were opened.
        """
        offered = [m["monitor"] for m in self.offer(host)["monitors"]]
        self.instances(host, offered, set(), outputs=[state.OUTPUT_PREFIX + "1"] * len(offered))
        found = [ports.Ports(base) for base in self.known(host).values()]
        return {
            "tcp": sorted(port for one in found for port in one.tcp_open),
            "udp": sorted(port for one in found for port in one.udp_open),
        }


def _monitor(offered):
    """The lender's monitor, as far as its offer describes it."""
    shared = settings.Overrides(**offered["settings"])
    return settings.Monitor(
        shared.resolution,
        shared.rotation,
        shared.scale,
        shared.fps,
        tuple(map(tuple, offered["modes"])),
    )


def _resolve(offered, choices):
    """The lender's own rule, applied to what it offered."""
    return settings.resolve(
        _monitor(offered),
        settings.Overrides(**offered["settings"]),
        settings.Overrides(**choices),
        allow_changes=offered["allow_changes"],
    )


def _is_destination(name):
    try:
        peer.valid_destination(name)
    except Rejected:
        return False
    return True
