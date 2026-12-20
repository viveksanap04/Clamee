from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe
from .dashboard_data import build_snapshot

@require_safe
def dashboard(request):
    return render(request, 'adaptive_dashboard.html')

@require_safe
def snapshot(request):
    response = JsonResponse(build_snapshot(), json_dumps_params={'allow_nan': False})
    response['Cache-Control'] = 'no-store'
    return response
