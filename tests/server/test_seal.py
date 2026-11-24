"""Tests for sealed values (services/seal.py): AES-GCM by cryptography under a key made from the server's secret, each
value bound to its place; anything else opens as None.

They need cryptography; without it they are skipped.
"""

import os
import unittest

try:
    from opendmt3.server.services import seal
    LIBS = True
except ImportError:
    LIBS = False


@unittest.skipUnless(LIBS, "needs cryptography")
class SealTest(unittest.TestCase):

    def setUp(self):
        self.sealer = seal.Sealer(os.urandom(32))

    def test_a_value_opens_in_its_own_place_only(self):
        # SIGN-06
        sealed = self.sealer.seal("made-up refresh token", "identity 12 refresh")
        self.assertTrue(sealed.startswith(seal.PREFIX))
        self.assertNotIn("made-up", sealed)
        self.assertEqual(self.sealer.open(sealed, "identity 12 refresh"), "made-up refresh token")
        # Copied to another row or field, it does not open there.
        self.assertIsNone(self.sealer.open(sealed, "identity 13 refresh"))

    def test_another_secret_a_changed_byte_or_no_sealed_value_opens_as_none(self):
        sealed = self.sealer.seal("made-up", "place")
        self.assertIsNone(seal.Sealer(os.urandom(32)).open(sealed, "place"))
        body = sealed[len(seal.PREFIX):]
        changed = seal.PREFIX + body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1]
        for value in (changed, "made-up", None, seal.PREFIX, seal.PREFIX + "!!", sealed[:20]):
            with self.subTest(value=value):
                self.assertIsNone(self.sealer.open(value, "place"))

    def test_each_seal_is_new(self):
        # A nonce of its own each time: the same value sealed twice reads differently.
        self.assertNotEqual(self.sealer.seal("same", "place"), self.sealer.seal("same", "place"))

    def test_a_short_secret_is_refused(self):
        with self.assertRaises(ValueError):
            seal.Sealer(b"short")


if __name__ == "__main__":
    unittest.main()
