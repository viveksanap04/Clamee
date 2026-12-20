import csv
import json
import tempfile
import unittest
from pathlib import Path

from data_archiver import archive_cycle
from src.storage import open_archive, bind_source, count_records, get_meta, save_batch, export_csv


def key(n):
    return '-' + str(n).zfill(19)


class MockRef:
    def __init__(self, rows):
        self.rows = rows

    def order_by_key(self):
        self.cursor = None
        return self

    def start_at(self, cursor):
        self.cursor = cursor
        return self

    def limit_to_first(self, limit):
        self.limit = limit
        return self

    def get(self):
        keys = [k for k in sorted(self.rows) if self.cursor is None or k >= self.cursor]
        return {k: self.rows[k] for k in keys[:self.limit]}


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite3'
        self.rows = {key(n): {'timestamp': 1700000000000 + n*2000, 'status': True,
                              'temperature': 27.3, 'humidity': 54.1} for n in range(1, 8)}

    def test_resume_and_no_duplicates(self):
        ref = MockRef(self.rows)
        with open_archive(self.path) as conn:
            self.assertEqual(archive_cycle(ref, conn, 3, 1), 3)
        with open_archive(self.path) as conn:
            self.assertEqual(archive_cycle(ref, conn, 3, 10), 4)
            self.assertEqual(archive_cycle(ref, conn, 3, 10), 0)
            self.assertEqual(count_records(conn), 7)
            self.assertEqual(get_meta(conn, 'cursor'), key(7))
        self.assertEqual(len(self.rows), 7)

    def test_late_insert_rescan(self):
        ref = MockRef(self.rows)
        with open_archive(self.path) as conn:
            archive_cycle(ref, conn)
            self.rows[key(0)] = {'status': False, 'timestamp': 1700000000000}
            self.assertEqual(archive_cycle(ref, conn), 0)
            archive_cycle(ref, conn, rescan=True)
            self.assertEqual(count_records(conn), 8)

    def test_invalid_reading_preserved_and_export(self):
        payload = {'status': False, 'timestamp': 1700000000000, 'temperature': None}
        with open_archive(self.path) as conn:
            save_batch(conn, [(key(0), payload)])
            out = self.path.with_suffix('.csv')
            export_csv(conn, out)
        with out.open(newline='', encoding='utf-8') as f:
            row = next(csv.DictReader(f))
        self.assertEqual(json.loads(row['raw_json']), payload)
        self.assertEqual(row['status'], 'False')

    def test_failed_batch_leaves_checkpoint(self):
        with open_archive(self.path) as conn:
            save_batch(conn, [(key(1), self.rows[key(1)])])
            with self.assertRaises(ValueError):
                save_batch(conn, [(key(2), self.rows[key(2)]), (key(3), float('nan'))])
            self.assertEqual(count_records(conn), 1)
            self.assertEqual(get_meta(conn, 'cursor'), key(1))

    def test_source_binding(self):
        with open_archive(self.path) as conn:
            bind_source(conn, 'one/02_history')
            with self.assertRaises(ValueError):
                bind_source(conn, 'two/02_history')

    def test_placeholder_does_not_block_future_pushes(self):
        self.rows['_placeholder'] = True
        ref = MockRef(self.rows)
        with open_archive(self.path) as conn:
            archive_cycle(ref, conn, 3, 10)
            self.rows[key(8)] = {'status': True}
            self.assertEqual(archive_cycle(ref, conn, 3, 10), 1)
            self.assertEqual(count_records(conn), 8)

    def test_missing_cursor_on_server(self):
        ref = MockRef(self.rows)
        with open_archive(self.path) as conn:
            archive_cycle(ref, conn, 3, 1)
            del self.rows[key(3)]
            archive_cycle(ref, conn, 3, 10)
            self.assertEqual(count_records(conn), 7)


if __name__ == '__main__':
    unittest.main()
