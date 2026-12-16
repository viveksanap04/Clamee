"""Run from root: python -m unittest discover -s tests -v."""
import os
import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler
from src.data import clean_records, regularize
from src.sequences import make_sequences
from src.settings import PAST_WINDOW, FORECAST_WINDOW, STEP_SECONDS
from forecasting import make_forecast
from data_bridge import records_from_payload, dedicated_path
from reinforcement_learning.RL import next_interval, quality, reward

class PersistenceModel:
    def predict(self, x, verbose=0):
        return np.repeat(x[:, -1, 0:1], FORECAST_WINDOW, axis=1)

class Tests(unittest.TestCase):
    def test_data_and_overlap(self):
        sample = pd.DataFrame([
            {"record_id":"a","timestamp":2000,"temperature":30,"humidity":60,"status":True},
            {"record_id":"a","timestamp":2000,"temperature":30,"humidity":60,"status":True},
            {"record_id":"b","timestamp":2000,"temperature":32,"humidity":62,"status":True},
            {"record_id":"c","timestamp":4000,"temperature":None,"humidity":None,"status":False},
            {"record_id":"d","timestamp":8000,"temperature":30,"humidity":61,"status":True}
        ])
        cleaned = clean_records(sample)
        self.assertEqual(len(cleaned),3)
        grid=regularize(cleaned)
        self.assertEqual(grid.iloc[0].temperature,31)
        self.assertFalse(grid.iloc[1].observed)
        self.assertEqual(grid.iloc[1].temperature,31)
        self.assertTrue(np.isnan(grid.iloc[2].temperature))

    def test_sequences_and_inference(self):
        now=pd.Timestamp("2026-12-16T17:00:00Z")
        index=pd.date_range(end=now-pd.Timedelta(seconds=2),periods=100,freq="2s")
        grid=pd.DataFrame({"temperature":np.linspace(20,30,100),"humidity":np.linspace(50,60,100),"observed":True},index=index)
        artifacts={}
        for target in ["temperature","humidity"]:
            scaler=MinMaxScaler().fit(grid[[target]].to_numpy())
            x,y,t=make_sequences(grid,target,scaler,1)
            self.assertEqual(x.shape,(11,PAST_WINDOW,1))
            self.assertEqual(y.shape,(11,FORECAST_WINDOW))
            artifacts[target]=(PersistenceModel(),scaler)
        origin, forecast=make_forecast(grid,artifacts,now)
        self.assertEqual(len(forecast),FORECAST_WINDOW)
        self.assertEqual(forecast[0]["timestamp_ms"],origin+STEP_SECONDS*1000)
        self.assertAlmostEqual(forecast[-1]["temperature"],30,places=4)
        self.assertAlmostEqual(forecast[-1]["humidity"],60,places=4)

    def test_live_cycle_mock(self):
        import forecasting as live
        import data_analytics as analytics
        now = pd.Timestamp.now(tz="UTC").floor("2s")
        times = pd.date_range(end=now-pd.Timedelta(seconds=2), periods=100, freq="2s")
        raw = pd.DataFrame({"record_id":[str(i) for i in range(100)], "timestamp": times.as_unit("ms").asi8,
                            "temperature":30., "humidity":60., "status":True})
        artifacts = {t:(PersistenceModel(),MinMaxScaler().fit(np.array([[0.],[100.]])))
                     for t in ("temperature","humidity")}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with patch.object(live,"fetch_recent",return_value=raw), patch.object(live,"write_forecast") as writer, patch.object(live,"OUTPUTS",folder), patch.object(analytics,"OUTPUTS",folder), patch.object(analytics,"DB",folder/"test.sqlite3"):
                origin, cache=live.run_once(artifacts,None)
                snapshot=json.loads((folder/"latest_forecast.json").read_text())
                self.assertEqual(snapshot["status"],"Forecast ready")
                self.assertTrue(snapshot["forecast"])
                self.assertEqual(len(cache),100)
                writer.assert_called_once()

    def test_payload_and_paths(self):
        df=records_from_payload({"id":{"temperature":30,"humidity":55,"timestamp":1000,"status":True}})
        self.assertEqual(df.record_id.iloc[0],"id")
        with patch.dict(os.environ,{"FIREBASE_HISTORY_PATH":"/02_history","FIREBASE_FORECAST_PATH":"/02_history/forecast"}):
            with self.assertRaises(ValueError):
                dedicated_path("FIREBASE_FORECAST_PATH","/03_forecasts")

    def test_rl_states(self):
        self.assertEqual(next_interval(0,0),0)
        self.assertEqual(next_interval(1,2),2)
        self.assertEqual(quality(np.array([30,50]),np.array([30,50])),2)
        self.assertLess(reward(0,2),0)

if __name__=="__main__":
    unittest.main()
