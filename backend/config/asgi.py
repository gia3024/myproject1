from django.urls import path
from django.core.asgi import get_asgi_application
from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter

from common.tenancy import TenantWebsocketMiddleware
from games.routing import websocket_urlpatterns

application = ProtocolTypeRouter({
    "http": get_asgi_application(),
    "websocket": AuthMiddlewareStack(
        TenantWebsocketMiddleware(URLRouter(websocket_urlpatterns))
    ),
})
