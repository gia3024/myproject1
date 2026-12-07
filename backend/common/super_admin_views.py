import re

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from common.models import Tenant, TenantDomain
from common.permissions import IsSuperUser
from common.tenancy import normalize_host
from games.models import Game

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _serialize_tenant(tenant: Tenant) -> dict:
    user_model = get_user_model()
    domains = [
        {
            "id": d.id,
            "domain": d.domain,
            "is_primary": d.is_primary,
            "created_at": d.created_at.isoformat(),
        }
        for d in tenant.domains.order_by("-is_primary", "domain", "id")
    ]
    admins = [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "role": u.role,
            "is_staff": u.is_staff,
            "is_active": u.is_active,
        }
        for u in user_model.objects.filter(tenant=tenant).order_by("username", "id")
    ]
    return {
        "id": tenant.id,
        "name": tenant.name,
        "slug": tenant.slug,
        "is_active": tenant.is_active,
        "has_elevenlabs_api_key": tenant.has_elevenlabs_api_key(),
        "voice_pack_revision": tenant.voice_pack_revision,
        "games_count": Game.all_objects.filter(tenant=tenant).count(),
        "domains": domains,
        "admins": admins,
        "created_at": tenant.created_at.isoformat(),
        "updated_at": tenant.updated_at.isoformat(),
    }


class SuperAdminTenantListCreateView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def get(self, request):
        tenants = Tenant.objects.prefetch_related("domains").order_by("name", "id")
        return Response([_serialize_tenant(t) for t in tenants])

    def post(self, request):
        data = request.data or {}
        name = str(data.get("name", "")).strip()
        slug = str(data.get("slug", "")).strip().lower()
        domain_raw = str(data.get("domain", "")).strip()
        api_key = str(data.get("elevenlabs_api_key", "")).strip()
        is_active = bool(data.get("is_active", True))

        admin_username = str(data.get("admin_username", "")).strip()
        admin_password = str(data.get("admin_password", ""))
        admin_email = str(data.get("admin_email", "")).strip()

        if not name:
            return Response({"detail": "Client name is required."}, status=400)
        if not slug or not SLUG_PATTERN.match(slug) or len(slug) > 80:
            return Response(
                {"detail": "Slug must contain lowercase letters, numbers, and hyphens only."},
                status=400,
            )
        if Tenant.objects.filter(slug=slug).exists():
            return Response({"detail": f"Tenant with slug '{slug}' already exists."}, status=409)

        normalized_domain = normalize_host(domain_raw) if domain_raw else ""
        if domain_raw and not normalized_domain:
            return Response({"detail": "Invalid domain name."}, status=400)
        if normalized_domain and TenantDomain.objects.filter(domain=normalized_domain).exists():
            return Response(
                {"detail": f"Domain '{normalized_domain}' is already assigned to a tenant."},
                status=409,
            )

        user_model = get_user_model()
        if (admin_username and not admin_password) or (admin_password and not admin_username):
            return Response(
                {"detail": "Provide both admin_username and admin_password, or leave both blank."},
                status=400,
            )
        if admin_username and user_model.objects.filter(username=admin_username).exists():
            return Response(
                {"detail": f"Username '{admin_username}' is already taken."},
                status=409,
            )

        try:
            with transaction.atomic():
                tenant = Tenant(name=name, slug=slug, is_active=is_active)
                if api_key:
                    tenant.set_elevenlabs_api_key(api_key)
                tenant.save()

                if normalized_domain:
                    TenantDomain.objects.create(
                        tenant=tenant,
                        domain=normalized_domain,
                        is_primary=True,
                    )

                if admin_username and admin_password:
                    user_model.objects.create_user(
                        username=admin_username,
                        password=admin_password,
                        email=admin_email,
                        role=user_model.Role.ADMIN,
                        is_staff=True,
                        tenant=tenant,
                    )
        except IntegrityError as exc:
            return Response({"detail": f"Unable to create client: {exc}"}, status=400)

        return Response(_serialize_tenant(tenant), status=201)


class SuperAdminTenantDetailView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def patch(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        data = request.data or {}
        update_fields = []

        if "name" in data:
            next_name = str(data.get("name", "")).strip()
            if not next_name:
                return Response({"detail": "Client name cannot be empty."}, status=400)
            if tenant.name != next_name:
                tenant.name = next_name
                update_fields.append("name")

        if "is_active" in data:
            next_active = bool(data.get("is_active"))
            if tenant.slug == "default" and not next_active:
                return Response({"detail": "The default tenant cannot be deactivated."}, status=400)
            if tenant.is_active != next_active:
                tenant.is_active = next_active
                update_fields.append("is_active")

        if data.get("clear_api_key"):
            tenant.elevenlabs_api_key = ""
            update_fields.append("elevenlabs_api_key")
        elif "elevenlabs_api_key" in data and str(data.get("elevenlabs_api_key") or "").strip():
            tenant.set_elevenlabs_api_key(str(data["elevenlabs_api_key"]).strip())
            update_fields.append("elevenlabs_api_key")

        if "voice_pack_revision" in data:
            try:
                rev = int(data["voice_pack_revision"])
            except (TypeError, ValueError):
                return Response({"detail": "voice_pack_revision must be an integer."}, status=400)
            if rev < 1:
                return Response({"detail": "voice_pack_revision must be at least 1."}, status=400)
            if tenant.voice_pack_revision != rev:
                tenant.voice_pack_revision = rev
                update_fields.append("voice_pack_revision")

        if update_fields:
            tenant.save(update_fields=update_fields + ["updated_at"])

        return Response(_serialize_tenant(tenant))

    def delete(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        if tenant.slug == "default":
            return Response({"detail": "The default tenant cannot be deleted."}, status=400)
        tenant.delete()
        return Response({"detail": "Client deleted."}, status=200)


class SuperAdminTenantDomainCreateView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def post(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        data = request.data or {}
        raw_domain = str(data.get("domain", "")).strip()
        domain = normalize_host(raw_domain)
        if not domain:
            return Response({"detail": "Valid domain name is required."}, status=400)

        existing = TenantDomain.objects.filter(domain=domain).first()
        if existing is not None:
            if existing.tenant_id == tenant.id:
                return Response({"detail": f"Domain '{domain}' is already mapped to this client."}, status=409)
            return Response(
                {"detail": f"Domain '{domain}' is already assigned to another client."},
                status=409,
            )

        is_primary = bool(data.get("is_primary", False)) or not tenant.domains.exists()
        with transaction.atomic():
            if is_primary:
                tenant.domains.filter(is_primary=True).update(is_primary=False)
            TenantDomain.objects.create(tenant=tenant, domain=domain, is_primary=is_primary)

        return Response(_serialize_tenant(tenant), status=201)


class SuperAdminTenantDomainDetailView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def delete(self, request, tenant_id, domain_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        domain_obj = get_object_or_404(TenantDomain, id=domain_id, tenant=tenant)
        was_primary = domain_obj.is_primary
        domain_obj.delete()
        if was_primary:
            next_domain = tenant.domains.order_by("id").first()
            if next_domain is not None:
                next_domain.is_primary = True
                next_domain.save(update_fields=["is_primary"])
        return Response(_serialize_tenant(tenant))


class SuperAdminTenantAdminCreateView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def post(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        data = request.data or {}
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        email = str(data.get("email", "")).strip()

        if not username or not password:
            return Response({"detail": "username and password are required."}, status=400)

        user_model = get_user_model()
        if user_model.objects.filter(username=username).exists():
            return Response({"detail": f"Username '{username}' is already taken."}, status=409)

        user_model.objects.create_user(
            username=username,
            password=password,
            email=email,
            role=user_model.Role.ADMIN,
            is_staff=True,
            tenant=tenant,
        )
        return Response(_serialize_tenant(tenant), status=201)


class SuperAdminTenantAdminDetailView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsSuperUser]

    def patch(self, request, tenant_id, user_id):
        tenant = get_object_or_404(Tenant, id=tenant_id)
        user_model = get_user_model()
        target_user = get_object_or_404(user_model, id=user_id, tenant=tenant)
        data = request.data or {}

        update_fields = []
        if "is_active" in data:
            next_active = bool(data.get("is_active"))
            if target_user.is_active != next_active:
                target_user.is_active = next_active
                update_fields.append("is_active")

        new_password = str(data.get("password", ""))
        if new_password:
            target_user.set_password(new_password)
            update_fields.append("password")

        if update_fields:
            target_user.save(update_fields=update_fields)

        return Response(_serialize_tenant(tenant))
