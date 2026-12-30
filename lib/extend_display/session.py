"""Phases of one connection on the computer that borrows the monitors.

`transition` takes the current state, an event and a monotonic time, and
returns the next state with the actions the caller has to carry out.
"""

from dataclasses import dataclass, field, replace

PAIR_TIMEOUT = 60
SHOW_TIMEOUT = 15
REPLY_TIMEOUT = 10
SILENCE_TIMEOUT = 10
VIDEO_TIMEOUT = 10

BAR_STATE = {
    "idle": "idle",
    "diagnosing": "connecting",
    "pairing": "connecting",
    "reserving": "connecting",
    "showing": "connecting",
    "active": "active",
    "cleaning": "connecting",
}

_LOCAL_EVENTS = {"tick", "disconnect", "config_reloaded"}
# phase -> (event that advances it, next phase, its deadline, action)
_STEPS = {
    "diagnosing": ("diagnosed", "pairing", PAIR_TIMEOUT, "pair"),
    "pairing": ("paired", "reserving", REPLY_TIMEOUT, "reserve"),
    "reserving": ("reserved", "showing", SHOW_TIMEOUT, "show"),
    "showing": ("shown", "active", None, None),
}
_PER_MONITOR = {"paired", "shown"}
_TIMEOUT_CODES = {
    "diagnosing": "reply_timeout",
    "pairing": "pair_timeout",
    "reserving": "reply_timeout",
    "showing": "show_timeout",
}


@dataclass(frozen=True)
class Event:
    kind: str
    session: str | None = None
    monitors: tuple = ()
    code: str | None = None  # why it failed


@dataclass(frozen=True)
class State:
    phase: str = "idle"
    session: str | None = None
    monitors: tuple = ()
    deadline: float | None = None
    last_heard: float = 0
    pending: frozenset = frozenset()  # monitors the current phase still waits for
    video: dict = field(default_factory=dict)  # monitor -> last time it had video
    error: str | None = None


def link_lost(last_heard, now):
    return now - last_heard > SILENCE_TIMEOUT


def pairing_step(confirmed, running, outcome):
    """What to do about a screen that is not paired yet: wait, reject, paired or submit.

    `confirmed`: the lender says it is paired. `running`: an attempt to deliver
    the PIN has not finished. `outcome`: None while no PIN has been delivered,
    True if it paired exactly the one computer, False otherwise.
    """
    if running:
        return "wait"
    if outcome is False:
        return "reject"
    if confirmed:
        return "paired"
    return "submit" if outcome is None else "wait"


def transition(state, event, now):
    if state.phase == "idle":
        return _start(state, event, now)
    if event.kind not in _LOCAL_EVENTS and event.session != state.session:
        return state, ()
    if state.phase == "cleaning":
        return (State(error=state.error), ()) if event.kind == "cleaned" else (state, ())

    # Silence is judged on ticks only: what was queued behind a stall is heard first.
    failure = _expired(state, now, silence=event.kind == "tick")
    if failure:
        return _clean(state, failure)
    if event.kind == "disconnect":
        return _clean(state, None)
    if event.kind in ("failed", "closed", "reclaimed"):
        return _clean(state, event.code)
    if event.kind == "heartbeat":
        seen = {monitor: now for monitor in event.monitors if monitor in state.monitors}
        return replace(state, last_heard=now, video={**state.video, **seen}), ()
    if event.kind == "config_reloaded":
        displays_exist = state.phase in ("showing", "active")
        return state, ("reapply_layout",) if displays_exist else ()
    return _advance(state, event, now)


def _start(state, event, now):
    if event.kind != "start":
        return state, ()
    started = State(
        phase="diagnosing",
        session=event.session,
        monitors=event.monitors,
        deadline=now + REPLY_TIMEOUT,
        last_heard=now,
    )
    return started, ("diagnose",)


def _expired(state, now, *, silence):
    if silence and link_lost(state.last_heard, now):
        return "link_lost"
    if state.deadline is not None and now >= state.deadline:
        return _TIMEOUT_CODES[state.phase]
    if silence and state.phase == "active":
        if any(now - seen > VIDEO_TIMEOUT for seen in state.video.values()):
            return "video_lost"
    return None


def _advance(state, event, now):
    if state.phase not in _STEPS:
        return state, ()
    awaited, phase, timeout, action = _STEPS[state.phase]
    if event.kind != awaited:
        return state, ()
    if awaited in _PER_MONITOR:
        pending = state.pending - set(event.monitors)
        if pending:
            return replace(state, pending=pending), ()
    return (
        replace(
            state,
            phase=phase,
            deadline=None if timeout is None else now + timeout,
            pending=frozenset(state.monitors) if phase in ("pairing", "showing") else frozenset(),
            video={m: now for m in state.monitors} if phase == "active" else {},
        ),
        (action,) if action else (),
    )


def _clean(state, error):
    cleaning = replace(
        state, phase="cleaning", deadline=None, pending=frozenset(), video={}, error=error
    )
    return cleaning, ("cleanup",)
