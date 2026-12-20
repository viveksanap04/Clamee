from django.urls import path
from .alert_views import alerts_page, alerts_snapshot

urlpatterns = [
    path('alerts/', alerts_page, name='alerts_page'),
    path('api/alerts/', alerts_snapshot, name='alerts_snapshot'),
]
