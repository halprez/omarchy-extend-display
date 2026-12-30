"""Running system commands, and finding the user's graphical session from outside it."""

import json
import os
import subprocess

from . import Rejected


class Failed(Exception):
    """A system command, file or service did not do its job.

    Messages name the program only: arguments and output may carry secrets.
    """


def run(argv, *, env=None, timeout=5, runner=subprocess.run):
    """Standard output of `argv`, run without a shell."""
    try:
        done = runner(argv, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failed(f"{argv[0]} timed out") from None
    except OSError as error:
        raise Failed(f"{argv[0]}: {error.strerror}") from None
    if done.returncode != 0:
        raise Failed(f"{argv[0]} exited with {done.returncode}")
    return done.stdout


def session_environment(base=None, *, run=run):
    """`base` pointing at the user's only live Hyprland instance, also over SSH."""
    env = dict(os.environ if base is None else base)
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        (instance,) = json.loads(run(["hyprctl", "instances", "-j"], env=env))
        env["HYPRLAND_INSTANCE_SIGNATURE"] = instance["instance"]
        env["WAYLAND_DISPLAY"] = instance["wl_socket"]
    except (Failed, ValueError, TypeError, KeyError):
        raise Rejected("no_graphical_session") from None
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    return env
