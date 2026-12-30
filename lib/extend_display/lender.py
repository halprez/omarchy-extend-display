"""What this computer lends, and what its live sessions hold.

Commands and sessions are different processes. They share three files: `lend.json`
(decisions that last), `known.json` (computers a person accepted) and `sessions.json`
(one record per live session), which each session reads a few times a second.

A computer is told apart by the address its SSH connection comes from: the borrower
chooses its name, which is only shown, but not that address. A new address is asked
about again, and whoever takes over an accepted one is not.
"""

import logging
import secrets
import time
from dataclasses import asdict

from . import Rejected, desktop, hypr, settings, state, terms

LENDING = "lend"
SESSIONS = "sessions"
KNOWN = "known"

log = logging.getLogger(__name__)


def _graphical_session():
    env = desktop.session_environment()
    return env, hypr.Hyprland(env)


class Lender:
    def __init__(self, store=None, *, connect=_graphical_session, clock=time.monotonic):
        self.store = store or state.Store()
        self.clock = clock
        self._connect = connect
        self._session = None

    @property
    def env(self):
        return self._graphical()[0]

    @property
    def hyprland(self):
        return self._graphical()[1]

    def monitors(self, *, undoing=()):
        """{id: (Hyprland monitor, Lending)} of every monitor that could be lent.

        `undoing` names sessions whose rotations are about to be undone.
        """
        stored = self.store.load(LENDING)
        records = self.store.load(SESSIONS) if undoing else {}
        found = {}
        for key, monitor in terms.lendable(self.hyprland.monitors()).items():
            for session in undoing:
                monitor = terms.unturned(monitor, records.get(session, {}).get("rotations", {}))
            lending = terms.lending_of(monitor, stored.get(monitor.description))
            if terms.can_lend(lending):
                found[key] = (monitor, lending)
        return found

    def live_sessions(self):
        return {k: v for k, v in self.store.load(SESSIONS).items() if self.store.held(k)}

    def holders(self, *, but=()):
        now = self.clock()
        return {
            r.monitor: r.owner
            for r in terms.reservations(self.live_sessions())
            if r.expires > now and r.session not in but
        }

    def status(self):
        """The `lend` section of `status --json`."""
        try:
            monitors = self.monitors()
            if self._owes_one_of({m.description for m, _ in monitors.values()}):
                self.reconcile()
                monitors = self.monitors()
        except (Rejected, desktop.Failed):
            monitors = {}
        holders = self.holders()
        shown = []
        for key, (monitor, lending) in monitors.items():
            shown.append(
                {
                    "id": key,
                    "name": terms.clean_text(monitor.description),
                    "lent": lending.lent,
                    **terms.view(lending),
                    "fps_options": list(settings.allowed_fps(lending.monitor)),
                    "used_by": holders.get(key),
                }
            )
        pending = terms.pending_request(self.live_sessions(), self.clock())
        request = pending and {"id": pending[1]["id"], "name": self._name_of(pending[0])}
        known = [{"id": a["id"], "name": a["name"]} for a in self._acceptances().values()]
        return {"monitors": shown, "request": request, "known": known}

    def accepts(self, address):
        return address in self._acceptances()

    def accept(self, address, name):
        with self.store.update(KNOWN) as known:
            known[address] = {"id": secrets.token_hex(8), "name": name}

    def forget(self, address):
        """Drop the acceptance of a computer that says it forgot us."""
        with self.store.update(KNOWN) as known:
            known.pop(address, None)

    def revoke(self, computer_id):
        """Forget an accepted computer and take back the monitors it uses."""
        # Under the sessions lock, so that it cannot reserve between the two steps.
        with self.store.update(SESSIONS) as sessions:
            with self.store.update(KNOWN) as known:
                entries = terms.acceptances(known).items()
                address = next((a for a, e in entries if e["id"] == computer_id), None)
                if address is None:
                    raise Rejected("invalid_value", field="id")
                del known[address]
            for record in sessions.values():
                if record.get("address") == address:
                    _ask_back(record, [monitor for monitor, _ in record.get("reservations", ())])

    def lend(self, monitor_id, key, text):
        value = terms.parse_value(key, text)
        found = self.monitors().get(monitor_id)
        if found is None:
            raise Rejected("invalid_value", field="monitor")
        monitor, lending = found
        with self.store.update(LENDING) as stored:
            entry = stored.get(monitor.description)
            entry = entry if isinstance(entry, dict) else {}
            if key in ("lent", "allow_changes"):
                entry[key] = value
            else:
                defaults = asdict(lending.defaults) | {key: value}
                defaults = {k: v for k, v in defaults.items() if v is not None}
                settings.resolve(
                    lending.monitor,
                    settings.Overrides(),
                    settings.Overrides(**defaults),
                    allow_changes=True,
                )
                entry["defaults"] = defaults
            stored[monitor.description] = entry

    def answer(self, request_id, accepted):
        with self.store.update(SESSIONS) as sessions:
            pending = terms.pending_request(sessions, self.clock())
            if pending is None or pending[1]["id"] != request_id:
                raise Rejected("request_expired")
            pending[1]["answer"] = bool(accepted)

    def reclaim(self, monitor_id):
        """Ask whoever uses this monitor to give it back; nothing to do if nobody does."""
        with self.store.update(SESSIONS) as sessions:
            for record in sessions.values():
                if any(monitor == monitor_id for monitor, _ in record.get("reservations", ())):
                    _ask_back(record, [monitor_id])

    def restore(self, key, description):
        """Undo our rotation of a monitor, unless somebody changed it since."""
        saved = self.store.load(SESSIONS).get(key, {}).get("rotations", {}).get(description)
        if saved is None:
            return
        original, ours = saved
        monitor = self.hyprland.monitor_described(description)
        if monitor is None and original != ours:
            return  # unplugged or asleep: still owed when it comes back
        if monitor is not None and monitor.transform == ours:
            self._transform(monitor, original)
        with self.store.update(SESSIONS) as sessions:
            sessions.get(key, {}).get("rotations", {}).pop(description, None)

    def rotate(self, key, monitor, rotation):
        transform = terms.transform_for(monitor.transform, rotation)
        description = monitor.description
        with self.store.update(SESSIONS) as sessions:
            owed = None
            # What an earlier session could not undo is ours to undo from here on.
            for other, record in sessions.items():
                if other != key:
                    owed = record.get("rotations", {}).pop(description, None) or owed
            rotations = sessions[key].setdefault("rotations", {})
            mine = rotations.get(description)
            original = mine[0] if mine else terms.original_transform(monitor.transform, owed)
            if mine or original != transform:
                rotations[description] = [original, transform]
        if transform != monitor.transform:
            self._transform(monitor, transform)

    def reapply_rotations(self, key):
        """Turn again what a Hyprland reload turned back; the saved originals stay."""
        rotations = self.store.load(SESSIONS).get(key, {}).get("rotations", {})
        for description, (original, ours) in rotations.items():
            monitor = self.hyprland.monitor_described(description)
            if monitor is not None and terms.can_reapply(monitor.transform, original, ours):
                self._transform(monitor, ours)

    def cleanup(self, key):
        """Give back everything a session took. Safe to repeat and to interrupt."""
        with self.store.update(SESSIONS) as sessions:
            record = sessions.get(key, {})
            descriptions = list(record.get("rotations", {}))
        for description in descriptions:
            try:
                self.restore(key, description)
            except Exception:
                log.exception("a rotation could not be restored; it is retried later")
        with self.store.update(SESSIONS) as sessions:
            record = sessions.get(key, {})
            for field in ("reservations", "request", "reclaim"):
                record.pop(field, None)
            if not record.get("rotations"):
                sessions.pop(key, None)
                self.store.forget(key)

    def reconcile(self):
        """Clean up after sessions that died without doing it."""
        for key in self.store.load(SESSIONS):
            if not self.store.held(key):
                self.cleanup(key)

    def _owes_one_of(self, descriptions):
        """Whether a dead session left one of these monitors rotated."""
        return any(
            not self.store.held(key) and descriptions & set(record.get("rotations", {}))
            for key, record in self.store.load(SESSIONS).items()
        )

    def _acceptances(self):
        return terms.acceptances(self.store.load(KNOWN))

    def _name_of(self, key):
        return self.store.load(SESSIONS).get(key, {}).get("name", "?")

    def _transform(self, monitor, transform):
        try:
            self.hyprland.place(
                monitor.name,
                resolution=monitor.resolution,
                refresh=monitor.refresh,
                position=monitor.position,
                scale=monitor.scale,
                transform=transform,
            )
        except hypr.Mismatch as error:
            # With the screen off Hyprland reports the old position until it wakes.
            if "transform" in error.fields:
                raise

    def _graphical(self):
        if self._session is None:
            self._session = self._connect()
        return self._session


def _ask_back(record, monitor_ids):
    """The session that owns `record` gives these monitors back on its next tick."""
    if monitor_ids:
        record["reclaim"] = [*record.get("reclaim", ()), *monitor_ids]
