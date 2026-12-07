from django.urls import path

from .views import VoiceCacheView
from .voice_pack_views import VoicePackDetailView, VoicePackListView

urlpatterns = [
    path("voice/", VoiceCacheView.as_view(), name="voice-cache"),
    path("voice/packs/", VoicePackListView.as_view(), name="voice-pack-list"),
    path("voice/packs/<str:pack>/", VoicePackDetailView.as_view(), name="voice-pack-detail"),
]
