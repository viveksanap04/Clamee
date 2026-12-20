import json
import pandas as pd
from django.shortcuts import render
from django.http import JsonResponse
from src.settings import OUTPUTS, TARGETS

def dashboard(request):
    return render(request, "dashboard.html")

def snapshot(request):
    path = OUTPUTS / "latest_forecast.json"
    data = {"status": "Start forecasting.py to see live data.", "actual": [], "forecast": [], "metrics": {}}
    if path.exists():
        data = json.loads(path.read_text())
    data["offline_metrics"] = []
    for target in TARGETS:
        p = OUTPUTS / f"metrics_{target}.csv"
        if p.exists():
            df = pd.read_csv(p)
            data["offline_metrics"].extend(df.loc[df.step == df.step.max()].to_dict("records"))
    path = OUTPUTS / "sampling_policy.json"
    data["sampling"] = json.loads(path.read_text()) if path.exists() else None
    return JsonResponse(data)
