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

    def monitors(self):
        """{id: (Hyprland monitor, Lending)} of every monitor that could be lent."""
        stored = self.store.load(LENDING)
        return {
            key: (monitor, terms.lending_of(monitor, stored.get(monitor.description)))
            for key, monitor in terms.lendable(self.hyprland.monitors()).items()
        }

    def live_sessions(self):
        return {k: v for k, v in self.store.load(SESSIONS).items() if self.store.held(k)}

    def holders(self, *, but=None):
        now = self.clock()
        return {
            r.monitor: r.owner
            for r in terms.reservations(self.live_sessions())
            if r.expires > now and r.session != but
        }

    def status(self):
        """The `lend` section of `status --json`."""
        try:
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
            known[address] = {"id": secrets.token_hex(8), "name": name, "paired": []}

    def note_paired(self, address, monitor_id):
        """Remember the pairing of an accepted computer; nothing for any other."""
        with self.store.update(KNOWN) as known:
            entry = terms.acceptances(known).get(address)
            if entry is not None and monitor_id not in entry["paired"]:
                entry["paired"].append(monitor_id)

    def note_unpaired(self, address, monitor_id):
        """Drop the acceptance of a computer that turns out to have forgotten us."""
        with self.store.update(KNOWN) as known:
            if terms.has_forgotten(terms.acceptances(known).get(address), monitor_id):
                del known[address]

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
                raise Rejected("invalid_value", field="id")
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
        if monitor is not None and monitor.transform == ours:
            self._transform(monitor, original)
        with self.store.update(SESSIONS) as sessions:
            sessions.get(key, {}).get("rotations", {}).pop(description, None)

    def rotate(self, key, monitor, rotation):
        transform = terms.transform_for(monitor.transform, rotation)
        if transform == monitor.transform:
            return
        with self.store.update(SESSIONS) as sessions:
            rotations = sessions[key].setdefault("rotations", {})
            original = rotations.get(monitor.description, [monitor.transform])[0]
            rotations[monitor.description] = [original, transform]
        self._transform(monitor, transform)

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
