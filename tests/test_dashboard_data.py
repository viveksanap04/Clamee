import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location('dashboard_data',Path(__file__).resolve().parents[1]/'weather_station_gui/webapp/dashboard_data.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.now=1800000000000
        self.path=self.root/'outputs/adaptive/latest_forecast.json'
        self.path.parent.mkdir(parents=True)
        self.raw=dict(status='Forecast ready',updated_ms=self.now-1000,actual=[dict(timestamp_ms=self.now-2000,temperature=27.3,humidity=54.1)],forecast=[dict(target_ms=self.now+6000,prediction=27.3,target='temperature',model='Persistence'),dict(target_ms=self.now-1,prediction=27.3,target='temperature',model='Persistence')],observed_interval_seconds=2,recommended_interval_seconds=4,selected_models={'temperature':'Persistence'},metrics=[dict(target='temperature',model='Persistence',seconds_ahead=56,MAE=.03,RMSE=.05,matched=42)])
    def get(self): return module.build_snapshot(self.root,self.now)
    def save(self): self.path.write_text(json.dumps(self.raw))
    def test_missing(self):
        d=self.get();self.assertEqual(d['status'],'No adaptive snapshot');self.assertFalse(d['sensor_fresh']);self.assertEqual(d['archive']['status'],'Archive not created');self.assertFalse((self.root/'dataset').exists())
    def test_fresh_and_filter_elapsed(self):
        self.save();d=self.get();self.assertTrue(d['sensor_fresh']);self.assertEqual(len(d['forecast']),1);self.assertEqual((d['observed_interval_seconds'],d['recommended_interval_seconds']),(2,4));self.assertEqual(d['live_metrics'][0]['matched'],42)
    def test_stale(self):
        self.raw['updated_ms']=self.now-21000;self.save();d=self.get();self.assertFalse(d['sensor_fresh']);self.assertEqual(d['forecast'],[]);self.assertIsNone(d['recommended_interval_seconds']);self.assertEqual(d['selected_models'],{})
    def test_stale_sensor_fresh_process(self):
        self.raw['actual'][0]['timestamp_ms']=self.now-30000;self.save();self.assertFalse(self.get()['sensor_fresh']);self.assertEqual(self.get()['forecast'],[])
    def test_failure_and_csv_fallback(self):
        self.raw['status']='Shadow cycle failed: RuntimeError';self.raw['metrics']=[];self.save();(self.path.parent/'live_metrics.csv').write_text('target,model,seconds_ahead,matched,MAE,RMSE\ntemperature,Persistence,56,12,0.03,0.05\n');d=self.get();self.assertEqual(d['forecast'],[]);self.assertEqual(d['live_metrics'][0]['matched'],12)
    def test_archive(self):
        path=self.root/'dataset/archive/sensor_history.sqlite3';path.parent.mkdir(parents=True);con=sqlite3.connect(path);con.execute('create table records(record_id text primary key,payload text,archived_utc text)');con.execute("insert into records values('id','{}','2026-12-17T00:00:00+00:00')");con.commit();con.close();d=self.get();self.assertEqual(d['archive']['records'],1);self.assertGreater(d['archive']['bytes'],0);self.assertIsNone(d['firebase_count'])
    def test_invalid_values(self):
        self.raw['forecast'][0]['prediction']=float('nan');self.raw['metrics'][0]['RMSE']=float('inf');self.raw['selected_models']={'temperature':'unexpected'};self.save();d=self.get();self.assertEqual(d['forecast'],[]);self.assertEqual(d['live_metrics'],[]);self.assertEqual(d['selected_models'],{});json.dumps(d,allow_nan=False)
    def test_offline(self):
        path=self.root/'outputs/model_selection/comparison_56_seconds.csv';path.parent.mkdir();path.write_text('target,step_seconds,model,seconds_ahead,matched_origins,MAE,RMSE\nhumidity,4,LSTM 4s,56,4959,0.8,1.0\n');self.assertEqual(self.get()['offline_metrics'][0]['matched'],4959)

if __name__=='__main__':unittest.main()
