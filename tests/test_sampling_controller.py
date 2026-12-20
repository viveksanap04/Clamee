import unittest
import numpy as np
import pandas as pd
from sampling_controller import command, recommendation

class SamplingControllerTests(unittest.TestCase):
    def setUp(self):
        self.now = pd.Timestamp('2026-12-17T06:00:00Z')
        stamps = pd.date_range(end=self.now, periods=8, freq='2s')
        self.raw = pd.DataFrame({'record_id': [str(i) for i in range(8)],
            'timestamp': stamps.as_unit('ms').asi8, 'temperature': 27.,
            'humidity': 54., 'status': True})
        q = np.zeros((3,3,3)); q[:,:,2] = 1
        self.policy = {'intervals_seconds': [2,4,8], 'actions': ['faster','same','slower'], 'q_table': q.tolist()}
    def test_lease_payload(self):
        self.assertEqual(command(4, 1000), {'interval_ms':4000,'expires_ms':61000})
        for invalid in (0, 3, 16, True):
            with self.assertRaises(ValueError): command(invalid, 1000)
    def test_recommend(self):
        self.assertEqual(recommendation(self.raw,self.policy,self.now),(2,4))
    def test_stale(self):
        self.assertEqual(recommendation(self.raw,self.policy,self.now+pd.Timedelta(seconds=30)),(None,None))
    def test_latest_failed(self):
        self.raw.loc[7,'status']=False
        self.assertEqual(recommendation(self.raw,self.policy,self.now),(None,None))
    def test_mixed(self):
        self.raw.loc[7,'timestamp'] += 2000
        self.assertEqual(recommendation(self.raw,self.policy,self.now+pd.Timedelta(seconds=2)),(None,None))

if __name__ == '__main__': unittest.main()
