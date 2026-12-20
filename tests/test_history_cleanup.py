import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from history_cleanup import (snapshot, read_archive, check_sources, cleanup_page,
                             ConditionalDelete, eligible, canonical, MIN_TIMESTAMP)
from src.storage import open_archive, bind_source, save_batch

SOURCE = 'example-default-rtdb.firebaseio.com/02_history'
CUTOFF = 1700000000000


def key(n):
    return '-' + str(n).zfill(19)


def reading(ts=CUTOFF-2000, **extra):
    return dict(timestamp=ts, status=True, temperature=27.3, humidity=54.1, **extra)


class Query:
    def __init__(self, rows):
        self.rows = rows
    def order_by_child(self, field):
        assert field == 'timestamp'
        return self
    def start_at(self, value):
        self.lower = value
        return self
    def end_at(self, value):
        self.upper = value
        return self
    def limit_to_first(self, value):
        self.limit = value
        return self
    def get(self):
        return dict(list(self.rows.items())[:self.limit])  # intentionally untrusted query result


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.primary = Path(tmp.name)/'primary.sqlite3'
        self.secondary = Path(tmp.name)/'secondary.sqlite3'
        self.rows = {key(1): reading(), key(2): reading(CUTOFF+1),
                     key(3): reading(), key(4): reading(), '_placeholder': True,
                     key(5): reading('1700000000000')}
        with open_archive(self.primary) as conn:
            bind_source(conn, SOURCE)
            save_batch(conn, [(key(1), self.rows[key(1)]), (key(2), self.rows[key(2)]),
                             (key(4), self.rows[key(4)])])
        snapshot(self.primary, self.secondary)
        with open_archive(self.primary) as conn:
            save_batch(conn, [(key(3), self.rows[key(3)]), (key(4), reading(new=True))])

    def page(self, delete=None):
        with read_archive(self.primary) as p, read_archive(self.secondary) as s:
            check_sources(p,s,SOURCE)
            return cleanup_page(Query(self.rows),p,s,CUTOFF,100,delete)

    def test_preview_no_delete(self):
        result = self.page()
        self.assertEqual(result['eligible'],1)
        self.assertEqual(result['deleted'],0)
        self.assertEqual(result['skipped'],5)

    def test_only_verified_old_record(self):
        delete = Mock(return_value=True)
        result = self.page(delete)
        delete.assert_called_once_with(key(1),canonical(self.rows[key(1)]),CUTOFF)
        self.assertEqual(result['deleted'],1)

    def test_conflict_counted_not_deleted(self):
        result = self.page(Mock(return_value=False))
        self.assertEqual(result['changed'],1)
        self.assertEqual(result['deleted'],0)

    def test_source_mismatch(self):
        with read_archive(self.primary) as p, read_archive(self.secondary) as s:
            with self.assertRaises(ValueError):
                check_sources(p,s,'another.firebaseio.com/02_history')

    def test_snapshot_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            snapshot(self.primary,self.secondary)
        with self.assertRaises(ValueError):
            snapshot(self.primary,self.primary)

    def test_bad_timestamp_and_key(self):
        for k,v in [(key(1),reading(True)),(key(1),reading(1700000000)),
                    (key(1),reading(float('nan'))),(key(1),reading(CUTOFF+1)),
                    ('../bad',reading()),(key(1),reading(MIN_TIMESTAMP-1))]:
            self.assertFalse(eligible(k,v,CUTOFF))

    def test_missing_archive_not_created(self):
        missing = self.primary.with_name('missing.sqlite3')
        with self.assertRaises(FileNotFoundError):
            with read_archive(missing):
                pass
        self.assertFalse(missing.exists())


class ConditionalTests(unittest.TestCase):
    def setup_session(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = reading()
        session.get.return_value.headers = {'ETag':'"abc"'}
        session.delete.return_value.status_code = 200
        session.delete.return_value.json.return_value = None
        return session, ConditionalDelete(session,SOURCE)

    def test_conditional_delete_success(self):
        s,delete = self.setup_session()
        self.assertTrue(delete(key(1),canonical(reading()),CUTOFF))
        s.delete.assert_called_once_with('https://'+SOURCE+'/'+key(1)+'.json',
                headers={'if-match':'"abc"'}, timeout=30, allow_redirects=False)

    def test_changed_before_delete(self):
        s,delete = self.setup_session()
        s.get.return_value.json.return_value = reading(new=True)
        self.assertFalse(delete(key(1),canonical(reading()),CUTOFF))
        s.delete.assert_not_called()

    def test_etag_conflict(self):
        s,delete = self.setup_session()
        s.delete.return_value.status_code = 412
        self.assertFalse(delete(key(1),canonical(reading()),CUTOFF))

    def test_missing_etag_stops(self):
        s,delete = self.setup_session()
        s.get.return_value.headers = {}
        with self.assertRaises(RuntimeError):
            delete(key(1),canonical(reading()),CUTOFF)
        s.delete.assert_not_called()

    def test_bad_path_rejected(self):
        s,delete = self.setup_session()
        with self.assertRaises(ValueError):
            delete('../bad',canonical(reading()),CUTOFF)
        s.get.assert_not_called()
        with self.assertRaises(ValueError):
            ConditionalDelete(s,'example.firebaseio.com/01_live_sensor')

    def test_network_failure_no_unconditional_retry(self):
        s,delete = self.setup_session()
        s.delete.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            delete(key(1),canonical(reading()),CUTOFF)
        self.assertEqual(s.delete.call_count,1)


if __name__ == '__main__':
    unittest.main()
