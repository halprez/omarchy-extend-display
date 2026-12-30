"""One private Sunshine instance per virtual display.

Everything lives in the instance's own directory; ~/.config/sunshine is never used.
Written against Sunshine v2026.914.233613.
"""

import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import subprocess
import time
import uuid
from pathlib import Path

from .desktop import Failed, run

APP = "Display"
USERNAME = "extend-display"
MIN_VERSION = (2026, 914)  # first one tried with this pairing API

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}")
_OUTPUT = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,31}")
_MAX_CLIENT_NAME = 128  # bytes
_PIN_TIMEOUT = 15  # the answer waits for Moonlight to finish the handshake
_SCREEN_VARIABLES = ("WAYLAND_DISPLAY", "DISPLAY")


def check_version(run=run):
    found = re.search(r"Sunshine version: (\d+)\.(\d+)", run(["sunshine", "--version"]))
    if found is None or (int(found[1]), int(found[2])) < MIN_VERSION:
        raise Failed("this Sunshine version is not supported")


def without_screen(env):
    """`env` for a Sunshine that only pairs or unpairs: it finds no screen to capture.

    With `capture = wlr` and no display variable it has no capture method at all,
    so it never falls back to a real monitor while its output does not exist.
    """
    return {name: value for name, value in env.items() if name not in _SCREEN_VARIABLES}


def password_hash(password, salt):
    """As Sunshine stores it: SHA-256, last byte first, in upper case hexadecimal."""
    return hashlib.sha256((password + salt).encode()).digest()[::-1].hex().upper()


def with_credentials(data, password, salt):
    """The state file contents, with credentials that match `password`."""
    ours = data.get("username") == USERNAME and isinstance(data.get("salt"), str)
    if ours and data.get("password") == password_hash(password, data["salt"]):
        return data
    credentials = {"username": USERNAME, "salt": salt, "password": password_hash(password, salt)}
    return {**data, **credentials}


def _paired(data):
    """The computers paired in these state file contents, in a comparable form."""
    return json.dumps(data["root"].get("named_devices") or [], sort_keys=True)


def stop(*processes):
    """End Sunshine processes started by us, all at once; ended ones are left alone."""
    running = [process for process in processes if process.poll() is None]
    for process in running:
        process.terminate()
    deadline = time.monotonic() + 3
    for process in running:
        try:
            process.wait(max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Instance:
    def __init__(self, directory, *, name, output, port, control=True):
        self.directory = Path(directory)
        if not _NAME.fullmatch(name) or not _OUTPUT.fullmatch(output):
            raise ValueError("not a Sunshine or output name")
        if type(port) is not int or not 1029 <= port <= 65514:
            raise ValueError("port out of range")
        if any(c in str(self.directory) for c in "#\r\n"):
            raise ValueError("the directory cannot be written in a Sunshine config")
        self.name = name
        self.output = output
        self.port = port
        self.control = control  # whether the other computer's keyboard and mouse act here

    @property
    def web_port(self):
        return self.port + 1

    @property
    def certificate(self):
        """Created by Sunshine on its first run, next to its key."""
        return self.directory / "credentials" / "cert.pem"

    @property
    def password(self):
        try:
            return (self.directory / "password").read_text()
        except OSError:
            raise Failed("the instance has no password") from None

    def prepare(self):
        """Write what a run needs, keeping the identity and password of earlier runs.

        Sunshine never starts without credentials, or with whoever a PIN that
        was not confirmed may have paired: if the paired computers are not the
        ones there were before delivering it, all of them go.
        """
        for directory in (self.directory, self.directory / "credentials"):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            directory.chmod(0o700)
        if not (self.directory / "password").exists():
            _write_private(self.directory / "password", secrets.token_urlsafe(24))
        self._prepare_state()
        apps = {"env": {}, "apps": [{"name": APP}]}
        _write_private(self.directory / "apps.json", json.dumps(apps))
        _write_private(self.directory / "sunshine.conf", self._config())

    def mark_unconfirmed(self):
        """A PIN is about to be delivered, to whoever is asking."""
        try:
            paired = _paired(json.loads((self.directory / "state.json").read_bytes()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            paired = ""  # matches no list, so everything will be forgotten
        _write_private(self._unconfirmed, paired)

    def confirm(self):
        """The PIN paired the computer it was meant for, and no other."""
        self._unconfirmed.unlink(missing_ok=True)

    @property
    def _unconfirmed(self):
        return self.directory / "unconfirmed"

    def _prepare_state(self):
        path = self.directory / "state.json"
        try:
            stored = json.loads(path.read_bytes()) if path.exists() else None
            if stored is None:
                # A new unique id would make Moonlight see another computer.
                data = {"root": {"uniqueid": str(uuid.uuid4()).upper(), "named_devices": []}}
            else:
                data = stored
                marked = self._unconfirmed.exists()
                if marked and self._unconfirmed.read_text() != _paired(data):
                    data = {**data, "root": {**data["root"], "named_devices": []}}
            data = with_credentials(data, self.password, secrets.token_hex(8))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise Failed("the instance's state file is damaged") from None
        if data != stored:
            _write_private(path, json.dumps(data, ensure_ascii=False))
        self.confirm()

    def argv(self):
        return ["sunshine", str(self.directory / "sunshine.conf")]

    def _config(self):
        state = self.directory / "state.json"
        control = "enabled" if self.control else "disabled"
        options = {
            "sunshine_name": self.name,
            "port": self.port,
            "capture": "wlr",  # the portal waits for a dialog nobody sees
            "output_name": self.output,
            "file_state": state,
            "credentials_file": state,
            "file_apps": self.directory / "apps.json",
            "pkey": self.directory / "credentials" / "key.pem",
            "cert": self.certificate,
            "log_path": self.directory / "sunshine.log",
            # All three are on unless said otherwise. `keyboard` also stops the
            # shortcut that changes the captured screen; it has no switch of its own.
            "keyboard": control,
            "mouse": control,
            "controller": "disabled",
            "stream_audio": "disabled",
            "system_tray": "disabled",
            "origin_web_ui_allowed": "pc",
        }
        return "".join(f"{key} = {value}\n" for key, value in options.items())


class Api:
    """The web API of a running instance, trusted only with that instance's certificate."""

    def __init__(self, instance, *, connect=None, clock=time.monotonic, sleep=time.sleep):
        self._instance = instance
        self._connect = connect or self._https
        self._clock = clock
        self._sleep = sleep

    def wait_ready(self, timeout=15):
        """Return once the API accepts our password."""
        deadline = self._clock() + timeout
        while True:
            try:
                status, _ = self._request("GET", "/api/pin")
                if status == 200:
                    return
                if status in (401, 307):  # 307: it did not load any credentials
                    raise Failed("Sunshine does not accept the instance's password")
            except _Unreachable:
                pass
            if self._clock() >= deadline:
                raise Failed("Sunshine did not answer in time")
            self._sleep(0.5)

    def submit_pin(self, pin, client_name):
        """Deliver the PIN to the only pending request.

        None: nothing is pending, and the PIN has not left. True: it paired, and
        that is the only computer paired. False: anything else; the PIN must not
        be delivered again. A failure raised here happened before delivering it.
        """
        pairings = self._get("/api/pin").get("pairings") or []
        if not pairings:
            return None
        if len(pairings) > 1:
            return False
        name = client_name.encode()[:_MAX_CLIENT_NAME].decode(errors="ignore")
        body = {"pairing_id": pairings[0]["id"], "pin": pin, "name": name}
        self._instance.mark_unconfirmed()
        try:
            if self._post("/api/pin", body, timeout=_PIN_TIMEOUT).get("status") is not True:
                return False
            return len(self._get("/api/clients/list").get("named_certs") or ()) == 1
        except (Failed, TypeError, ValueError):  # an answer that makes no sense, too
            return False

    def unpair(self):
        """Forget every computer paired with this instance."""
        if self._post("/api/clients/unpair-all", {}).get("status") is not True:
            raise Failed("Sunshine did not unpair")

    def _get(self, path):
        return self._expect_object(*self._request("GET", path))

    def _post(self, path, body, *, timeout=5):
        token = self._get("/api/csrf-token").get("csrf_token", "")
        headers = {"X-CSRF-Token": token}
        return self._expect_object(
            *self._request("POST", path, body, headers=headers, timeout=timeout)
        )

    def _expect_object(self, status, data):
        if status != 200 or not isinstance(data, dict):
            raise Failed(f"Sunshine answered {status}")
        return data

    def _request(self, method, path, body=None, *, headers=None, timeout=5):
        credentials = f"{USERNAME}:{self._instance.password}".encode()
        headers = {
            "Authorization": f"Basic {base64.b64encode(credentials).decode()}",
            "Content-Type": "application/json",
            "Origin": f"https://localhost:{self._instance.web_port}",
            **(headers or {}),
        }
        payload = None if body is None else json.dumps(body)
        connection = None
        try:
            connection = self._connect(timeout)
            connection.request(method, path, payload, headers)
            response = connection.getresponse()
            status, text = response.status, response.read()
        except (OSError, http.client.HTTPException):
            raise _Unreachable("Sunshine is not answering") from None
        finally:
            if connection:
                connection.close()
        try:
            return status, json.loads(text)
        except ValueError:
            return status, None

    def _https(self, timeout):
        context = tls_context(self._instance.certificate)
        return http.client.HTTPSConnection(
            "127.0.0.1", self._instance.web_port, context=context, timeout=timeout
        )


def tls_context(certificate):
    """Accept exactly the holder of this self-signed certificate's key."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # it names no host; trust comes from the certificate
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    context.load_verify_locations(certificate)
    return context


class _Unreachable(Failed):
    pass


def _write_private(path, text):
    partial = path.with_name(path.name + ".part")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        os.fchmod(descriptor, 0o600)
        file.write(text)
    os.replace(partial, path)
