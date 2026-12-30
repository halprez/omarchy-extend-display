"""Who may use which monitors of the lending computer."""

from dataclasses import dataclass, replace

from . import Rejected
from .settings import Monitor, Overrides, resolve

TTL = 10  # seconds without renewal


@dataclass(frozen=True)
class Lending:
    """What the lending computer decided about one of its monitors."""

    monitor: Monitor
    lent: bool = False
    allow_changes: bool = True
    defaults: Overrides = Overrides()


@dataclass(frozen=True)
class Reservation:
    monitor: str
    owner: str
    session: str
    expires: float


def decide(current, lendings, requested, *, owner, session, now):
    """Grant every monitor in `requested` or none.

    `lendings` is {monitor id: Lending} and `requested` a sequence of
    (monitor id, Overrides). Returns the new reservation table and the settings
    of each requested monitor. A session's new request replaces its previous one.
    """
    ids = [monitor for monitor, _ in requested]
    if not ids or len(set(ids)) != len(ids):
        raise Rejected("invalid_value", field="monitors")
    others = tuple(r for r in current if r.session != session and r.expires > now)
    holders = {r.monitor: r.owner for r in others}

    granted = {}
    for monitor, choices in requested:
        lending = lendings.get(monitor)
        if lending is None or not lending.lent:
            raise Rejected("not_lent", monitor=monitor)
        if monitor in holders:
            raise Rejected("in_use", monitor=monitor, holder=holders[monitor])
        granted[monitor] = _settings(monitor, lending, choices)

    mine = tuple(Reservation(monitor, owner, session, now + TTL) for monitor in ids)
    return others + mine, granted


def renew(current, session, now):
    """Extend a session's live reservations; expired ones are gone for good."""
    return tuple(
        replace(r, expires=now + TTL) if r.session == session else r
        for r in current
        if r.expires > now
    )


def release(current, session):
    return tuple(r for r in current if r.session != session)


def _settings(monitor, lending, choices):
    try:
        return resolve(
            lending.monitor, lending.defaults, choices, allow_changes=lending.allow_changes
        )
    except Rejected as error:
        raise Rejected(error.code, field=error.field, monitor=monitor) from None
