"""Network ports of each Sunshine instance; the only source of the port list.

Offsets from the base port, as in Sunshine v2026.914.233613.
"""

from dataclasses import dataclass

from . import Rejected

FIRST_BASE = 48089
STEP = 100

_HTTPS = -5
_HTTP = 0
_WEB_UI = 1
_RTSP = 21
_VIDEO, _CONTROL, _AUDIO = 9, 10, 11


@dataclass(frozen=True)
class Ports:
    base: int

    @property
    def tcp_open(self):
        return tuple(self.base + offset for offset in (_HTTPS, _HTTP, _RTSP))

    @property
    def udp_open(self):
        return tuple(self.base + offset for offset in (_VIDEO, _CONTROL, _AUDIO))

    @property
    def web_ui(self):
        """TCP, local only: never opened in the firewall."""
        return self.base + _WEB_UI

    @property
    def all(self):
        return (*self.tcp_open, self.web_ui, *self.udp_open)


def allocate(count, busy):
    """Ports for `count` displays, skipping every base with any port in `busy`."""
    allocated = []
    base = FIRST_BASE
    while len(allocated) < count:
        if base + _RTSP > 65535:
            raise Rejected("no_free_ports")
        ports = Ports(base)
        if busy.isdisjoint(ports.all):
            allocated.append(ports)
        base += STEP
    return tuple(allocated)
