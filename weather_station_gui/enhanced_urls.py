from django.urls import path
from urls import urlpatterns as classic_patterns
from webapp.enhanced_views import dashboard, snapshot
urlpatterns = [*classic_patterns, path('adaptive/', dashboard), path('api/adaptive/', snapshot)]


from webapp.alert_urls import urlpatterns as alert_patterns

urlpatterns += alert_patterns
