import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from src.data import clean_records, regularize
from src.adaptive_sampling import observed_interval, eligible_window
from adaptive_forecasting import forecast, update_ledger, run_once, ms


def fixture(step=2, count=80):
    times = pd.date_range('2026-01-01', periods=count, freq=f'{step}s', tz='UTC')
    raw = pd.DataFrame(dict(record_id=[str(i) for i in range(count)], timestamp=[ms(t) for t in times],
                            temperature=27.3, humidity=54.0, status=True))
    now = times[-1] + pd.Timedelta(seconds=2)
    clean = clean_records(raw)
    return raw, clean, regularize(clean, now=now), now


def policies(model='Persistence'):
    selection = {'rules': [dict(target=t, step_seconds=s, selected_model=model if model=='Persistence' else f'LSTM {s}s')
                           for t in ('temperature','humidity') for s in (2,4,8)]}
    q = np.zeros((3,3,3)); q[:,:,2] = 1
    return selection, dict(q_table=q.tolist(), intervals_seconds=[2,4,8], actions=['faster','same','slower'])


class IdentityScaler:
    def transform(self, x): return x
    def inverse_transform(self, x): return x


class MockModel:
    def __init__(self, value, future): self.value, self.future = value, future
    def predict(self, x, verbose=0): return np.full((1,self.future), self.value)


class Tests(unittest.TestCase):
    def test_recommendation_is_not_actual_interval(self):
        _, clean, grid, now = fixture()
        info, rows = forecast(grid, clean, now, *policies())
        self.assertEqual(info['observed_interval_seconds'],2)
        self.assertEqual(info['recommended_interval_seconds'],4)
        self.assertEqual(info['selected_models']['temperature'],'Persistence')
        self.assertEqual(len(rows),28)

    def test_all_intervals(self):
        for step in (2,4,8):
            _, clean, grid, now = fixture(step)
            self.assertEqual(observed_interval(clean),step)
            self.assertIsNotNone(eligible_window(grid,step))
            info, rows = forecast(grid,clean,now,*policies())
            self.assertEqual(info['observed_interval_seconds'],step)
            self.assertEqual(max(r['horizon'] for r in rows),56)

    def test_selected_lstm_and_fallback(self):
        _,clean,grid,now=fixture(4)
        models={4: {t:(MockModel(v,15),IdentityScaler()) for t,v in [('temperature',27.0),('humidity',55.0)]}}
        info,rows=forecast(grid,clean,now,*policies('LSTM'),models)
        self.assertEqual(info['selected_models']['temperature'],'LSTM 4s')
        self.assertEqual(len(rows),42)
        info,_=forecast(grid,clean,now,*policies('LSTM'))
        self.assertEqual(info['selected_models']['temperature'],'Persistence')

    def test_stale_and_mixed(self):
        _,clean,grid,now=fixture()
        with self.assertRaisesRegex(ValueError,'stale'):
            forecast(grid,clean,now+pd.Timedelta(seconds=60),*policies())
        clean=clean.drop(index=clean.index[-2])
        grid=regularize(clean,now=now)
        info,_=forecast(grid,clean,now,*policies())
        self.assertIsNone(info['observed_interval_seconds'])
        self.assertIsNone(info['recommended_interval_seconds'])

    def test_prospective_ledger(self):
        _,clean,grid,now=fixture()
        _,rows=forecast(grid,clean,now,*policies())
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'test.sqlite3'
            result=update_ledger(db,grid,rows,ms(now))
            self.assertTrue(result.empty)
            stamp=grid.index[-1]+pd.Timedelta(seconds=8)
            actual=pd.DataFrame({'temperature':[27.5],'humidity':[54.5],'observed':[True]},index=[stamp])
            result=update_ledger(db,actual,[],ms(stamp)+2000)
            self.assertEqual(result.matched.sum(),4)
            self.assertAlmostEqual(result.loc[result.target=='humidity','MAE'].iloc[0],.5)
            result=update_ledger(db,actual,rows,ms(stamp)+2000)
            self.assertEqual(result.matched.sum(),4)

    def test_mock_live_cycle(self):
        raw,_,_,now=fixture()
        # shift synthetic data to current time so closed buckets are recent
        offset=ms(pd.Timestamp.now(tz='UTC').floor('2s'))-ms(now)
        raw['timestamp']+=offset
        with tempfile.TemporaryDirectory() as tmp, patch('adaptive_forecasting.fetch_recent',return_value=raw):
            directory=Path(tmp)
            run_once(*policies(),directory=directory)
            import json
            snapshot=json.loads((directory/'latest_forecast.json').read_text())
            self.assertEqual(snapshot['status'],'Forecast ready')
            self.assertFalse(snapshot['firebase_writes'])
            self.assertEqual(snapshot['mode'],'shadow')

if __name__=='__main__': unittest.main()
