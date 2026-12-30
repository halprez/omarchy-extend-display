"""«Prepare» and «Remove», run in a terminal the user can see.

Diagnose without changing anything, list, ask once, do. Every change of our own
is written to `setup.json` before it is made, so an interrupted run can be
repeated and undone. Over SSH only the constant commands below are run.
"""

import ipaddress
import json
import shutil
import subprocess
import time
from pathlib import Path

from . import Rejected, client, connection, desktop, peer, terms
from .borrower import INSTANCES, Borrower, hosts_in
from .lender import LENDING, Lender
from .screens import Screens
from .setup_plan import (
    Facts,
    SETUP,
    UFW_CONF,
    added_rules,
    firewall_change,
    plan_changes,
    recorded_rules,
    rules_for,
    ssh_problem,
    ufw_argv,
    ufw_enabled,
)
from .setup_texts import language, text
from .state import Store

PLUGIN_ID = "halprez.extend-display"
REPOSITORY = "https://github.com/halprez/omarchy-extend-display.git"

_PLUGIN_DIR = f".config/omarchy/plugins/{PLUGIN_ID}"  # relative to the remote home
# A login shell, so OMARCHY_PATH is set whatever the user's shell is.
_PROBE = (
    "bash -lc '"
    "command -v omarchy-pkg-add >/dev/null && echo extd:omarchy; "
    "command -v moonlight >/dev/null && echo extd:moonlight; "
    f"test -x {_PLUGIN_DIR}/bin/extend-display && echo extd:plugin; "
    "echo extd:done'"
)
CLEAN_THERE = f"~/{_PLUGIN_DIR}/bin/extend-display-setup remove"
_REMOTE = {
    "peer_moonlight": "bash -lc 'omarchy-pkg-add moonlight-qt'",
    "peer_plugin": f"bash -lc 'omarchy plugin add {REPOSITORY} --enable --yes'",
    "peer_update": f"bash -lc 'omarchy plugin update {PLUGIN_ID} --yes'",
    "clean": f"bash -lc '{_PLUGIN_DIR}/bin/extend-display-setup remove --confirmed'",
    "remove_plugin": f"bash -lc 'omarchy plugin remove {PLUGIN_ID} --yes'",
    "drop_moonlight": "bash -lc 'omarchy-pkg-drop moonlight-qt'",
}
_PACKAGES = {"sunshine": "sunshine", "moonlight": "moonlight-qt"}  # program -> package
_FIREWALL = ("firewall_open", "firewall_close")
_HERE = ("sunshine", "moonlight", *_FIREWALL)


class Terminal:
    """The terminal the user is looking at, and the commands run in it."""

    def say(self, message=""):
        print(message, flush=True)

    def ask(self, question):
        try:
            return input(f"{question}\n> ").strip()
        except EOFError:
            return ""

    def confirm(self, question, yes, no):
        code = self.interactive(
            ["gum", "confirm", "--default=false", f"--affirmative={yes}", f"--negative={no}",
             question]
        )
        if code == 130:
            raise KeyboardInterrupt
        return code == 0

    def interactive(self, argv):
        """Run with the terminal as is, for passwords and questions; the exit code."""
        try:
            return subprocess.run(argv).returncode
        except OSError:
            return 127

    def capture(self, argv, timeout=30):
        """(exit code, stdout, stderr) of a command."""
        try:
            done = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, "", "timed out"
        except OSError as error:
            return 127, "", error.strerror or ""
        return done.returncode, done.stdout, done.stderr


class _Stop(Exception):
    """The run cannot go on; why has already been said."""


class Setup:
    def __init__(
        self,
        store=None,
        *,
        terminal=None,
        lang=None,
        which=shutil.which,
        read_offer=client.read_offer,
        ufw_conf=UFW_CONF,
        ssh_config=None,
        screens=None,
        lender=None,
        sleep=time.sleep,
    ):
        self.store = store or Store()
        self.borrower = Borrower(self.store)
        self.terminal = terminal or Terminal()
        self._lang = lang or language()
        self._which = which
        self._read_offer = read_offer
        self._ufw_conf = ufw_conf
        self._ssh_config = ssh_config or Path.home() / ".ssh/config"
        self._screens = screens or Screens(self.store)
        self._lender = lender or Lender(self.store)
        self._sleep = sleep

    def _t(self, key, *values):
        return text(self._lang, key, *values)

    def _say(self, key, *values):
        self.terminal.say(self._t(key, *values))

    def _confirm(self, key, *values):
        return self.terminal.confirm(self._t(key, *values), self._t("yes"), self._t("no"))

    # Prepare

    def prepare(self, *, choose=False):
        """With `choose`, ask which computer to use even if one is already chosen."""
        try:
            return self._prepare(choose)
        except _Stop:
            return 1

    def _prepare(self, choose):
        lends = any(
            isinstance(entry, dict) and entry.get("lent") is True
            for entry in self.store.load(LENDING).values()
        )
        host = self.borrower.host
        if choose or not (host or lends):
            host = self._pick_host(host)
        self._say("checking")
        offer, route, found = None, None, {}
        if host:
            found = self._probe(host)
            if found["peer_plugin"] == "ok":
                offer, found["peer_plugin"] = self._try_offer(host)
            route = self._route(host)
            found["firewall"] = self._firewall_need(host, offer, route, found["peer_plugin"])
        facts = Facts(
            borrows=bool(host),
            lends=lends,
            sunshine=bool(self._which("sunshine")),
            moonlight=bool(self._which("moonlight")),
            **found,
        )
        steps = plan_changes(facts)
        if not steps:
            self._remember(host, route)
            if host:
                self._moonlight_is_there(host)
            self._say("nothing")
            return self._finish(host, lends)
        self._show(steps, host, route)
        if not self._confirm("confirm"):
            self._say("cancelled")
            return 0
        self._remember(host, route)
        if found.get("peer_moonlight"):
            self._moonlight_is_there(host)
        for step in steps:
            if step not in _FIREWALL:
                self._apply(step, host)
        if route and not set(steps).isdisjoint(_FIREWALL):  # never a change not listed
            self._firewall(host, route)
        return self._finish(host, lends)

    def _pick_host(self, current):
        """The computer to use from now on; a live connection keeps the current one."""
        host = self._ask_host(current) or current
        record = self.store.load(connection.CONNECTION)
        if current and host != current and record.get("phase", "idle") != "idle":
            if self.store.held(record["key"]):
                self._say("disconnect_first", current)
                raise _Stop
        return host

    def _ask_host(self, current):
        try:
            hosts = hosts_in(self._ssh_config.read_text(errors="replace"))
        except OSError:
            hosts = []
        for number, name in enumerate(hosts, 1):
            self.terminal.say(f"  {number}) {name}")
        while True:
            question = "ask_other_host" if current else "ask_host"
            answer = self.terminal.ask(self._t(question, current))
            if answer.isdecimal() and 0 < int(answer) <= len(hosts):
                return hosts[int(answer) - 1]
            if not answer:
                return None
            try:
                return peer.valid_destination(answer)
            except Rejected:
                self._say("bad_host")

    def _probe(self, host):
        command = [*peer.ssh_argv(host)[:-1], _PROBE]
        code, out, err = self.terminal.capture(command)
        if code != 0 and ssh_problem(err) == "ssh_trust":
            self._say("ssh_trust", host)
            self.terminal.interactive(
                ["ssh", "-o", "StrictHostKeyChecking=ask", "-o", "ForwardAgent=no",
                 "-o", "ClearAllForwardings=yes", "--", host, "true"]
            )
            code, out, err = self.terminal.capture(command)
        lines = set(out.split())
        if code != 0 or "extd:done" not in lines:
            self._say(ssh_problem(err), host)
            said = terms.clean_text(" ".join(err.split()), "")
            if said:
                self._say("ssh_said", said)
            self._note(host, ssh_failed=True)
            raise _Stop
        self._note(host, ssh_failed=False)
        if "extd:omarchy" not in lines:
            self._say("not_omarchy", host)
            raise _Stop
        return {
            "peer_moonlight": "extd:moonlight" in lines,
            "peer_plugin": "ok" if "extd:plugin" in lines else "absent",
        }

    def _try_offer(self, host):
        """(offer or None, state of the plugin there)."""
        try:
            return self._read_offer(host), "ok"
        except Rejected as error:
            return None, "outdated" if error.code == "bad_version" else "ok"

    def _route(self, host):
        """{"address", "bypass"}: where `host` connects from, and whether ufw sees it."""
        try:
            address = ipaddress.ip_address(peer.address_of(host, run=self._output))
        except (desktop.Failed, ValueError):
            return None
        if getattr(address, "scope_id", None):
            return None
        return {"address": str(address), "bypass": self._through_tailscale(str(address))}

    def _through_tailscale(self, address):
        """Whether Tailscale accepts this traffic ahead of ufw.

        Its netfilter mode "on" (2) puts an accept-all chain for its interface at
        the top of INPUT. Anything we cannot tell counts as "no".
        """
        try:
            (route,) = json.loads(self._output(["ip", "-j", "route", "get", address]))
            if not route["dev"].startswith("tailscale"):
                return False
            return json.loads(self._output(["tailscale", "debug", "prefs"]))["NetfilterMode"] == 2
        except (desktop.Failed, ValueError, KeyError, TypeError, AttributeError):
            return False

    def _output(self, argv):
        code, out, _ = self.terminal.capture(argv)
        if code != 0:
            raise desktop.Failed(f"{argv[0]} exited with {code}")
        return out

    def _firewall_need(self, host, offer, route, plugin):
        if route is None:  # without an address, rules are neither added nor judged
            return None
        record = self.store.load(SETUP)
        recorded = recorded_rules(record, "rules")
        if not self._needs_rules(route):
            return "close" if recorded else None
        if plugin != "ok":
            return "open"
        if offer is None:
            offer = self.borrower.offer(host)
        return firewall_change(
            host,
            [m["monitor"] for m in offer["monitors"]],
            self.store.load(INSTANCES),
            route["address"],
            recorded,
            recorded_rules(record, "existing"),
        )

    def _needs_rules(self, route):
        return not route["bypass"] and ufw_enabled(self._ufw_conf)

    def _show(self, steps, host, route):
        self.terminal.say()
        self._say("plan")
        details = {
            "do_plugin": (REPOSITORY,),
            "do_firewall_open": (host, route and route["address"]),
        }
        for title, mine in (("here", True), ("there", False)):
            chosen = [step for step in steps if (step in _HERE) == mine]
            if not chosen:
                continue
            self._say(title, host)
            for step in chosen:
                key = "do_" + step.removeprefix("peer_")
                self.terminal.say("  - " + self._t(key, *details.get(key, ())))
        if host and route is None:
            self._say("no_address", host)
        elif route and route["bypass"] and ufw_enabled(self._ufw_conf):
            self._say("tailscale_bypass", host)
        self._say("password")
        self.terminal.say()

    def _apply(self, step, host):
        if step in _PACKAGES:
            self._install(step)
            return
        added = {"peer_moonlight": "moonlight-qt", "peer_plugin": "plugin"}.get(step)
        if added:
            self._mark(host, added, True)  # before, in case the run is interrupted
        if self._remote(host, step) == 0:
            if step == "peer_moonlight":
                self._moonlight_is_there(host)
            return
        there = self._probe(host)
        if step == "peer_plugin":
            if there["peer_plugin"] == "ok":  # copied; only enabling it failed
                self._say("not_enabled", host)
                return
            self._mark(host, added, False)
        if step == "peer_moonlight" and not there["peer_moonlight"]:
            self._note(host, no_moonlight=True)
            self._mark(host, added, False)
        self._say("failed")
        raise _Stop

    def _moonlight_is_there(self, host):
        self._note(host, no_moonlight=False)
        connection.clear_error(self.store, only={"no_moonlight"})

    def _install(self, program):
        package = _PACKAGES[program]
        self._package(package, True)
        code = self.terminal.interactive(["omarchy-pkg-add", package])
        if code != 0 or not self._which(program):
            if not self._which(program):
                self._package(package, False)
            self._say("failed")
            raise _Stop

    def _remote(self, host, command):
        """Run one of our constant commands there, with a terminal for its questions."""
        argv = peer.ssh_argv(host)[:-1]
        argv[argv.index("-T")] = "-t"
        return self.terminal.interactive([*argv, _REMOTE[command]])

    def _firewall(self, host, route):
        offer, plugin = self._try_offer(host)
        if offer is None:
            return  # `_finish` says why
        self.borrower.save_offer(host, offer)
        if not self._firewall_need(host, offer, route, plugin):
            return
        desired = set()
        if self._needs_rules(route):
            self.borrower.firewall_ports(host)  # gives every offered monitor its port
            bases = self.borrower.known(host).values()
            desired = rules_for(route["address"], bases)
        self._set_rules(desired)

    def _set_rules(self, desired):
        """Make our firewall rules exactly `desired`, leaving everyone else's alone."""
        code, listing, _ = self.terminal.capture(["sudo", "ufw", "show", "added"], timeout=None)
        if code != 0:
            self._say("failed")
            raise _Stop
        ours, others = added_rules(listing)
        record = self.store.load(SETUP)
        recorded = recorded_rules(record, "rules")
        for rule in sorted(recorded - desired):
            if rule in ours:
                self._ufw(ufw_argv(rule, delete=True))
            self._keep("rules", rule, False)
        with self.store.update(SETUP) as record:
            record["existing"] = sorted(desired & others)
        for rule in sorted(desired - others - ours):
            self._keep("rules", rule, True)
            self._ufw(ufw_argv(rule))
        for rule in sorted(desired & ours):
            self._keep("rules", rule, True)

    def _ufw(self, argv):
        if self.terminal.interactive(argv) != 0:
            self._say("failed")
            raise _Stop

    def _finish(self, host, lends):
        """Check for real that the offer can be read, and say what to do next."""
        if not host:
            self._say("next_lender")
            return 0
        try:
            offer = self._read_offer(host)
        except Rejected as error:
            self._say("offer_failed", host, error.code)
            if error.code == "no_graphical_session":
                self._say("offer_no_graphical_session", host)
            if error.code == "bad_version":
                self._say("still_outdated")
            return 1
        self.borrower.save_offer(host, offer)
        monitors = offer["monitors"]
        self._say("ready", terms.clean_text(offer["name"]), len(monitors))
        if monitors:
            self._say("next_connect")
        else:
            self._say("next_lend", host)
            route = self.store.load(SETUP).get("routes", {}).get(host)
            if route and self._needs_rules(route):
                self._say("next_firewall")
        return 0

    # The record

    def _remember(self, host, route):
        """The chosen server and the route to it, once nothing is left to confirm."""
        if not host:
            return
        connection.choose_host(self.borrower, host)
        if route:
            with self.store.update(SETUP) as record:
                record.setdefault("routes", {})[host] = route

    def _note(self, host, **facts):
        """Note a failure, or clear it; a success alone creates nothing."""
        with self.store.update(SETUP) as record:
            entry = record.get("peers", {}).get(host, {})
            if any(facts.values()) or any(entry.get(key) for key in facts):
                record.setdefault("peers", {}).setdefault(host, {}).update(facts)

    def _mark(self, host, thing, installed):
        with self.store.update(SETUP) as record:
            entry = record.setdefault("peers", {}).setdefault(host, {})
            entry["installed"] = _with(entry.get("installed", []), thing, installed)

    def _package(self, package, installed):
        with self.store.update(SETUP) as record:
            record["packages"] = _with(record.get("packages", []), package, installed)

    def _keep(self, key, rule, present):
        with self.store.update(SETUP) as record:
            record[key] = sorted(_with(recorded_rules(record, key), rule, present))

    # Remove

    def remove(self, *, confirmed=False):
        """`confirmed`: the person already said yes on the other computer."""
        try:
            return self._remove(confirmed)
        except _Stop:
            return 1

    def _remove(self, confirmed):
        if not self.store.directory.exists():
            self._say("remove_nothing")
            return 0
        record = self.store.load(SETUP)
        rules = recorded_rules(record, "rules") if self._which("ufw") else set()
        self.terminal.say()
        self._say("remove_plan")
        if rules:
            self.terminal.say("  - " + self._t("remove_rules", len(rules)))
        self.terminal.say("  - " + self._t("remove_state", self.store.directory))
        self._say_cuts()
        self._say("remove_kept")
        if not confirmed and not self._confirm("remove_confirm"):
            self._say("cancelled")
            return 0
        self._disconnect()
        record = self.store.load(SETUP)  # it may have changed while we waited
        if rules:
            self._say("password")
            self._set_rules(set())
        for host, entry in record.get("peers", {}).items():
            if entry.get("installed"):
                self._remove_there(host, entry["installed"])
        self._drop_packages(record.get("packages", []))
        shutil.rmtree(self.store.directory)
        self._say("removed")
        return 0

    def _say_cuts(self):
        """The connections that removing will end."""
        current = self.store.load(connection.CONNECTION)
        if current.get("phase", "idle") != "idle":
            self._say("remove_cuts_own", current["host"])
        for holder in sorted(set(self._lender.holders().values())):
            self._say("remove_cuts_holder", terms.clean_text(holder))

    def _disconnect(self):
        """End our connection, and take back what another computer is using."""
        current = self.store.load(connection.CONNECTION)
        if current.get("phase", "idle") != "idle":
            unit = client.unit_name(current["key"])
            self.terminal.capture(["systemctl", "--user", "stop", unit])
        try:
            self._screens.reconcile()
        except (Rejected, desktop.Failed):
            pass  # no desktop to give anything back to
        for monitor in self._lender.holders():
            self._lender.reclaim(monitor)
        for _ in range(50):
            if not self._lender.holders():
                return
            self._sleep(0.2)

    def _remove_there(self, host, installed):
        code, out, _ = self.terminal.capture([*peer.ssh_argv(host)[:-1], _PROBE])
        if code != 0 or "extd:done" not in out.split():
            self._say("peer_manual", host)
            if "plugin" in installed:
                self.terminal.say(f"  {CLEAN_THERE}")
                self.terminal.say(f"  omarchy plugin remove {PLUGIN_ID}")
            if "moonlight-qt" in installed:
                self.terminal.say("  omarchy pkg drop moonlight-qt")
            return
        left = []
        if "plugin" in installed and "extd:plugin" in out.split():
            if self._confirm("ask_peer_plugin", host):
                # Without its cleanup, the plugin is the only way to finish it there.
                if self._remote(host, "clean") != 0:
                    self._say("peer_unclean", host, CLEAN_THERE)
                    left.append(PLUGIN_ID)
                elif self._remote(host, "remove_plugin") != 0:
                    left.append(PLUGIN_ID)
            else:
                left.append(PLUGIN_ID)
        if "moonlight-qt" in installed and "extd:moonlight" in out.split():
            if not self._confirm("ask_peer_drop", host, "moonlight-qt"):
                left.append("moonlight-qt")
            elif self._remote(host, "drop_moonlight") != 0:
                left.append("moonlight-qt")
        if left:
            self._say("peer_remains", host, ", ".join(left))

    def _drop_packages(self, packages):
        for program, package in _PACKAGES.items():
            if package not in packages or not self._which(program):
                continue
            if self._confirm("ask_drop", package):
                if self.terminal.interactive(["omarchy-pkg-drop", package]) != 0:
                    self._say("remove_failed")
                    raise _Stop
                self._package(package, False)


def _with(items, item, present):
    others = [other for other in items if other != item]
    return [*others, item] if present else others


def main(argv):
    if argv not in ([], ["choose"], ["remove"], ["remove", "--confirmed"]):
        print("usage: extend-display-setup [choose | remove]")
        return 2
    try:
        setup = Setup()
        if argv[:1] == ["remove"]:
            return setup.remove(confirmed="--confirmed" in argv)
        return setup.prepare(choose=argv == ["choose"])
    except KeyboardInterrupt:
        return 130
