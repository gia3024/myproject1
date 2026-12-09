"""Tenant resolution, request scoping and small tenant helpers.

The platform is a shared database, row-level multi-tenant application.  Every
tenant-owned row carries a ``tenant`` foreign key.  The current tenant is kept
in a :class:`contextvars.ContextVar` for the duration of a request / celery
task / websocket connection, and :class:`common.models.TenantManager` uses it to
scope querysets automatically.

This module deliberately does not import the ``Tenant`` model at module import
time.  Models import this module, so importing models back here would create a
circular import.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from contextlib import contextmanager
from contextvars import ContextVar

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponseBadRequest, JsonResponse

logger = logging.getLogger(__name__)

_current_tenant: ContextVar = ContextVar("current_tenant", default=None)


# ---------------------------------------------------------------------------
# Current tenant context
# ---------------------------------------------------------------------------
def get_current_tenant():
    return _current_tenant.get()


def get_current_tenant_id():
    tenant = get_current_tenant()
    return getattr(tenant, "pk", None)


def set_current_tenant(tenant):
    """Set the tenant for the current execution context and return a token."""
    return _current_tenant.set(tenant)


def reset_current_tenant(token):
    try:
        _current_tenant.reset(token)
    except (LookupError, ValueError):
        # A token created in another context cannot be reset here.  Clearing
        # is safer than leaking a tenant into unrelated work.
        _current_tenant.set(None)


@contextmanager
def tenant_context(tenant):
    token = set_current_tenant(tenant)
    try:
        yield tenant
    finally:
        reset_current_tenant(token)


# ---------------------------------------------------------------------------
# Tenant lookup helpers
# ---------------------------------------------------------------------------
def _tenant_model():
    from common.models import Tenant

    return Tenant


def get_fallback_tenant():
    tenant_model = _tenant_model()
    slug = str(getattr(settings, "TENANT_FALLBACK_SLUG", "") or "").strip()
    if not slug:
        return None
    return tenant_model.objects.filter(slug=slug, is_active=True).first()


def get_only_active_tenant():
    """Return the single active tenant, or ``None`` when there are 0 or many.

    This powers the safe single-tenant upgrade path: an existing deployment
    keeps working after the migration because it has exactly one tenant.
    """
    tenant_model = _tenant_model()
    tenants = list(tenant_model.objects.filter(is_active=True).order_by("id")[:2])
    return tenants[0] if len(tenants) == 1 else None


def resolve_tenant_by_slug(slug):
    normalized = str(slug or "").strip().lower()
    if not normalized:
        return None
    return _tenant_model().objects.filter(slug=normalized, is_active=True).first()


def normalize_host(value: str) -> str:
    host = str(value or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        if end != -1:
            return host[1:end].rstrip(".")
    # Strip a port, but leave bare IPv6 addresses untouched.
    if host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    return host.rstrip(".")


def resolve_tenant_by_domain(host):
    normalized = normalize_host(host)
    if not normalized:
        return None

    from common.models import TenantDomain

    mapping = (
        TenantDomain.objects.select_related("tenant")
        .filter(domain=normalized, tenant__is_active=True)
        .first()
    )
    return mapping.tenant if mapping is not None else None


def _host_is_fallback(host: str) -> bool:
    fallback_hosts = {
        normalize_host(item)
        for item in (getattr(settings, "TENANT_INTERNAL_HOSTS", []) or [])
    }
    fallback_hosts.update(
        normalize_host(item)
        for item in (getattr(settings, "TENANT_FALLBACK_HOSTS", []) or [])
    )
    return normalize_host(host) in fallback_hosts


def resolve_tenant_from_host(host):
    """Resolve a tenant from a request Host header."""
    tenant = resolve_tenant_by_domain(host)
    if tenant is not None:
        return tenant

    if _host_is_fallback(host):
        tenant = get_fallback_tenant()
        if tenant is not None:
            return tenant

    # Existing single-tenant deployments keep working without domain setup.
    if bool(getattr(settings, "TENANT_ALLOW_SINGLE_FALLBACK", True)):
        tenant = get_only_active_tenant()
        if tenant is not None:
            return tenant

    # Local development is convenient even for arbitrary hosts.
    if bool(getattr(settings, "DEBUG", False)):
        return get_fallback_tenant()

    return None


def resolve_tenant_from_request(request):
    header_name = str(getattr(settings, "TENANT_HEADER", "X-Tenant-Key") or "")
    if header_name:
        key = request.headers.get(header_name)
        if not key:
            key = request.GET.get("tenant")
        tenant = resolve_tenant_by_slug(key)
        if tenant is not None:
            return tenant

    try:
        host = request.get_host()
    except Exception:
        host = request.META.get("HTTP_HOST") or request.META.get("SERVER_NAME") or ""
    return resolve_tenant_from_host(host)


# ---------------------------------------------------------------------------
# Secret encryption (ElevenLabs API keys etc.)
# ---------------------------------------------------------------------------
def _fernet() -> Fernet:
    secret = str(getattr(settings, "SECRET_KEY", "") or "insecure")
    digest = hashlib.sha256(f"housie-tenant-secret:{secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    plain = str(value or "")
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    cipher = str(value or "")
    if not cipher:
        return ""
    try:
        return _fernet().decrypt(cipher.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        logger.warning("Unable to decrypt a tenant secret; SECRET_KEY may have changed.")
        return ""


# ---------------------------------------------------------------------------
# Channel layer group names
# ---------------------------------------------------------------------------
def channel_group_name(label: str, *, tenant=None, tenant_id=None) -> str:
    """Build a tenant-namespaced channel-layer group name.

    Broadcasting to an un-namespaced group would leak events across tenants, so
    every group goes through this helper.
    """
    resolved_id = tenant_id
    if resolved_id is None and tenant is not None:
        resolved_id = getattr(tenant, "pk", None)
    if resolved_id is None:
        resolved_id = get_current_tenant_id()

    if resolved_id is None:
        raise RuntimeError("A tenant is required to build a channel group name.")

    return f"tenant_{resolved_id}_{label}"


def game_channel_group(game_id, *, tenant_id=None) -> str:
    return channel_group_name(f"game_{game_id}", tenant_id=tenant_id)


# ---------------------------------------------------------------------------
# HTTP middleware
# ---------------------------------------------------------------------------
class TenantMiddleware:
    """Resolve the tenant, bind the session to it and set request context.

    * ``Origin``/CSRF checks stay same-origin for the normal deployment where
      nginx serves the SPA and proxies ``/api`` on the same domain.
    * ``/admin`` is treated as a platform-level console: it still needs a valid
      mapped host, but it sees all tenants instead of being filtered.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = ""
        try:
            host = request.get_host()
        except Exception:
            host = request.META.get("HTTP_HOST") or ""

        path = str(getattr(request, "path", "") or "")
        is_admin = path.startswith("/admin")

        tenant = resolve_tenant_from_request(request)

        if tenant is None and not is_admin:
            if bool(getattr(settings, "TENANT_REQUIRE_RESOLUTION", True)):
                detail = "Unknown or inactive tenant for this domain."
                if path.startswith("/api/"):
                    return JsonResponse({"detail": detail}, status=404)
                return HttpResponseBadRequest(detail)

        # Platform admin sees every tenant; normal requests are scoped.
        context_tenant = None if is_admin else tenant
        request.tenant = tenant
        token = set_current_tenant(context_tenant)

        try:
            self._bind_session_to_tenant(request, tenant)
            return self.get_response(request)
        finally:
            reset_current_tenant(token)

    @staticmethod
    def _bind_session_to_tenant(request, tenant):
        if tenant is None:
            return

        session = getattr(request, "session", None)
        if session is None:
            return

        session_tenant_id = session.get("tenant_id")
        if session_tenant_id is not None and str(session_tenant_id) != str(tenant.pk):
            # The same cookie must never be usable against another tenant.
            session.flush()
            session_tenant_id = None

        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return

        if bool(getattr(user, "is_superuser", False)):
            return

        user_tenant_id = getattr(user, "tenant_id", None)
        if user_tenant_id is not None and str(user_tenant_id) != str(tenant.pk):
            logout(request)
            return

        if session_tenant_id is None and user_tenant_id is not None:
            session["tenant_id"] = str(user_tenant_id)


# ---------------------------------------------------------------------------
# WebSocket middleware
# ---------------------------------------------------------------------------
def _header(scope, name: str) -> str:
    target = name.lower().encode("latin-1")
    for key, value in scope.get("headers") or []:
        if key.lower() == target:
            try:
                return value.decode("latin-1")
            except Exception:
                return ""
    return ""


def _query_param(scope, name: str) -> str:
    from urllib.parse import parse_qs

    raw = scope.get("query_string") or b""
    try:
        values = parse_qs(raw.decode("latin-1"))
    except Exception:
        return ""
    return (values.get(name) or [""])[0]


def resolve_tenant_from_scope(scope):
    header_name = str(getattr(settings, "TENANT_HEADER", "X-Tenant-Key") or "")
    key = _header(scope, header_name) if header_name else ""
    if not key:
        key = _query_param(scope, "tenant")
    tenant = resolve_tenant_by_slug(key)
    if tenant is not None:
        return tenant

    host = _header(scope, "x-forwarded-host") or _header(scope, "host")
    return resolve_tenant_from_host(host)


class TenantWebsocketMiddleware:
    """Attach ``scope['tenant']`` to websocket connections.

    Browsers cannot send custom headers on a ``WebSocket`` handshake, so the
    frontend may also pass ``?tenant=<slug>`` in the URL.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "websocket":
            return await self.app(scope, receive, send)

        from channels.db import database_sync_to_async

        tenant = await database_sync_to_async(resolve_tenant_from_scope)(scope)
        if tenant is None:
            await send({"type": "websocket.close", "code": 4404})
            return

        scope = dict(scope)
        scope["tenant"] = tenant
        return await self.app(scope, receive, send)
