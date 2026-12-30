"""One private Sunshine instance per virtual display.

Everything lives in the instance's own directory; ~/.config/sunshine is never used.
Written against Sunshine v2026.914.233613.
"""

import base64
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


def check_version(run=run):
    found = re.search(r"Sunshine version: (\d+)\.(\d+)", run(["sunshine", "--version"]))
    if found is None or (int(found[1]), int(found[2])) < MIN_VERSION:
        raise Failed("this Sunshine version is not supported")


def stop(process):
    """End a Sunshine process started by us; nothing to do if it already ended."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class Instance:
    def __init__(self, directory, *, name, output, port):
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
        """Write what a run needs, keeping the identity and password of earlier runs."""
        for directory in (self.directory, self.directory / "credentials"):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            directory.chmod(0o700)
        state = self.directory / "state.json"
        if not state.exists():
            # A new unique id would make Moonlight see another computer.
            identity = {"uniqueid": str(uuid.uuid4()).upper(), "named_devices": []}
            _write_private(state, json.dumps({"root": identity}))
        if not (self.directory / "password").exists():
            _write_private(self.directory / "password", secrets.token_urlsafe(24))
        apps = {"env": {}, "apps": [{"name": APP}]}
        _write_private(self.directory / "apps.json", json.dumps(apps))
        _write_private(self.directory / "sunshine.conf", self._config())

    def argv(self):
        return ["sunshine", str(self.directory / "sunshine.conf")]

    def _config(self):
        state = self.directory / "state.json"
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
        """Return once the API accepts our password, setting it on the first run."""
        deadline = self._clock() + timeout
        while True:
            try:
                status, _ = self._request("GET", "/api/pin")
                if status == 200:
                    return
                if status == 401:
                    raise Failed("Sunshine does not accept the instance's password")
                if status == 307:  # no credentials yet
                    self._set_password()
            except _Unreachable:
                pass
            if self._clock() >= deadline:
                raise Failed("Sunshine did not answer in time")
            self._sleep(0.5)

    def submit_pin(self, pin, client_name):
        """Answer the pending pairing request; False while there is none or it fails."""
        pairings = self._get("/api/pin").get("pairings") or []
        if not pairings:
            return False
        if len(pairings) > 1:
            raise Failed("several computers are asking to pair")
        name = client_name.encode()[:_MAX_CLIENT_NAME].decode(errors="ignore")
        body = {"pairing_id": pairings[0]["id"], "pin": pin, "name": name}
        return self._post("/api/pin", body, timeout=_PIN_TIMEOUT).get("status") is True

    def unpair(self):
        """Forget every computer paired with this instance."""
        if self._post("/api/clients/unpair-all", {}).get("status") is not True:
            raise Failed("Sunshine did not unpair")

    def _set_password(self):
        password = self._instance.password
        body = {
            "currentUsername": "",
            "currentPassword": "",
            "newUsername": USERNAME,
            "newPassword": password,
            "confirmNewPassword": password,
        }
        status, _ = self._request("POST", "/api/password", body)
        if status != 200:
            raise Failed("Sunshine did not take the password")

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
