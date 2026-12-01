"""The language a person's first words from openDMT3 are in, outside the launcher and the site: Korean when the system
is shown in Korean, else English. On Windows, the user's first display language (as the launcher reads it); elsewhere
the terminal's locale, as programs read it (LANGUAGE's first language, else LC_ALL, LC_MESSAGES, then LANG).

Words: a text's Korean by its English, for the terminal's lines of a first run (the server's setup, start and status,
./dmt3 setup's wizard): the English stays in the code as it is (and in every log and script that reads it), and a
table gives each its Korean, in the site's own terms. Plain Python: ./dmt3's wizard loads this file by its path.
"""

import os
import sys


def windows_display_language():
    """The first of the user's display languages as Windows names it ("ko-KR"), or "ko"/"en" from the older call."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    mui_language_name = 0x8
    count, size = wintypes.ULONG(0), wintypes.ULONG(0)
    # Asked twice: first for the size of the list, then for the list itself (names, each ended by a NUL).
    if kernel.GetUserPreferredUILanguages(mui_language_name, ctypes.byref(count), None, ctypes.byref(size)) \
            and size.value:
        names = ctypes.create_unicode_buffer(size.value)
        if kernel.GetUserPreferredUILanguages(mui_language_name, ctypes.byref(count), names, ctypes.byref(size)) \
                and count.value and names.value:
            # The buffer's value stops at the first NUL: the first language alone.
            return names.value
    # Older Windows: the display language as a number, whose low 10 bits name the language (0x12 is Korean).
    return "ko" if kernel.GetUserDefaultUILanguage() & 0x3FF == 0x12 else "en"


def _korean(tag):
    """True when a language tag or a locale names Korean ("ko", "ko-KR", "ko_KR.UTF-8", "ko_KR.eucKR")."""
    return (tag or "").replace("-", "_").split("_")[0].split(".")[0].strip().lower() == "ko"


def terminal(environ=None, platform=None):
    """"ko" when the system is shown in Korean, else "en": on Windows its first display language; elsewhere the
    locale's language by the order programs read it (LANGUAGE's first, LC_ALL, LC_MESSAGES, LANG; the first one set
    decides, and C or POSIX is English)."""
    platform = platform or sys.platform
    if platform == "win32":
        try:
            return "ko" if _korean(windows_display_language()) else "en"
        except (AttributeError, OSError, ValueError):
            # No answer from Windows: English, openDMT3's own first language.
            return "en"
    environ = os.environ if environ is None else environ
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = (environ.get(name) or "").strip()
        if value:
            # LANGUAGE lists languages by preference ("ko:en"): its first decides.
            return "ko" if _korean(value.split(":")[0]) else "en"
    return "en"


class Words:
    """A text's words in a language: its Korean by its English (`korean`, a table) when the language is Korean, else
    the English as it is. Called with the English text (a format, filled by the caller after); .language says which."""

    def __init__(self, korean, language=None):
        self.korean, self.language = korean, language or terminal()

    def __call__(self, english):
        # A text the table has no Korean for stays English: never a key shown in its place.
        return self.korean.get(english, english) if self.language == "ko" else english
