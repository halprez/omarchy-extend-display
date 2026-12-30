"""Spec scenarios from choosing what to lend to a picture on the lender's screens."""

from extend_display import Rejected

from ..fakes.world import BOTH, TALL_ID, WIDE_ID, Case


class OfferTest(Case):
    lends = ()

    def test_nothing_is_offered_until_a_monitor_is_lent(self):
        self.laptop.commands.server("desk")

        self.assertEqual(self.laptop.status()["monitors"], [])
        self.assertEqual(self.laptop.status()["server"], {"host": "desk", "name": "desk"})
        self.assertIsNone(self.laptop.status()["error"])

    def test_only_the_lent_monitor_is_offered_with_the_lenders_values(self):
        self.world.lend(WIDE_ID, "lent", "yes")
        self.world.lend(WIDE_ID, "resolution", "1600x900")

        self.laptop.commands.server("desk")

        (offered,) = self.laptop.status()["monitors"]
        self.assertEqual(offered["id"], WIDE_ID)
        self.assertEqual(offered["settings"]["resolution"], [1600, 900])


class OneDisplayTest(Case):
    def test_the_monitor_shows_a_new_display_to_the_right_of_the_own_screen(self):
        self.laptop.connect(WIDE_ID, side="right")

        self.assertEqual(self.laptop.status()["state"], "active")
        self.assertEqual(self.laptop.desktop.virtual(), {"EXTD-1": ((1920, 1080), (1920, 0))})
        (window,) = self.world.desk.windows()
        self.assertEqual((window.monitor, window.fullscreen), (1, True))
        self.assertEqual(self.records.lines, [])

    def test_every_sunshine_is_private_and_no_service_of_the_user_is_touched(self):
        self.laptop.connect(WIDE_ID)
        self.assertEqual(self.laptop.phase, "active")

        self.laptop.disconnect()

        self.assertTrue(self.laptop.sunshines)
        units = [
            word.removeprefix("--unit=")
            for argv in self.laptop.ran
            if argv[0] in ("systemd-run", "systemctl")
            for word in argv[1:]
            if word.startswith("--unit=") or word.endswith(".service")
        ]
        self.assertTrue(units)
        for unit in units:
            self.assertTrue(unit.startswith("extend-display-"), unit)
        for process in self.laptop.sunshines:
            self.assertTrue(process.directory.is_relative_to(self.laptop.store.directory))
            self.assertGreaterEqual(process.port, 48089)

    def test_the_shell_restarting_finds_the_connection_still_active(self):
        self.laptop.connect(WIDE_ID)
        fresh = type(self.laptop.commands)(
            self.laptop.store,
            screens=self.laptop.screens,
            lender=self.laptop.commands.lender,
            missing=lambda **_: [],
            card_speed=lambda: 1000,
            ssh_config=self.world.directory / "no-ssh-config",
            clock=self.world.clock,
        )

        self.world.run(30)

        self.assertEqual(fresh.status()["use"]["state"], "active")
        self.assertEqual(len(self.world.streams()), 1)

    def test_a_second_connection_repeats_the_choices_without_a_question(self):
        self.laptop.connect(WIDE_ID, resolution="1600x900", side="left")
        first = self.laptop.desktop.virtual()
        self.laptop.disconnect()
        self.world.person = None

        self.laptop.commands.toggle()
        self.world.run(until=lambda: self.laptop.phase == "active")

        self.assertEqual(len(self.world.asked), 1)
        self.assertEqual(self.laptop.desktop.virtual(), first)


class TwoDisplaysTest(Case):
    lends = BOTH

    def test_each_display_has_the_size_and_rotation_of_its_monitor(self):
        self.laptop.connect(*BOTH)

        sizes = {name: size for name, (size, _) in self.laptop.desktop.virtual().items()}
        self.assertEqual(sizes, {"EXTD-1": (1920, 1080), "EXTD-2": (1080, 1920)})
        streams = {p.port: p.argv[p.argv.index("--resolution") + 1] for p in self.world.streams()}
        self.assertEqual(list(streams.values()), ["1920x1080", "1080x1920"])
        self.assertEqual(sorted(w.monitor for w in self.world.desk.windows()), [1, 2])
        self.assertEqual(self.world.desk.transforms(), [0, 1])
        self.assertEqual(len(self.world.asked), 1)


class SettingsTest(Case):
    def test_the_chosen_resolution_reaches_the_display_and_the_stream(self):
        self.laptop.connect(WIDE_ID, resolution="1600x900")

        self.assertEqual(self.laptop.desktop.virtual()["EXTD-1"][0], (1600, 900))
        (stream,) = self.world.streams()
        self.assertIn("1600x900", stream.argv)

    def test_a_chosen_rotation_turns_the_monitor_only_while_connected(self):
        self.laptop.connect(WIDE_ID, rotation="90")

        self.assertEqual(self.world.desk.transforms(), [1, 1])
        self.assertEqual(self.laptop.desktop.virtual()["EXTD-1"][0], (1080, 1920))
        self.laptop.disconnect()
        self.assert_given_back()


class UprightMonitorTest(Case):
    lends = (TALL_ID,)
    lender_desktop = {"tall_transform": 3}

    def test_a_monitor_mounted_at_270_gets_an_upright_display_and_stays_as_is(self):
        self.laptop.connect(TALL_ID)

        self.assertEqual(self.laptop.desktop.virtual()["EXTD-1"][0], (1080, 1920))
        self.assertEqual(self.world.desk.transforms(), [0, 3])


class LockedSettingsTest(Case):
    def setUp(self):
        super().setUp()
        self.world.lend(WIDE_ID, "allow_changes", "no")
        self.laptop.commands.server("desk")

    def test_the_command_is_refused_and_nothing_is_created(self):
        with self.assertRaises(Rejected) as refused:
            self.laptop.commands.use(WIDE_ID, "resolution", "1280x720")

        self.assertEqual(refused.exception.code, "locked")
        self.assertEqual(self.laptop.desktop.virtual(), {})

    def test_asking_the_lender_without_the_panel_is_refused_and_nothing_is_reserved(self):
        self.world.lender.accept(self.laptop.address, "script")
        unit = self.world.open_session(self.laptop.address)
        head = {"v": 1, "session": "a" * 32}
        choices = [{"monitor": WIDE_ID, "choices": {"resolution": [1280, 720]}}]

        for message in (
            {**head, "type": "hello", "name": "script"},
            {**head, "type": "reserve", "monitors": choices},
        ):
            unit.up.channel.send(message)
        while not unit.ended:
            self.world.run(0.5)

        self.assertEqual([unit.down.read()["type"] for _ in range(2)], ["offer", "error"])
        self.assertEqual(self.world.lender.holders(), {})
        self.assert_given_back()


class NoWindowTest(Case):
    def test_without_moonlight_the_display_is_gone_within_15_seconds(self):
        self.world.moonlight_opens = False
        self.laptop.commands.server("desk")
        self.laptop.use(WIDE_ID)
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.laptop.desktop.virtual())

        waited = self.world.run(until=lambda: self.laptop.phase == "idle")

        self.assertLessEqual(waited, 15)
        self.assertEqual(self.laptop.status()["error"]["code"], "show_timeout")
        self.world.run(2)
        self.assert_given_back()


class PairingTest(Case):
    def connect_until_asked(self):
        self.world.person = None
        self.laptop.commands.server("desk")
        self.laptop.use(WIDE_ID)
        self.laptop.commands.connect()
        self.world.run(until=lambda: self.world.lender.status()["request"])

    def test_the_lender_is_asked_by_name_and_accepting_pairs_without_a_pin(self):
        self.connect_until_asked()
        self.assertEqual(self.world.lender.status()["request"]["name"], "laptop")
        self.assertIn("laptop", self.world.notifications[0][-1])
        self.assertEqual(self.laptop.desktop.virtual(), {})

        self.world.person = True
        self.world.run(until=lambda: self.laptop.phase == "active")

        self.assertEqual([c["name"] for c in self.world.lender.status()["known"]], ["laptop"])

    def test_nobody_answering_cancels_after_60_seconds_with_no_display(self):
        self.connect_until_asked()

        waited = self.world.run(until=lambda: self.laptop.phase == "idle")

        self.assertTrue(55 <= waited <= 61, waited)
        self.assert_nothing_was_created("pair_timeout")

    def test_a_refusal_creates_no_display(self):
        self.connect_until_asked()

        self.world.person = False
        self.world.run(until=lambda: self.laptop.phase == "idle")

        self.assert_nothing_was_created("pair_rejected")

    def assert_nothing_was_created(self, code):
        self.assertEqual(self.laptop.status()["error"]["code"], code)
        self.assertNotIn("create", [entry[0] for entry in self.laptop.desktop.log])
        self.world.run(2)
        self.assertIsNone(self.world.lender.status()["request"])
        self.assertEqual(self.world.lender.status()["known"], [])
        self.assert_given_back()


class RoundedScaleTest(Case):
    def test_the_layout_follows_the_scale_hyprland_applied(self):
        place = self.laptop.desktop.place

        def rounded(name, *, scale, **rule):
            return place(name, scale=1.6 if scale == 1.5 else scale, **rule)

        self.laptop.desktop.place = rounded

        self.laptop.connect(WIDE_ID, scale="1.5", side="left")

        self.assertEqual(self.laptop.desktop.virtual()["EXTD-1"][1], (0, 0))
        # 1920 / 1.6 wide: the own screen starts right where the display ends.
        self.assertEqual(self.laptop.desktop.positions()["eDP-1"], (1200, 0))


class ReconnectTest(Case):
    def test_connecting_again_while_the_earlier_session_finishes(self):
        self.laptop.connect(WIDE_ID, rotation="90")
        (earlier,) = self.world.live_sessions()
        finish = earlier.session.finish
        earlier.session.finish = lambda *args, **kwargs: None  # stuck stopping Moonlight
        self.laptop.commands.disconnect()
        self.world.run(until=lambda: not self.laptop.running())
        self.laptop.commands.connect()
        self.world.run(3)
        self.assertEqual(self.laptop.phase, "reserving")

        earlier.session.finish = finish
        finish()
        self.world.run(until=lambda: self.laptop.phase in ("active", "idle"))

        self.assertEqual(self.laptop.phase, "active", self.laptop.error)


class UnpluggedMonitorTest(Case):
    def test_the_session_ends_and_the_monitor_is_turned_back_when_it_returns(self):
        self.laptop.connect(WIDE_ID, rotation="90")
        gone = self.world.desk.screens.pop(0)

        waited = self.world.run(until=lambda: self.laptop.phase == "idle")

        self.assertLessEqual(waited, 10)
        self.assertEqual(self.laptop.status()["error"]["code"], "monitor_gone")
        self.world.desk.screens.insert(0, gone)
        self.world.lender.status()
        self.world.run(2)
        self.assert_given_back()
