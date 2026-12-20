from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe
from src.alert_center import read_dashboard

@require_safe
def alerts_page(request):
    return render(request, 'alerts_dashboard.html')

@require_safe
def alerts_snapshot(request):
    response = JsonResponse(read_dashboard(), json_dumps_params={'allow_nan':False})
    response['Cache-Control'] = 'no-store'
    return response
