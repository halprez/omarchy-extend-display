"""The web API of one Sunshine, as far as we use it.

Credentials and paired computers live in its state file, as in the real one;
what is pending is held by whoever runs it.
"""

import base64
import json
import types

from extend_display import sunshine


class PairingRequest:
    """A computer waiting for somebody to type a PIN; `pin` is the only one that works."""

    def __init__(self, client, pin):
        self.client, self.pin = client, pin


def paired_clients(directory):
    state = json.loads((directory / "state.json").read_text())
    return [device["name"] for device in state["root"]["named_devices"] or []]


def set_clients(directory, names):
    path = directory / "state.json"
    state = json.loads(path.read_text())
    state["root"]["named_devices"] = [{"name": name} for name in names]
    path.write_text(json.dumps(state))


class SunshineWeb:
    """One connection to the Sunshine of `directory`, whose pending requests are `pending`."""

    def __init__(self, directory, pending, *, delivered=None):
        self.directory, self.pending = directory, pending
        self.delivered = [] if delivered is None else delivered  # (client, PIN)

    def request(self, method, path, payload, headers):
        self.status, self.body = self._answer(method, path, payload and json.loads(payload), headers)

    def getresponse(self):
        return types.SimpleNamespace(status=self.status, read=lambda: json.dumps(self.body))

    def close(self):
        pass

    def _answer(self, method, path, body, headers):
        state = json.loads((self.directory / "state.json").read_text())
        if "username" not in state:
            return 307, None
        user, _, password = (
            base64.b64decode(headers["Authorization"].split()[1]).decode().partition(":")
        )
        if (user, sunshine.password_hash(password, state["salt"])) != (
            state["username"],
            state["password"],
        ):
            return 401, None
        if path == "/api/csrf-token":
            return 200, {"csrf_token": "t"}
        if path == "/api/clients/list":
            names = paired_clients(self.directory)
            return 200, {"status": True, "named_certs": [{"name": name} for name in names]}
        if path == "/api/clients/unpair-all":
            set_clients(self.directory, [])
            return 200, {"status": True}
        if method == "GET":
            return 200, {"pairings": [{"id": str(n)} for n in range(len(self.pending))]}
        asking = self.pending.pop(int(body["pairing_id"]))
        self.delivered.append((asking.client, body["pin"]))
        if asking.pin not in (None, body["pin"]):
            return 200, {"status": False}
        set_clients(self.directory, [*paired_clients(self.directory), asking.client])
        return 200, {"status": True}
