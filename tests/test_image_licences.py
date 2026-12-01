"""The server image's licence check (packaging/docker/check_licences.py) finds each Python package's licence text:
where its metadata names it (PEP 639's .dist-info/licenses/, or beside METADATA), and where older metadata names none
(Metadata-Version 2.1, as asn1crypto's, which a PostgreSQL driver needs) the file of a licence's usual name beside
METADATA. On made-up packages in a made-up site folder."""

import importlib.metadata
import importlib.util
import os
import shutil
import tempfile
import unittest

# The repository's top folder (this file is in tests/).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The check is no module of the package: it is loaded from its file, as the image runs it.
_SPEC = importlib.util.spec_from_file_location("check_licences",
                                               os.path.join(ROOT, "packaging", "docker", "check_licences.py"))
check_licences = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check_licences)


def write(path, text):
    """A text file, with its folders."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def package(site, name, version, metadata, files):
    """A made-up installed package: its .dist-info with METADATA (its whole text given), the files given (path inside
    the .dist-info -> text), and a RECORD that lists them with its module."""
    module = name.replace("-", "_")
    info = os.path.join(site, "%s-%s.dist-info" % (module, version))
    write(os.path.join(info, "METADATA"), metadata)
    for rel, text in files.items():
        write(os.path.join(info, rel), text)
    write(os.path.join(site, module, "__init__.py"), "")
    # RECORD's lines name files by '/' on every system, from the site folder.
    record = ["%s/__init__.py,," % module, "%s/METADATA,," % os.path.basename(info)]
    record += ["%s/%s,," % (os.path.basename(info), rel) for rel in files]
    write(os.path.join(info, "RECORD"), "\n".join(record) + "\n")


class ImageLicencesTest(unittest.TestCase):

    def setUp(self):
        self.site = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.site)

    def found(self, name):
        """The licence files the check finds for the made-up package `name`: their names inside its .dist-info."""
        dist = next(d for d in importlib.metadata.distributions(path=[self.site]) if d.metadata["Name"] == name)
        info = os.path.join(self.site, "%s-%s.dist-info" % (name.replace("-", "_"), dist.version))
        # Each as a path inside the .dist-info folder, by '/' (as RECORD says it), whatever the system's separator.
        return [os.path.relpath(path, info).replace(os.sep, "/") for path in check_licences.licence_paths(dist)]

    def test_a_package_whose_metadata_names_no_licence_file_has_the_one_beside_its_metadata(self):
        # Older metadata (asn1crypto 1.5.1's): a License field, no License-File, its LICENSE beside METADATA.
        package(self.site, "made-old", "1.5.1", "Metadata-Version: 2.1\nName: made-old\nVersion: 1.5.1\nLicense: MIT\n",
                {"LICENSE": "Made-up MIT text\n", "top_level.txt": "made_old\n"})
        self.assertEqual(self.found("made-old"), ["LICENSE"])

    def test_the_files_the_metadata_names_are_the_ones_found(self):
        # PEP 639: License-File names them, in .dist-info/licenses/; a file of a licence's name it does not name is not
        # taken in their place.
        package(self.site, "made-new", "2.0", "Metadata-Version: 2.4\nName: made-new\nVersion: 2.0\n"
                "License-Expression: MIT\nLicense-File: LICENSE.txt\n",
                {"licenses/LICENSE.txt": "Made-up MIT text\n", "COPYING": "Not named\n"})
        self.assertEqual(self.found("made-new"), ["licenses/LICENSE.txt"])

    def test_a_package_without_a_licence_file_is_named_missing(self):
        # No License-File and no file of a licence's name: nothing found, and the check names the part missing.
        package(self.site, "made-bare", "3.0", "Metadata-Version: 2.1\nName: made-bare\nVersion: 3.0\nLicense: MIT\n",
                {"top_level.txt": "made_bare\n"})
        self.assertEqual(self.found("made-bare"), [])


if __name__ == "__main__":
    unittest.main()
