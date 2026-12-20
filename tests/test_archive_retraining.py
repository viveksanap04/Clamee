import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
from src.archive_retraining import (HISTORICAL_END, NotReady, read_fresh_archive,
                                    prepare, run_training, previous_evaluation)
from src.storage import open_archive, bind_source, save_batch

SOURCE = 'test.example/02_history'
START = pd.Timestamp('2026-12-17T00:00:00Z')


def items(start, n, offset=0):
    for i in range(n):
        t = start + pd.Timedelta(seconds=i*2)
        yield f'id{offset+i:08}', dict(timestamp=int(t.timestamp()*1000),
                temperature=25 + .2*np.sin((i+offset)/75),
                humidity=55 + .5*np.cos((i+offset)/100), status=True)


class RetrainingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.archive = Path(self.temp.name)/'archive.sqlite3'
        self.out = Path(self.temp.name)/'runs'

    def save(self, records):
        with open_archive(self.archive) as conn:
            bind_source(conn, SOURCE)
            save_batch(conn, list(records))

    def test_missing_archive_does_not_create_file(self):
        with self.assertRaises(NotReady):
            read_fresh_archive(self.archive, START)
        self.assertFalse(self.archive.exists())

    def test_old_future_invalid_records_excluded(self):
        self.save([('old', dict(timestamp=int(HISTORICAL_END.timestamp()*1000),temperature=25,humidity=55,status=True)),
                   ('future', dict(timestamp=int((START+pd.Timedelta(hours=2)).timestamp()*1000),temperature=25,humidity=55,status=True)),
                   ('bad', {'timestamp': 'invalid'}),
                   ('failed', dict(timestamp=int(START.timestamp()*1000),temperature=25,humidity=55,status=False)),
                   *items(START, 10)])
        clean, source, counts = read_fresh_archive(self.archive, START+pd.Timedelta(hours=1))
        self.assertEqual(source, SOURCE)
        self.assertEqual(len(clean), 10)
        self.assertEqual(counts['outside_window'], 2)
        self.assertEqual(counts['invalid_payload'], 1)
        self.assertEqual(counts['rejected_by_cleaning'], 1)

    def test_small_archive_skips_without_artifacts(self):
        self.save(items(START, 30))
        with self.assertRaises(NotReady):
            run_training(self.archive, self.out, START+pd.Timedelta(hours=1))
        self.assertFalse(self.out.exists())

    def test_split_order(self):
        self.save(items(START, 14400))
        clean, _, _ = read_fresh_archive(self.archive, START+pd.Timedelta(hours=9))
        matches, ranges, _ = prepare(clean)
        self.assertLess(ranges['train']['end_utc'], ranges['validation']['start_utc'])
        self.assertLess(ranges['validation']['end_utc'], ranges['test']['start_utc'])
        self.assertGreaterEqual(len(matches['test'][2]), 50)

    def test_end_to_end_and_nonoverlapping_test(self):
        self.save(items(START, 14400))
        now=START+pd.Timedelta(hours=9)
        folder, report, policy=run_training(self.archive,self.out,now)
        self.assertEqual(len(list(folder.glob('*.joblib'))),6)
        self.assertEqual(len(policy['rules']),6)
        self.assertEqual(policy['selection_split'],'validation')
        self.assertEqual(report['deployment_status'],'offline_only')
        self.assertTrue((folder/'comparison_56_seconds.csv').is_file())
        self.assertEqual(previous_evaluation(self.out,SOURCE),pd.Timestamp(report['evaluated_through_utc']))
        with self.assertRaises(NotReady):
            run_training(self.archive,self.out,now)
        self.save(items(START+pd.Timedelta(hours=8),3600,14400))
        _, report2, _=run_training(self.archive,self.out,START+pd.Timedelta(hours=11))
        self.assertGreater(pd.Timestamp(report2['splits']['test']['start_utc']),pd.Timestamp(report['evaluated_through_utc']))
        self.assertEqual(len(list(self.out.glob('run_*'))),2)
        with closing(sqlite3.connect(self.archive)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM records').fetchone()[0],18000)

    def test_wrong_archive_source_rejected(self):
        with open_archive(self.archive) as conn:
            bind_source(conn,'test.example/other')
        with self.assertRaises(ValueError):
            read_fresh_archive(self.archive,START)


if __name__=='__main__':
    unittest.main()
