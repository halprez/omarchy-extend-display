import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from extend_display import Rejected, ports, protocol, setup, setup_plan
from extend_display.borrower import INSTANCES, Borrower
from extend_display.connection import CONNECTION, error_of
from extend_display.lender import LENDING
from extend_display.setup_plan import SETUP, Facts, plan_changes
from extend_display.setup_texts import TEXTS, language
from extend_display.state import Store

from .borrower_case import offer

LENDER = "192.168.1.20"
COMMENT = ["comment", "extend-display"]


class PlanTest(unittest.TestCase):
    def facts(self, **changed):
        return Facts(**{"borrows": True, "lends": False, "sunshine": True, "moonlight": False,
                        **changed})

    def test_each_gap_is_one_change(self):
        for changed, steps in (
            ({}, []),
            ({"sunshine": False}, ["sunshine"]),
            ({"borrows": False, "sunshine": False}, []),
            ({"lends": True}, ["moonlight"]),
            ({"peer_moonlight": False, "peer_plugin": "absent", "firewall": "open"},
             ["peer_moonlight", "peer_plugin", "firewall_open"]),
            ({"peer_moonlight": True, "peer_plugin": "outdated"}, ["peer_update"]),
            ({"firewall": "close"}, ["firewall_close"]),
        ):
            with self.subTest(changed=changed):
                self.assertEqual(plan_changes(self.facts(**changed)), steps)


class RulesTest(unittest.TestCase):
    def test_only_the_open_ports_of_each_instance(self):
        rules = setup_plan.rules_for(LENDER, [48089])
        self.assertEqual(
            sorted(port for _, proto, port in rules if proto == "tcp"), [48084, 48089, 48110]
        )
        self.assertEqual(
            sorted(port for _, proto, port in rules if proto == "udp"), [48098, 48099, 48100]
        )
        self.assertNotIn(ports.Ports(48089).web_ui, {port for _, _, port in rules})

    def test_ufw_listing_tells_our_rules_from_the_others(self):
        listing = (
            "Added user rules (see 'ufw status' for running firewall):\n"
            "ufw allow from 192.168.1.20 to any port 48084 proto tcp comment 'extend-display'\n"
            "ufw allow from 192.168.1.20 to any port 48089 proto tcp comment 'mine'\n"
            "ufw allow from 192.168.1.20 to any port 48098 proto udp\n"
            "ufw allow 22/tcp\n"
        )
        ours, others = setup_plan.added_rules(listing)
        self.assertEqual(ours, {(LENDER, "tcp", 48084)})
        self.assertEqual(others, {(LENDER, "tcp", 48089), (LENDER, "udp", 48098)})

    def test_ssh_failures(self):
        for stderr, problem in (
            ("No ED25519 host key is known for desk.\nHost key verification failed.",
             "ssh_trust"),
            ("WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nHost key verification failed.",
             "ssh_changed"),
            ("me@desk: Permission denied (publickey).", "ssh_denied"),
            ("ssh: connect to host desk port 22: Connection refused", "ssh_unreachable"),
        ):
            with self.subTest(problem=problem):
                self.assertEqual(setup_plan.ssh_problem(stderr), problem)


class TextsTest(unittest.TestCase):
    def test_every_text_has_both_languages_with_the_same_places(self):
        for key, (english, spanish) in TEXTS.items():
            with self.subTest(key=key):
                for place in ("{0}", "{1}"):
                    self.assertEqual(place in english, place in spanish)

    def test_language_is_the_one_omarchy_uses(self):
        with tempfile.TemporaryDirectory() as directory:
            chosen = Path(directory, "language")
            environ = {"OMARCHY_LANGUAGE_FILE": str(chosen), "LANG": "es_ES.UTF-8"}
            self.assertEqual(language(environ), "en")
            chosen.write_text("es\n")
            self.assertEqual(language(environ), "es")


class World:
    """Both computers, the firewall and the person at the terminal."""

    def __init__(self):
        self.here = {"ssh"}
        self.there = {"omarchy"}
        self.ssh_error = None
        self.ufw = []  # rules as word lists
        self.route_device = "eno1"
        self.answers = []  # to yes/no questions; "yes" once exhausted
        self.typed = []
        self.said = []
        self.ran = []  # interactive commands
        self.captured = []
        self.asked = []
        self.fail = set()  # programs or remote commands that do not work
        self.monitors = offer()["monitors"]
        self.offer_error = None
        self.holders = {}  # monitor -> computer using it
        self.touched = []  # what was done to connections
        self.on_reconcile = lambda: None

    # The terminal

    def say(self, message=""):
        self.said.append(message)

    def ask(self, question):
        self.said.append(question)
        return self.typed.pop(0) if self.typed else ""

    def confirm(self, question, yes, no):
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else True

    def capture(self, argv, timeout=30):
        self.captured.append(argv)
        if argv[0] == "ssh" and argv[1] == "-G":
            return 0, f"hostname {LENDER}\n", ""
        if argv[0] == "ssh":
            if self.ssh_error:
                return 255, "", self.ssh_error
            found = "".join(f"extd:{thing}\n" for thing in sorted(self.there))
            return 0, found + "extd:done\n", ""
        if argv[0] == "getent":
            return 0, f"{LENDER} STREAM desk\n", ""
        if argv[0] == "ip":
            return 0, f'[{{"dev": "{self.route_device}"}}]', ""
        if argv[0] == "tailscale":
            return 0, '{"NetfilterMode": 2}', ""
        if argv == ["sudo", "ufw", "show", "added"]:
            return 0, "".join(shlex.join(["ufw", *rule]) + "\n" for rule in self.ufw), ""
        return 0, "", ""

    def interactive(self, argv):
        self.ran.append(argv)
        if argv[0] == "ssh":
            return self._remote(argv[-1])
        if argv[0] in self.fail:
            return 1
        if argv[0] == "omarchy-pkg-add":
            self.here.add("moonlight" if argv[1] == "moonlight-qt" else argv[1])
        if argv[0] == "omarchy-pkg-drop":
            self.here.discard("moonlight" if argv[1] == "moonlight-qt" else argv[1])
        if argv[:2] == ["sudo", "ufw"]:
            if argv[2] == "delete":
                self.ufw = [rule for rule in self.ufw if rule[:9] != argv[3:]]
            else:
                self.ufw.append(argv[2:])
        return 0

    def _remote(self, command):
        for name, constant in setup._REMOTE.items():
            if command == constant:
                if name in self.fail:
                    return 1
                if name == "peer_moonlight":
                    self.there.add("moonlight")
                if name == "peer_plugin":
                    self.there.add("plugin")
                if name == "remove_plugin":
                    self.there.discard("plugin")
                if name == "drop_moonlight":
                    self.there.discard("moonlight")
                if name == "peer_update":
                    self.offer_error = None
        return 0

    # The rest of the computer

    def which(self, program):
        return program if program in self.here | {"ufw"} else None

    def read_offer(self, host):
        if "plugin" not in self.there:
            raise Rejected("link_lost")
        if self.offer_error:
            raise Rejected(self.offer_error)
        return offer(*self.monitors) if self.monitors else {"name": "desk", "monitors": []}


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = Store(self.directory / "state")
        self.world = World()
        self.ufw_conf = self.directory / "ufw.conf"
        self.ufw_conf.write_text("ENABLED=yes\n")
        (self.directory / "ssh_config").write_text("Host desk\n")

    def setup_run(self, *, lang="en"):
        world = self.world

        class Desktop:
            def reconcile(self):
                world.touched.append("reconcile")
                world.on_reconcile()

        class Lending:
            def holders(self):
                return dict(world.holders)

            def reclaim(self, monitor):
                world.touched.append(f"reclaim {monitor}")
                del world.holders[monitor]

        return setup.Setup(
            self.store,
            terminal=world,
            lang=lang,
            which=world.which,
            read_offer=world.read_offer,
            ufw_conf=self.ufw_conf,
            ssh_config=self.directory / "ssh_config",
            screens=Desktop(),
            lender=Lending(),
            sleep=lambda _: None,
        )

    def choose(self, host="desk"):
        Borrower(self.store).choose_host(host)

    def missing(self, lending=False):
        return setup_plan.missing(
            lending=lending, store=self.store, which=self.world.which, ufw_conf=self.ufw_conf
        )

    def record(self):
        return self.store.load(SETUP)

    def changes(self):
        """What has been run that changes something."""
        return self.world.ran


class PrepareTest(Case):
    def test_from_scratch_both_computers_end_up_ready(self):
        self.world.typed = ["1"]
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertIn("sunshine", self.world.here)
        self.assertEqual(self.world.there, {"omarchy", "moonlight", "plugin"})
        self.assertEqual(len(self.world.asked), 1)
        self.assertEqual(len(self.world.ufw), 12)
        self.assertTrue(all(rule[2] == LENDER and rule[-2:] == COMMENT for rule in self.world.ufw))
        self.assertEqual(Borrower(self.store).host, "desk")
        self.assertEqual(self.missing(), [])
        everything = self.world.ran + self.world.captured
        self.assertFalse(any("systemctl" in argv for argv in everything))

    def test_not_confirming_changes_nothing(self):
        self.choose()
        self.world.answers = [False]
        before = self.store.load("use")
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertEqual(self.changes(), [])
        self.assertEqual(self.store.load("use"), before)
        self.assertEqual(self.record(), {})
        self.assertEqual(self.missing(), ["sunshine", "plugin"])

    def test_a_second_run_does_nothing_and_needs_no_password(self):
        self.choose()
        self.setup_run().prepare()
        del self.world.ran[:], self.world.captured[:], self.world.asked[:]
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertEqual(self.changes(), [])
        self.assertEqual(self.world.asked, [])
        self.assertFalse(any(argv[0] == "sudo" for argv in self.world.captured))

    def test_new_ports_replace_the_old_rules(self):
        self.choose()
        self.setup_run().prepare()
        with self.store.update(INSTANCES) as entries:
            key = protocol.opaque_id("desk", self.world.monitors[0]["monitor"])
            old = entries[key]["port"]
            entries[key] = {**entries[key], "port": 49089, "retired": [old]}
        self.assertEqual(self.missing(), ["firewall"])
        self.setup_run().prepare()
        opened = {int(rule[6]) for rule in self.world.ufw}
        self.assertIn(49089, opened)
        self.assertNotIn(old, opened)
        self.assertEqual(self.missing(), [])

    def test_tailscale_needs_no_rule(self):
        self.choose()
        self.world.route_device = "tailscale0"
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertEqual(self.world.ufw, [])
        self.assertFalse(any(argv[0] == "sudo" for argv in self.changes()))
        self.assertEqual(self.missing(), [])

    def test_nothing_lent_yet_then_the_firewall_is_reported_later(self):
        self.choose()
        self.world.monitors = []
        self.setup_run().prepare()
        self.assertEqual(self.world.ufw, [])
        self.assertEqual(self.missing(), [])
        self.world.monitors = offer()["monitors"]
        Borrower(self.store).save_offer("desk", offer())
        self.assertEqual(self.missing(), ["firewall"])

    def test_a_rule_that_was_already_there_stays_as_it_was(self):
        self.choose()
        mine = ["allow", "from", LENDER, "to", "any", "port", "48084", "proto", "tcp"]
        self.world.ufw = [mine]
        self.setup_run().prepare()
        self.assertEqual(self.world.ufw.count(mine), 1)
        self.assertEqual(len(self.world.ufw), 12)
        self.assertEqual(self.missing(), [])
        self.setup_run().remove()
        self.assertEqual(self.world.ufw, [mine])

    def test_an_interrupted_run_leaves_a_record_that_a_new_one_completes(self):
        self.choose()
        interactive = self.world.interactive

        def interrupted(argv):
            if argv[0] == "omarchy-pkg-add":
                raise KeyboardInterrupt
            return interactive(argv)

        self.world.interactive = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.setup_run().prepare()
        self.assertEqual(self.record()["packages"], ["sunshine"])
        self.world.interactive = interactive
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertEqual(self.record()["packages"], ["sunshine"])

    def test_a_failed_step_stops_and_is_not_recorded(self):
        self.choose()
        self.world.fail = {"omarchy-pkg-add"}
        self.assertEqual(self.setup_run().prepare(), 1)
        self.assertEqual(self.record()["packages"], [])
        self.assertEqual(len(self.changes()), 1)

    def test_moonlight_that_could_not_be_installed_stays_missing(self):
        self.choose()
        self.world.here.add("sunshine")
        self.world.there.add("plugin")
        Borrower(self.store).save_offer("desk", offer())
        self.ufw_conf.write_text("ENABLED=no\n")
        self.world.fail = {"peer_moonlight"}
        self.assertEqual(self.setup_run().prepare(), 1)
        self.assertEqual(self.missing(), ["moonlight"])

    def test_the_missing_moonlight_error_goes_once_it_is_there(self):
        for installed in (False, True):
            with self.subTest(already_installed=installed):
                self.choose()
                self.world.here.add("sunshine")
                self.world.there = {"omarchy", "plugin"} | ({"moonlight"} if installed else set())
                Borrower(self.store).save_offer("desk", offer())
                self.ufw_conf.write_text("ENABLED=no\n")
                record = {"key": "0" * 16, "host": "desk", "phase": "idle"}
                self.store.save(CONNECTION, {**record, "error": error_of("no_moonlight")})

                self.world.fail = {"peer_moonlight"}
                if not installed:
                    self.setup_run().prepare()
                    self.assertEqual(self.store.load(CONNECTION)["error"]["code"], "no_moonlight")
                self.world.fail = set()
                self.assertEqual(self.setup_run().prepare(), 0)

                self.assertEqual(self.store.load(CONNECTION), {})

    def test_that_error_also_goes_when_only_something_else_was_missing(self):
        self.choose()
        self.world.there |= {"plugin", "moonlight"}
        record = {"key": "0" * 16, "host": "desk", "phase": "idle"}
        self.store.save(CONNECTION, {**record, "error": error_of("no_moonlight")})

        self.assertEqual(self.setup_run().prepare(), 0)

        self.assertIn(["omarchy-pkg-add", "sunshine"], self.changes())
        self.assertEqual(self.store.load(CONNECTION), {})

    def test_an_incompatible_plugin_is_updated(self):
        self.choose()
        self.world.there |= {"plugin", "moonlight"}
        self.world.offer_error = "bad_version"
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertIn(setup._REMOTE["peer_update"], [argv[-1] for argv in self.changes()])

    def test_only_constant_commands_reach_the_other_computer(self):
        self.choose()
        self.setup_run().prepare()
        constants = {*setup._REMOTE.values(), setup._PROBE}
        remote = [
            argv for argv in self.world.ran + self.world.captured
            if argv[0] == "ssh" and argv[1] != "-G"
        ]
        self.assertTrue(remote)
        for argv in remote:
            self.assertIn(argv[-1], constants)
            self.assertEqual(argv[-3:-1], ["--", "desk"])
            self.assertIn("StrictHostKeyChecking=yes", argv)

    def test_names_from_the_other_computer_are_printed_clean(self):
        self.choose()
        self.world.ssh_error = "\x1b]0;owned\x07Connection refused"
        self.assertEqual(self.setup_run().prepare(), 1)
        self.assertNotIn("\x1b", "".join(self.world.said))

    def test_ssh_without_a_key_is_explained_and_nothing_runs(self):
        self.choose()
        self.world.ssh_error = "me@desk: Permission denied (publickey)."
        self.assertEqual(self.setup_run().prepare(), 1)
        self.assertEqual(self.changes(), [])
        self.assertIn("tailscale set --ssh", "\n".join(self.world.said))
        self.assertEqual(self.missing(), ["sunshine", "ssh"])

    def test_an_unknown_host_key_is_left_to_ssh_to_ask(self):
        self.choose()
        self.world.ssh_error = "Host key verification failed."
        self.setup_run().prepare()
        self.assertEqual(len(self.changes()), 1)
        self.assertIn("StrictHostKeyChecking=ask", self.changes()[0])

    def test_a_computer_that_only_lends_installs_moonlight_and_is_asked_no_server(self):
        with self.store.update(LENDING) as lending:
            lending["Panel"] = {"lent": True}
        self.assertEqual(self.setup_run(lang="es").prepare(), 0)
        self.assertEqual(self.changes(), [["omarchy-pkg-add", "moonlight-qt"]])
        self.assertEqual(self.world.captured, [])

    def test_after_answering_that_it_only_lends_nothing_is_missing(self):
        self.world.here = {"ssh"}
        self.assertEqual(self.setup_run().prepare(), 0)
        self.assertIn(TEXTS["nothing"][0], self.world.said)
        self.assertEqual(self.missing(), [])


class ChooseTest(Case):
    def test_another_computer_can_be_typed_although_one_is_chosen(self):
        self.choose()
        (self.directory / "ssh_config").unlink()
        self.world.typed = ["tower"]
        self.assertEqual(self.setup_run().prepare(choose=True), 0)
        self.assertEqual(Borrower(self.store).host, "tower")

    def test_it_asks_on_a_computer_that_lends(self):
        with self.store.update(LENDING) as lending:
            lending["Panel"] = {"lent": True}
        self.world.typed = ["desk"]
        self.assertEqual(self.setup_run().prepare(choose=True), 0)
        self.assertEqual(Borrower(self.store).host, "desk")

    def test_enter_keeps_the_chosen_computer(self):
        self.choose()
        self.world.typed = [""]
        self.assertEqual(self.setup_run().prepare(choose=True), 0)
        self.assertEqual(Borrower(self.store).host, "desk")
        self.assertIn(TEXTS["ask_other_host"][0].format("desk"), self.world.said)

    def test_a_destination_ssh_would_take_for_an_option_is_refused(self):
        self.world.typed = ["-oProxyCommand=x", "desk"]
        self.assertEqual(self.setup_run().prepare(choose=True), 0)
        self.assertIn(TEXTS["bad_host"][0], self.world.said)
        self.assertEqual(Borrower(self.store).host, "desk")

    def test_the_computer_is_not_changed_while_connected(self):
        self.choose()
        self.store.save(CONNECTION, {"key": "0123456789abcdef", "phase": "active"})
        alive = self.store.hold("0123456789abcdef")
        self.addCleanup(os.close, alive)
        self.world.typed = ["tower"]
        self.assertEqual(self.setup_run().prepare(choose=True), 1)
        self.assertEqual(Borrower(self.store).host, "desk")
        self.assertEqual(self.changes(), [])

    def failed_connection(self, **record):
        self.choose()
        record = {"key": "0123456789abcdef", "host": "desk", "phase": "idle", **record}
        self.store.save(CONNECTION, {**record, "error": error_of("unreachable")})

    def test_the_error_about_the_earlier_computer_goes_with_it(self):
        self.failed_connection()
        self.world.typed = ["tower"]

        self.assertEqual(self.setup_run().prepare(choose=True), 0)

        self.assertEqual(self.store.load(CONNECTION), {})

    def test_the_error_stays_with_the_computer_that_is_kept(self):
        self.failed_connection()
        self.world.typed = [""]

        self.setup_run().prepare(choose=True)

        self.assertEqual(self.store.load(CONNECTION)["error"], error_of("unreachable"))

    def test_a_connection_that_died_does_not_keep_the_computer(self):
        self.failed_connection(phase="active")
        self.world.typed = ["tower"]

        self.assertEqual(self.setup_run().prepare(choose=True), 0)

        self.assertEqual(Borrower(self.store).host, "tower")

    def test_the_command_line(self):
        with mock.patch.object(setup, "Setup") as made:
            for argv in ([], ["choose"], ["remove"], ["remove", "--confirmed"]):
                setup.main(argv)
        self.assertEqual(made.return_value.mock_calls, [
            mock.call.prepare(choose=False), mock.call.prepare(choose=True),
            mock.call.remove(confirmed=False), mock.call.remove(confirmed=True),
        ])


class MissingTest(Case):
    def test_depends_on_what_the_computer_does(self):
        self.world.here = set()
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.missing(lending=True), ["moonlight"])
        self.choose()
        self.assertEqual(
            self.missing(lending=True), ["sunshine", "moonlight", "plugin", "ssh"]
        )

    def test_no_firewall_to_report_when_ufw_is_off(self):
        self.choose()
        self.world.here.add("sunshine")
        Borrower(self.store).save_offer("desk", offer())
        self.assertEqual(self.missing(), ["firewall"])
        self.ufw_conf.write_text("ENABLED=no\n")
        self.assertEqual(self.missing(), [])


class RemoveTest(Case):
    def prepared(self):
        self.choose()
        self.setup_run().prepare()
        del self.world.ran[:], self.world.asked[:]

    def test_undoes_what_prepare_did(self):
        self.prepared()
        self.assertEqual(self.setup_run().remove(), 0)
        self.assertEqual(self.world.ufw, [])
        self.assertFalse(self.store.directory.exists())
        self.assertNotIn("sunshine", self.world.here)
        self.assertEqual(self.world.there, {"omarchy"})

    def test_what_was_there_before_is_not_offered(self):
        self.world.here |= {"sunshine"}
        self.world.there |= {"moonlight"}
        self.prepared()
        self.setup_run().remove()
        self.assertIn("sunshine", self.world.here)
        self.assertIn("moonlight", self.world.there)
        self.assertFalse(any("pkg-drop" in " ".join(argv) for argv in self.changes()))

    def test_not_confirming_keeps_everything(self):
        self.prepared()
        self.world.answers = [False]
        self.setup_run().remove()
        self.assertEqual(self.changes(), [])
        self.assertEqual(len(self.world.ufw), 12)
        self.assertTrue(self.store.directory.exists())

    def test_packages_are_asked_about_separately(self):
        self.prepared()
        self.world.answers = [True, False, False, False]
        self.setup_run().remove()
        self.assertIn("sunshine", self.world.here)
        self.assertEqual(self.world.there, {"omarchy", "moonlight", "plugin"})
        self.assertEqual(self.world.ufw, [])

    def test_the_record_is_kept_when_a_rule_cannot_be_removed(self):
        self.prepared()
        self.world.fail = {"sudo"}
        self.assertEqual(self.setup_run().remove(), 1)
        self.assertEqual(len(self.record()["rules"]), 12)

    def in_use(self):
        self.prepared()
        self.store.save(
            CONNECTION, {"key": "0123456789abcdef", "host": "desk", "phase": "active"}
        )
        self.world.holders = {"0123456789abcdef": "laptop"}
        del self.world.captured[:], self.world.said[:]

    def stopped(self):
        stop = ["systemctl", "--user", "stop", "extend-display-use-0123456789abcdef.service"]
        return stop in self.world.captured

    def test_saying_no_leaves_every_connection_alone(self):
        self.in_use()
        self.world.answers = [False]
        self.setup_run().remove()
        self.assertFalse(self.stopped())
        self.assertEqual(self.world.touched, [])
        said = "\n".join(self.world.said)
        self.assertIn(TEXTS["remove_cuts_own"][0].format("desk"), said)
        self.assertIn(TEXTS["remove_cuts_holder"][0].format("laptop"), said)

    def test_saying_yes_cuts_what_is_in_use(self):
        self.in_use()
        self.assertEqual(self.setup_run().remove(), 0)
        self.assertTrue(self.stopped())
        self.assertEqual(self.world.touched, ["reconcile", "reclaim 0123456789abcdef"])

    def test_what_was_installed_while_disconnecting_is_removed_too(self):
        self.in_use()

        def installed_meanwhile():
            with self.store.update(SETUP) as record:
                record["packages"] = ["sunshine", "moonlight-qt"]

        self.world.on_reconcile = installed_meanwhile
        self.world.here |= {"sunshine", "moonlight"}

        self.setup_run().remove()

        self.assertNotIn("moonlight", self.world.here)

    def test_the_other_computer_is_asked_once(self):
        self.prepared()
        self.setup_run().remove()
        self.assertIn(
            "extend-display-setup remove --confirmed",
            " ".join(argv[-1] for argv in self.changes()),
        )
        asked = [q for q in self.world.asked if "plugin" in q]
        self.assertEqual(len(asked), 1)

    def test_an_already_confirmed_removal_does_not_ask_again(self):
        self.world.here.add("sunshine")
        self.world.there |= {"plugin", "moonlight"}
        self.prepared()
        self.assertEqual(self.setup_run().remove(confirmed=True), 0)
        self.assertEqual(self.world.asked, [])
        self.assertFalse(self.store.directory.exists())

    def test_the_plugin_stays_there_if_its_cleanup_does_not_finish(self):
        self.prepared()
        self.world.fail = {"clean"}
        del self.world.said[:]
        self.setup_run().remove()
        self.assertIn("plugin", self.world.there)
        said = "\n".join(self.world.said)
        self.assertIn(TEXTS["peer_unclean"][0].format("desk", setup.CLEAN_THERE), said)
        self.assertIn(TEXTS["peer_remains"][0].format("desk", setup.PLUGIN_ID), said)

    def test_nothing_to_remove(self):
        self.assertEqual(self.setup_run().remove(), 0)
        self.assertEqual(self.world.asked, [])


if __name__ == "__main__":
    unittest.main()
