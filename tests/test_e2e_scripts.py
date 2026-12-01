"""Every shell script parses: the end-to-end scripts, the Helm chart's on a kind cluster, and those that build, package,
release and install what is handed out (native/, packaging/), each read through by the shell its first line names
(sh -n for #!/bin/sh, which takes none of bash's own syntax; bash -n for the rest, and for a script that is only
sourced). One that does not parse never runs, and nothing else says so: tests/e2e/upgrade/run.sh did not, from its first
commit, for an apostrophe in a comment inside the single quotes of the Python it passes to the earlier release's
server; a build or release script that CI never runs would say so only on the release machine, and the one-line
installer on a player's server."""

import glob
import os
import shutil
import subprocess
import unittest

# The repository's top folder (this file is in tests/).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Every shell script of the tree: the tests' own, the Helm chart's on a kind cluster, the native parts' builds and the
# packaging's (the Windows build, the release, the server's one-line install).
SCRIPTS = sorted(path for folder in ("tests", "deploy", "native", "packaging")
                 for path in glob.glob(os.path.join(ROOT, folder, "**", "*.sh"), recursive=True))


def shell_of(path):
    """The shell that reads a script: sh for one whose first line names /bin/sh, bash otherwise (a script sourced by
    another has no first line of its own to name it, and the scripts that source them are bash's)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        first = f.readline()
    named = first[2:].split() if first.startswith("#!") else []
    return "sh" if named[:1] in (["/bin/sh"], ["/usr/bin/sh"]) else "bash"


@unittest.skipUnless(shutil.which("bash") and shutil.which("sh"), "needs bash and sh")
class ScriptsParseTest(unittest.TestCase):
    # Its name is the one docs/test-cases.md points at, from when it read the end-to-end scripts alone.
    def test_every_e2e_script_parses(self):
        # The upgrade's, the expose's, the install's and the Windows package's among them, and those that build and
        # install what is handed out.
        names = [os.path.relpath(path, ROOT) for path in SCRIPTS]
        for name in ("tests/e2e/upgrade/run.sh", "tests/e2e/expose/run.sh", "tests/e2e/install/run.sh",
                     "tests/e2e/windows/server_package.sh", "deploy/kind/up.sh", "native/openal/inside.sh",
                     "packaging/windows/build.sh", "packaging/release.sh", "packaging/server/install.sh"):
            self.assertIn(name, names)
        # The one-line installer is read by sh, as a server runs it.
        self.assertEqual(shell_of(os.path.join(ROOT, "packaging", "server", "install.sh")), "sh")
        for path in SCRIPTS:
            with self.subTest(script=os.path.relpath(path, ROOT)):
                # Read, never run: -n parses the script and stops.
                done = subprocess.run([shell_of(path), "-n", path], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)


class InstallerWindowTest(unittest.TestCase):
    """The Wine tests find the launcher's installer by its title in either language it speaks (installer_window.sh):
    on a Korean Windows, or for a player who picked Korean in the launcher, it is titled "openDMT3 설치", and a test that
    looked for "openDMT3 Setup" alone waited its two minutes and failed."""

    HERE = os.path.join(ROOT, "tests", "e2e", "windows")

    def line(self):
        """SETUP_LINE as installer_window.sh writes it: an extended regular expression, the same in Python's re."""
        import re
        with open(os.path.join(self.HERE, "installer_window.sh"), encoding="utf-8") as f:
            found = re.search(r"^SETUP_LINE='([^']*)'$", f.read(), re.M)
        self.assertIsNotNone(found)
        return re.compile(found.group(1))

    def test_the_installers_window_is_found_under_either_title_and_no_other(self):
        from opendmt3.client import i18n
        line = self.line()
        # Each title the installer can have (its words in English and in Korean), in both forms of the tests' lists
        # of windows: with the window's place after it, and alone at the line's end.
        for title in i18n.TEXT["setup.window"]:
            self.assertTrue(line.search("4194310|%s|Window 4194310   Position: 683,208   Geometry: 552x279 " % title),
                            title)
            self.assertTrue(line.search("4194310|%s" % title), title)
        # Never the launcher's own window, nor a title that only starts the same.
        for other in ("4194311|openDMT3|Window 4194311", "4194311|openDMT3", "4194312|openDMT3 Setup helper|Window",
                      "4194313|openDMT3 설치 중"):
            self.assertIsNone(line.search(other), other)

    def test_no_wine_test_looks_for_the_installer_by_one_title_of_its_own(self):
        import re
        users = []
        for path in sorted(glob.glob(os.path.join(self.HERE, "*.sh"))):
            name = os.path.basename(path)
            if name == "installer_window.sh":
                continue
            with open(path, encoding="utf-8") as f:
                text = f.read()
            # What the script runs, its comments left out.
            code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
            self.assertNotIn("openDMT3 Setup", code, name)
            if re.search(r"\b(SETUP_LINE|setup_shown|setup_keys|setup_size)\b", code):
                # Each that uses the helper's names reads them from it, before its container starts.
                self.assertIn('installer_window.sh"', code, name)
                users.append(name)
        self.assertEqual(users, ["ingame.sh", "install_and_play.sh", "offline_play.sh", "play_a_song.sh",
                                 "remote_play.sh", "repair.sh", "setup_over.sh"])


if __name__ == "__main__":
    unittest.main()
