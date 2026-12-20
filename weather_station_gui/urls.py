from django.urls import path
from webapp.views import dashboard, snapshot

urlpatterns = [path("", dashboard), path("api/snapshot/", snapshot)]
