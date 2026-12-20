import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
from src.live_cache import merge_recent, write_cache, read_recent, COLUMNS
from firebase_ingestion import cycle
from run_clamee import services


def frame(ids):
    return pd.DataFrame([[str(i), 68., True, 28., 1000*i] for i in ids], columns=COLUMNS)

class Tests(unittest.TestCase):
    def test_merge_bound_and_dedup(self):
        out = merge_recent(frame(range(180)), frame(range(170, 200)))
        self.assertEqual(len(out), 180)
        self.assertEqual(out.record_id.iloc[0], '20')
        self.assertEqual(out.record_id.iloc[-1], '199')
    def test_incremental_call(self):
        def fetch(**kw):
            self.assertEqual(kw, {'limit': 180, 'since_ms': 2000})
            return frame([2, 3])
        self.assertEqual(len(cycle(fetch, frame([1, 2]))), 3)
    def test_full_refresh(self):
        out = cycle(lambda **kw: frame([3]), frame([1, 2]), full=True)
        self.assertEqual(out.record_id.tolist(), ['3'])
    def test_stale_and_fresh_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'recent.json'
            write_cache(frame([1,2,3]), path, now=100)
            self.assertEqual(read_recent(2, path=path, now=105).record_id.tolist(), ['2','3'])
            with self.assertRaises(RuntimeError):
                read_recent(path=path, now=116)
    def test_default_safe_commands(self):
        args = SimpleNamespace(compare_lstm=False, apply_sampling=False, port=8000, no_archive=False, no_retrain=False)
        commands = services(args)
        self.assertEqual(len(commands), 6)
        self.assertNotIn('--apply', commands['controller'])
        self.assertFalse(any('history_cleanup.py' in v for v in commands.values()))
        self.assertIn('--noreload', commands['dashboard'])
        args.apply_sampling = True
        self.assertIn('--apply', services(args)['controller'])

if __name__ == '__main__':
    unittest.main()
