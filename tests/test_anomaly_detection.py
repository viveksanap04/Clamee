import unittest
import numpy as np
import pandas as pd
from src.anomaly_detection import calibrate, change_samples, inspect_cache

NOW = 1797587425000
POLICY = {'rules': {str(s): {'thresholds': {'temperature': 0.5,'humidity': 2.0}} for s in (2,4,8)}}


def payload(temps=(28.,28.1), hums=(60.,60.1), gap=2, status=True):
    return {'version':1,'fetched_ms':NOW-1000,'records':[
        {'record_id':str(i),'timestamp':NOW-1000-(len(temps)-1-i)*gap*1000,'temperature':t,
         'humidity':hums[i], 'status': status if i==len(temps)-1 else True}
        for i,t in enumerate(temps)]}


class AnomalyTests(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(inspect_cache(payload(), POLICY, NOW)['status'],'No flags in recent window')
    def test_abrupt_change(self):
        r=inspect_cache(payload((28.,32.)), POLICY, NOW)
        self.assertEqual(r['flags'][0]['kind'],'UNUSUAL_CHANGE')
    def test_failed_status(self):
        r=inspect_cache(payload(status=False), POLICY, NOW)
        self.assertEqual(r['flags'][0]['kind'],'SENSOR_STATUS_FAILED')
    def test_stale(self):
        p=payload(); p['fetched_ms']=NOW-16000
        self.assertEqual(inspect_cache(p,POLICY,NOW)['status'],'Cache stale or invalid')
    def test_gap(self):
        r=inspect_cache(payload(gap=14),POLICY,NOW)
        self.assertIn('READING_GAP',[x['kind'] for x in r['flags']])
    def test_no_imputation(self):
        grid=pd.DataFrame(dict(temperature=[1.,2.,2.,4.],humidity=[50.,51.,51.,53.],observed=[True,True,False,True]))
        self.assertEqual(len(change_samples(grid,4)),0)
    def test_training_only(self):
        n=150
        g=pd.DataFrame(dict(temperature=np.arange(n)*.1,humidity=np.arange(n)*.1,observed=True))
        huge=g.copy(); huge[['temperature','humidity']]*=100
        result=calibrate(dict(train=g,validation=huge,test=huge))
        self.assertAlmostEqual(result['rules']['2']['thresholds']['temperature'],.1)
        self.assertEqual(result['evaluation']['2']['test']['flagged_pct'],100.)

if __name__=='__main__':
    unittest.main()
