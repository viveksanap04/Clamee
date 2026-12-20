import unittest
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from src.residual_forecasting import features,predict_all,select_policy,CANDIDATES
from src.model_selector import CONFIG,TARGETS,HORIZONS

class ResidualTests(unittest.TestCase):
    def test_shapes_and_persistence(self):
        for step,(past,_) in CONFIG.items():
            h=np.arange(10*past,dtype=float).reshape(10,past)
            model=Ridge().fit(features(h,step),np.zeros((10,7)))
            p=predict_all(h,step,model)
            for v in p.values(): self.assertEqual(v.shape,(10,7))
            np.testing.assert_allclose(p['Persistence'],np.repeat(h[:,-1:],7,axis=1))
            np.testing.assert_allclose(p['Ridge residual'],p['Persistence'])
    def test_invalid_input(self):
        with self.assertRaises(ValueError): features(np.zeros((3,4)),2)
    def test_threshold_and_selection(self):
        rows=[dict(target=t,step_seconds=s,model=n,seconds_ahead=h,MAE=v) for t in TARGETS for s in CONFIG for h in HORIZONS for n,v in zip(CANDIDATES,(1,0.995,0.8))]
        p=select_policy(pd.DataFrame(rows))
        self.assertTrue(all(r['selected_model']=='Ridge residual' for r in p['rules']))
        p=select_policy(pd.DataFrame(rows),min_gain=.3)
        self.assertTrue(all(r['selected_model']=='Persistence' for r in p['rules']))
    def test_missing_validation(self):
        with self.assertRaises(ValueError): select_policy(pd.DataFrame(columns=['target','step_seconds','model','seconds_ahead','MAE']))
if __name__=='__main__': unittest.main()
