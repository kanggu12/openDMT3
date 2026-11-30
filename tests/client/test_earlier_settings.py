"""The first start after an update: the settings the last release wrote, read by this launcher.

tests/fixtures/launcher_0.4.2 holds the settings file and the sound file as the 0.4.2 release's own code wrote them
(its LauncherState.set_value for every value away from its default, its save, its sound file's sync), with a made-up
folder for the client data. Read here as a player's first start after the update reads them: every value as it was,
nothing put back to its default; and with a motion choice an unreleased build saved for its smooth line, that one read
as off and the rest as they were.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from opendmt3.client import state as st

FIXTURE = os.path.join(os.path.dirname(__file__), "..", "fixtures", "launcher_0.4.2")


class EarlierSettingsTest(unittest.TestCase):
    """The 0.4.2 release's settings in a folder of their own, the launcher's config folder pointed at it."""

    def setUp(self):
        # A copy: loading may take the sound file in, and the fixture stays as the release wrote it.
        self.folder = tempfile.mkdtemp(prefix="odt3-earlier-")
        for name in ("launcher.json", "sound.ini"):
            shutil.copy(os.path.join(FIXTURE, name), self.folder)
        self.env = mock.patch.dict(os.environ, {"OPENDMT3_CONFIG_DIR": self.folder})
        self.env.start()
        with open(os.path.join(FIXTURE, "launcher.json"), encoding="utf-8") as f:
            self.written = json.load(f)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_every_value_the_last_release_saved_is_read_as_it_was(self):
        state = st.LauncherState.load()
        # Each of the release's values as it saved it (all away from their defaults, so a value put back shows).
        for name, value in self.written["values"].items():
            with self.subTest(value=name):
                self.assertEqual(state.values[name], value)
        # The rest of the file as it was (the client data's folder a made-up one).
        self.assertEqual(state.game_folder, "D:\\Games\\Cabinet")
        self.assertEqual(state.picked_language, "ko")
        self.assertIs(state.unlock, False)
        self.assertIs(state.guide_done, True)
        self.assertEqual(state.mode, "offline")
        # The sound file's values, the in-game panel's as well as the launcher's, the same as the settings'.
        for name in ("master_volume", "music_volume", "key_volume", "eq_60", "eq_250", "eq_1k", "eq_4k", "eq_12k"):
            with self.subTest(sound=name):
                self.assertEqual(state.values[name], self.written["values"][name])

    def test_an_unreleased_smooth_line_choice_reads_as_off_and_keeps_the_rest(self):
        # The same file with the motion choice an unreleased build saved for its smooth line (now no choice).
        for retired in ("smooth_line", "smooth"):
            with self.subTest(saved=retired):
                data = dict(self.written, values=dict(self.written["values"], motion_clarity=retired))
                with open(os.path.join(self.folder, "launcher.json"), "w", encoding="utf-8") as f:
                    json.dump(data, f)
                state = st.LauncherState.load()
                self.assertEqual(state.values["motion_clarity"], "off")
                # Nothing else put back to its default by it.
                for name, value in self.written["values"].items():
                    if name != "motion_clarity":
                        self.assertEqual(state.values[name], value, name)


if __name__ == "__main__":
    unittest.main()
