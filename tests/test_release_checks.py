import sqlite3
import tempfile
import unittest
from pathlib import Path
from release_checks import cadence_result, restore, private_path


class ReleaseChecks(unittest.TestCase):
    def test_cadence(self):
        for n in (2,4,8):
            ts=[100000+i*n*1000 for i in range(5)]
            self.assertTrue(cadence_result(ts,n,ts[-1]+1000)["pass"])
        self.assertFalse(cadence_result([1,2001,4001,6001,8001],4,9001)["pass"])
        self.assertFalse(cadence_result([1,2001,4001,6001,8001],2,99001)["pass"])

    def test_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b=Path(tmp)/"backup.sqlite3",Path(tmp)/"restore.sqlite3"
            c=sqlite3.connect(a)
            c.executescript("CREATE TABLE records(record_id,payload,archived_utc); CREATE TABLE metadata(name,value); INSERT INTO records VALUES('a','{}','now'); INSERT INTO metadata VALUES('source','test');")
            c.commit(); c.close()
            self.assertTrue(restore(a,b))
            with self.assertRaises(FileExistsError):
                restore(a,b)

    def test_private_paths(self):
        for path in (".env","src/secrets.h","dataset/archive/a.sqlite3","dataset/my.csv","reference/old.zip","outputs/log.txt"):
            self.assertTrue(private_path(path))
        for path in (".env.example","README.md","tests/test_release_checks.py","models/.gitkeep"):
            self.assertFalse(private_path(path))


if __name__=="__main__":
    unittest.main()
