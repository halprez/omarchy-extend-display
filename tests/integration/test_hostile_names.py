"""Spec scenario "datos hostiles": names travel as text and reach no command."""

from pathlib import Path

from extend_display import protocol

from ..fakes.world import Case

HOSTILE = '<img src=x>"; touch /tmp/x'
HOSTILE_ID = protocol.opaque_id(HOSTILE)


class HostileNamesTest(Case):
    lends = (HOSTILE_ID,)
    lender_desktop = {"wide": HOSTILE}

    def test_a_hostile_monitor_name_is_shown_as_is_and_enters_no_command(self):
        self.laptop.connect(HOSTILE_ID)

        self.assertEqual(self.laptop.phase, "active", self.records.lines)
        self.assertEqual(self.laptop.status()["monitors"][0]["name"], HOSTILE)
        self.laptop.disconnect()
        argvs = [p.argv for p in (*self.world.moonlights, *self.laptop.sunshines)]
        configs = [
            path.read_text()
            for path in Path(self.laptop.store.directory).rglob("*")
            if path.name in ("sunshine.conf", "apps.json")
        ]
        used = f"{argvs}{configs}{self.laptop.desktop.log}"
        self.assertNotIn("img", used)
        self.assertNotIn("touch", used)

    def test_a_hostile_computer_name_is_escaped_in_the_notification(self):
        intruder = self.world.computer(HOSTILE, "192.0.2.9")

        intruder.connect(HOSTILE_ID)

        body = self.world.notifications[0][-1]
        self.assertIn("&lt;img", body)
        self.assertNotIn("<img", body)
        self.assertEqual(self.world.lender.status()["known"][0]["name"], HOSTILE)
