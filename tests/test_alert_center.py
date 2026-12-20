import json
from pathlib import Path
import tempfile
import unittest

from src.alert_center import cycle, read_dashboard

NOW=1797587425000
class AlertTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/'alerts.sqlite3'
        self.snap=Path(self.temp.name)/'snapshot.json'
    def snapshot(self,now=NOW, flags=None, status='No flags in recent window'):
        self.snap.write_text(json.dumps({'updated_ms':now,'latest_ms':now-1000,'status':status,'flags':flags or []}))
    def test_missing_readonly(self):
        self.assertEqual(read_dashboard(self.db,NOW)['state'],'ALERT_WORKER_UNAVAILABLE')
        self.assertFalse(self.db.exists())
    def test_normal(self):
        self.snapshot(); result=cycle(self.db,self.snap,NOW)
        self.assertEqual(result['new_alerts'],0)
        self.assertEqual(read_dashboard(self.db,NOW)['state'],'MONITORING')
    def test_dedup(self):
        flags=[{'kind':'UNUSUAL_CHANGE','timestamp_ms':NOW-2000,'target':'temperature','change':1.0,'threshold':.1}]
        self.snapshot(flags=flags,status='Review flags')
        self.assertEqual(cycle(self.db,self.snap,NOW)['new_alerts'],1)
        self.assertEqual(cycle(self.db,self.snap,NOW+5000)['new_alerts'],0)
        self.assertEqual(read_dashboard(self.db,NOW+5000)['counts_24h'],{'warning':1})
    def test_recovery(self):
        cycle(self.db,self.snap,NOW)
        cycle(self.db,self.snap,NOW+1000)
        self.snapshot(NOW+2000)
        self.assertEqual(cycle(self.db,self.snap,NOW+2000)['new_alerts'],1)
        self.assertEqual(read_dashboard(self.db,NOW+2000)['counts_24h'],{'critical':1,'info':1})
    def test_stale_worker(self):
        self.snapshot(); cycle(self.db,self.snap,NOW)
        result=read_dashboard(self.db,NOW+26000)
        self.assertEqual(result['state'],'ALERT_WORKER_STALE')
        self.assertIsNone(result['active_flags'])
    def test_stale_detector(self):
        self.snapshot(); cycle(self.db,self.snap,NOW)
        self.assertEqual(cycle(self.db,self.snap,NOW+26000)['state'],'MONITOR_STALE')
        self.assertEqual(cycle(self.db,self.snap,NOW+27000)['new_alerts'],0)
    def test_failed_sensor(self):
        self.snapshot(status='No fresh valid sensor reading')
        self.assertEqual(cycle(self.db,self.snap,NOW)['state'],'SENSOR_UNAVAILABLE')
        self.assertEqual(read_dashboard(self.db,NOW)['counts_24h'],{'critical':1})

if __name__=='__main__':
    unittest.main()
