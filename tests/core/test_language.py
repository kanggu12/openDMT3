"""The language a person's first words are in outside the launcher and the site (opendmt3/core/language.py): Korean
when the system is shown in Korean, else English, read as programs read it, and a text's Korean by its English."""

import os
import sys
import unittest
from unittest import mock

from opendmt3.core import language


def korean_system():
    """The system shown in Korean, as language.terminal() reads it on the system the tests run on (a context
    manager): Windows' first display language there, where the locale's variables are never read; elsewhere the
    locale's LANG, the variables read before it emptied (an empty one counts as not set, so a tester's own LC_ALL
    never decides)."""
    if sys.platform == "win32":
        return mock.patch.object(language, "windows_display_language", return_value="ko-KR")
    return mock.patch.dict(os.environ, {"LANGUAGE": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": "ko_KR.UTF-8"})


class TerminalLanguageTest(unittest.TestCase):

    def test_the_locale_in_the_order_programs_read_it(self):
        for environ, said in (
                # Nothing set, C, POSIX: English.
                ({}, "en"), ({"LANG": "C"}, "en"), ({"LANG": "C.UTF-8"}, "en"), ({"LC_ALL": "POSIX"}, "en"),
                # Korean by LANG, in any of its forms.
                ({"LANG": "ko_KR.UTF-8"}, "ko"), ({"LANG": "ko_KR.eucKR"}, "ko"), ({"LANG": "ko"}, "ko"),
                ({"LANG": "ko-KR"}, "ko"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "ja_JP.UTF-8"}, "en"),
                # LC_ALL before LANG, LC_MESSAGES between them.
                ({"LC_ALL": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}, "en"),
                ({"LC_ALL": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko"),
                ({"LC_MESSAGES": "ko_KR.UTF-8", "LANG": "en_US.UTF-8"}, "ko"),
                # LANGUAGE's first language first of all; one set empty counts as not set.
                ({"LANGUAGE": "ko:en", "LANG": "en_US.UTF-8"}, "ko"),
                ({"LANGUAGE": "en:ko", "LANG": "ko_KR.UTF-8"}, "en"),
                ({"LANGUAGE": "", "LANG": "ko_KR.UTF-8"}, "ko")):
            self.assertEqual(language.terminal(environ, platform="linux"), said, environ)

    def test_windows_first_display_language(self):
        # On Windows the user's first display language, never the environment's locale.
        for shown, said in (("ko-KR", "ko"), ("ko", "ko"), ("en-US", "en"), ("ja-JP", "en")):
            with mock.patch.object(language, "windows_display_language", return_value=shown):
                self.assertEqual(language.terminal({"LANG": "en_US.UTF-8"}, platform="win32"), said, shown)
        # No answer from Windows: English.
        with mock.patch.object(language, "windows_display_language", side_effect=OSError):
            self.assertEqual(language.terminal({}, platform="win32"), "en")

    def test_the_tests_korean_system_is_korean_here(self):
        # The command tests' Korean (korean_system) as terminal() reads it on this very system, whatever it is.
        with korean_system():
            self.assertEqual(language.terminal(), "ko")

    def test_a_text_s_korean_by_its_english(self):
        words = language.Words({"Next:": "다음 할 일:"}, "ko")
        self.assertEqual(words("Next:"), "다음 할 일:")
        # A text the table has no Korean for stays English, never a key in its place.
        self.assertEqual(words("Players"), "Players")
        self.assertEqual(language.Words({"Next:": "다음 할 일:"}, "en")("Next:"), "Next:")
