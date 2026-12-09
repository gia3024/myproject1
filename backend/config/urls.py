"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

from games.views import AdminRecreateGameView, GameMetaView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/game/meta/', GameMetaView.as_view(), name='game-meta'),
    path('api/game/meta', GameMetaView.as_view(), name='game-meta-no-slash'),
    path('api/admin/game/<uuid:game_id>/recreate/', AdminRecreateGameView.as_view(), name='admin-game-recreate'),
    path('api/admin/game/<uuid:game_id>/recreate', AdminRecreateGameView.as_view(), name='admin-game-recreate-no-slash'),
    path('api/', include('common.urls')),
    path('api/super-admin/', include('common.super_admin_urls')),
    path('api/admin/tickets/', include('tickets.admin_urls')),
    path('api/users/', include('users.urls')),
    path('api/tickets/', include('tickets.urls')),
    path('api/claims/', include('claims.urls')),
    path('api/prizes/', include('claims.prizes_urls')),
    path('api/reports/', include('reports.urls')),
    path('api/games/', include('games.urls')),
    path('api/lobby/', include('games.lobby_urls')),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
