"""SPLIT-09: what a split's services share in their one data folder. The signing secret is made once whoever starts at
the same moment (the site and the admin service on an empty folder: one secret, or sign-ins made on one fail on the
other); a secret too weak to keep is put over. Each service writes a requests log of its own (two processes never
write and turn over one file)."""

import os
import shutil
import tempfile
import threading
import unittest

from opendmt3.server.services import requestlog
from opendmt3.server.web import session


class SplitFilesTest(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)

    def test_the_signing_secret_is_made_once_whoever_starts_at_the_same_moment(self):
        found, start = [], threading.Barrier(16)

        def one():
            start.wait()
            found.append(session.load_secret(self.data))
        workers = [threading.Thread(target=one) for _ in range(16)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(len(found), 16)
        self.assertEqual(len(set(found)), 1)
        # Nothing left of the others' tries beside it.
        self.assertEqual(sorted(os.listdir(self.data)), [session.SECRET_FILE])
        # A secret too weak to keep is put over, and kept from then on.
        with open(os.path.join(self.data, session.SECRET_FILE), "w") as f:
            f.write("00")
        new = session.load_secret(self.data)
        self.assertGreaterEqual(len(new), session.MIN_SECRET_BYTES)
        self.assertEqual(session.load_secret(self.data), new)

    def test_the_record_of_the_database_in_use_is_written_by_every_service_at_once(self):
        # Each service records the database it serves from at its start, the three at the same moment: none fails,
        # the record is whole, nothing of their tries left beside it.
        from opendmt3.server import switch
        from opendmt3.server.db import config as dbconfig
        config = dbconfig.Config("postgresql", host="db.example", name="odt3", user="odt3")
        failed, start = [], threading.Barrier(12)

        def one():
            start.wait()
            try:
                for _ in range(20):
                    switch.record(self.data, config)
            except OSError as e:
                failed.append(e)
        workers = [threading.Thread(target=one) for _ in range(12)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(failed, [])
        self.assertEqual(switch.in_use(self.data)["kind"], "postgresql")
        self.assertEqual(sorted(os.listdir(self.data)), [switch.IN_USE])

    def test_each_service_writes_a_requests_log_of_its_own(self):
        site = requestlog.RequestLog(self.data, name="requests.site.log", most_bytes=200, files=3)
        admin = requestlog.RequestLog(self.data, name="requests.admin.log", most_bytes=200, files=3)
        for n in range(12):
            site.add("GET", "/rankings?page=%d" % n, 200, 3.0, "198.51.100.7")
            admin.add("GET", "/admin/status", 200, 2.0, "127.0.0.1")
            site.write()
            admin.write()
        names = sorted(os.listdir(os.path.join(self.data, requestlog.FOLDER)))
        # Each its own files, turned over by its own name; none is the one log of a single process.
        self.assertTrue(any(n.startswith("requests.site.log.") for n in names), names)
        self.assertTrue(any(n.startswith("requests.admin.log.") for n in names), names)
        self.assertNotIn(requestlog.NAME, names)
        self.assertTrue(site.paths() and all(os.path.basename(p).startswith("requests.site.log") for p in site.paths()))
        self.assertTrue(admin.paths() and all(os.path.basename(p).startswith("requests.admin.log")
                                              for p in admin.paths()))


if __name__ == "__main__":
    unittest.main()
