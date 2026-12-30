"""Moonlight 6.2.0: its command lines, its stream window and whether video is arriving."""

import re
from pathlib import Path

from .desktop import Failed, run
from .sunshine import APP

_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}|[0-9A-Fa-f]*:[0-9A-Fa-f:.]+")
_PIN = re.compile(r"[0-9]{4}")
_WINDOW_SUFFIX = " - Moonlight"
_DECODER_THREAD = "FFDecoder"
_LIST_TIMEOUT = 20  # Moonlight itself gives up on a host after 10 s


def pair_argv(host, port, pin):
    """The process stays open after pairing: ask `is_paired`, then stop it.

    Moonlight only takes the PIN as an argument. It is single-use.
    """
    if not _PIN.fullmatch(pin):
        raise ValueError("not a PIN")
    return ["moonlight", "pair", _address(host, port), "--pin", pin]


def is_paired(host, port, *, env=None, run=run):
    """`moonlight list` exits by itself and succeeds only on a paired host."""
    try:
        run(["moonlight", "list", _address(host, port)], env=env, timeout=_LIST_TIMEOUT)
    except Failed:
        return False
    return True


def stream_argv(host, port, *, resolution, fps, bitrate_kbps=None):
    """`resolution` is what the virtual display measures, already rotated."""
    width, height = resolution
    argv = [
        "moonlight", "stream", _address(host, port), APP,
        "--resolution", f"{width:d}x{height:d}",
        "--fps", f"{fps:d}",
        "--absolute-mouse",
        "--display-mode", "windowed",
        "--no-quit-after",
    ]  # fmt: skip
    if bitrate_kbps is not None:
        argv += ["--bitrate", f"{bitrate_kbps:d}"]
    return argv


def is_stream_window(window, pid):
    """Moonlight also opens windows that are not the stream; only its title tells."""
    return window.pid == pid and window.title.endswith(_WINDOW_SUFFIX)


class Video:
    """Whether a Moonlight process keeps receiving frames.

    Its decoder thread sleeps until a whole frame has arrived from the network,
    so its context switches advance with the video and freeze without it.
    Sunshine resends still pictures, so a healthy stream never goes quiet.
    """

    def __init__(self, pid, *, proc=Path("/proc")):
        self._tasks = proc / str(pid) / "task"
        self._seen = None

    def arriving(self):
        """Whether frames arrived since the previous call; False on the first one."""
        count = self._switches()
        arriving = None not in (count, self._seen) and count > self._seen
        self._seen = count
        return arriving

    def _switches(self):
        total = None
        for task in self._tasks.glob("*"):
            try:
                if (task / "comm").read_text().strip() != _DECODER_THREAD:
                    continue
                status = (task / "status").read_text()
            except OSError:  # the thread ended meanwhile
                continue
            found = re.search(r"^voluntary_ctxt_switches:\s+(\d+)", status, re.MULTILINE)
            if found:
                total = (total or 0) + int(found[1])
        return total


def _address(host, port):
    if not _HOST.fullmatch(host) or type(port) is not int or not 0 < port < 65536:
        raise ValueError("not a host and port")
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
