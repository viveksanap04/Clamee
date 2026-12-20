import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from system_health import check_all, progress

NOW = 1797500000000

class HealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for sub in ('outputs/ingestion','outputs/adaptive','dataset/archive'):
            (self.root/sub).mkdir(parents=True)
        self.cache = self.root/'outputs/ingestion/recent.json'
        self.snapshot = self.root/'outputs/adaptive/latest_forecast.json'
        self.cache.write_text(json.dumps({'version':1,'fetched_ms':NOW-1000,'records':[
            {'record_id':'id1','timestamp':NOW-3000,'temperature':28.1,'humidity':62,'status':True}]}))
        self.data = {'updated_ms':NOW-1000,'origin_ms':NOW-4000,'status':'Forecast ready',
                     'firebase_writes':False,'observed_interval_seconds':2,'recommended_interval_seconds':4,
                     'forecast':[{'origin_ms':NOW-4000,'target_ms':NOW+4000,'horizon':8,
                         'target':target,'model':'Selected policy','prediction':value}
                         for target,value in [('temperature',28.1),('humidity',62)]]}
        self.snapshot.write_text(json.dumps(self.data))
        with closing(sqlite3.connect(self.root/'dataset/archive/sensor_history.sqlite3')) as db, db:
            db.executescript("CREATE TABLE records(record_id TEXT,payload TEXT,archived_utc TEXT); CREATE TABLE metadata(name TEXT,value TEXT); INSERT INTO records VALUES ('id1','{}','2026-12-17'); INSERT INTO metadata VALUES ('cursor','id1');")
        with closing(sqlite3.connect(self.root/'outputs/adaptive/forecasts.sqlite3')) as db, db:
            db.executescript('CREATE TABLE forecasts(issued_ms INTEGER,target_ms INTEGER,actual REAL); INSERT INTO forecasts VALUES (1,2,28.1);')

    def run_checks(self, now=NOW):
        return check_all(self.root, now=now, http=lambda p: ('PASS', {'http_page_ok':True}))

    def test_all_pass(self):
        self.assertTrue(all(r['status']=='PASS' for r in self.run_checks().values()))

    def test_stale(self):
        out=self.run_checks(NOW+30000)
        self.assertEqual(out['ingestion']['status'],'FAIL')
        self.assertEqual(out['forecasting']['status'],'FAIL')

    def test_invalid_forecast(self):
        self.data['forecast'][1]['prediction']=101
        self.snapshot.write_text(json.dumps(self.data))
        self.assertEqual(self.run_checks()['forecasting']['status'],'FAIL')

    def test_missing_archive_not_created(self):
        p=self.root/'dataset/archive/sensor_history.sqlite3'; p.unlink()
        self.assertEqual(self.run_checks()['archive']['status'],'FAIL')
        self.assertFalse(p.exists())

    def test_no_progress(self):
        out=self.run_checks()
        self.assertEqual(progress(out,out)['ingestion']['status'],'FAIL')
        self.assertEqual(progress(out,out)['archive']['status'],'WARN')

if __name__=='__main__':
    unittest.main()
