import os

from django.db import models

from .tenancy import (
    decrypt_secret,
    encrypt_secret,
    get_current_tenant,
    get_only_active_tenant,
    normalize_host,
)


class Tenant(models.Model):
    """A customer of the platform.

    One deployment serves many tenants.  Requests are mapped to a tenant by
    domain (``TenantDomain``) or by the ``X-Tenant-Key`` header, and every
    tenant-owned row is filtered by this record.
    """

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=80, unique=True)
    is_active = models.BooleanField(default=True)

    # Stored encrypted at rest.  Use get_/set_elevenlabs_api_key() so callers
    # never accidentally write or log plaintext.
    elevenlabs_api_key = models.TextField(blank=True, default="")
    elevenlabs_model_id = models.CharField(max_length=80, blank=True, default="")
    elevenlabs_pack_model_id = models.CharField(max_length=80, blank=True, default="")
    voice_pack_revision = models.PositiveIntegerField(default=1)
    voice_overrides = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "id")

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"

    def get_elevenlabs_api_key(self) -> str:
        decrypted = decrypt_secret(self.elevenlabs_api_key)
        if decrypted:
            return decrypted
        # Platform-level fallback keeps single-tenant / dev setups working.
        return str(os.environ.get("ELEVEN_API_KEY", "")).strip()

    def set_elevenlabs_api_key(self, value: str) -> None:
        self.elevenlabs_api_key = encrypt_secret(value)

    def has_elevenlabs_api_key(self) -> bool:
        return bool(self.get_elevenlabs_api_key())

    def get_voice_override(self, pack_key: str) -> str:
        overrides = self.voice_overrides if isinstance(self.voice_overrides, dict) else {}
        normalized = str(pack_key or "").strip().lower().replace("-", "_").replace(" ", "_")
        return str(overrides.get(normalized, "") or "").strip()


class TenantDomain(models.Model):
    """A hostname that resolves to a tenant (for example ``bingo.acme.com``)."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="domains")
    domain = models.CharField(max_length=253, unique=True, db_index=True)
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("domain", "id")

    def save(self, *args, **kwargs):
        self.domain = normalize_host(self.domain)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.domain


class TenantManager(models.Manager):
    """Default manager that scopes every queryset to the current tenant.

    When no tenant is bound (platform admin, migrations, system jobs) the
    queryset is unfiltered.  Request middleware always binds a tenant, and
    celery/websocket entry points bind one explicitly.
    """

    def get_queryset(self):
        queryset = super().get_queryset()
        tenant = get_current_tenant()
        if tenant is None:
            return queryset
        return queryset.filter(tenant_id=tenant.pk)

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        tenant = get_current_tenant()
        if tenant is None:
            tenant = get_only_active_tenant()
        if tenant is None:
            if any(getattr(obj, "tenant_id", None) is None for obj in objs):
                raise ValueError(
                    "A tenant is required. Provide tenant explicitly or run inside tenant_context()."
                )
        else:
            for obj in objs:
                if getattr(obj, "tenant_id", None) is None:
                    obj.tenant_id = tenant.pk
                elif obj.tenant_id != tenant.pk:
                    raise ValueError("Cross-tenant write blocked.")
        return super().bulk_create(objs, *args, **kwargs)


class TenantScopedModel(models.Model):
    """Abstract base for every tenant-owned model."""

    tenant = models.ForeignKey(
        Tenant,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="+",
    )

    objects = TenantManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.tenant_id is None:
            tenant = get_current_tenant()
            if tenant is None:
                tenant = get_only_active_tenant()
            if tenant is None:
                raise ValueError(
                    "A tenant is required. Provide tenant explicitly or run inside tenant_context()."
                )
            self.tenant_id = tenant.pk
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = tuple(set(update_fields) | {"tenant"})
        else:
            current = get_current_tenant()
            if current is not None and self.tenant_id != current.pk:
                raise ValueError("Cross-tenant write blocked.")
        return super().save(*args, **kwargs)


class VoiceAsset(TenantScopedModel):
    key = models.CharField(max_length=120, db_index=True)
    text = models.TextField()
    audio_file = models.FileField(upload_to="voice_assets/")
    hash = models.CharField(max_length=64)
    is_shared = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "key"],
                name="common_voice_asset_tenant_key_unique",
            ),
            models.UniqueConstraint(
                fields=["tenant", "hash"],
                name="common_voice_asset_tenant_hash_unique",
            ),
            models.UniqueConstraint(
                fields=["key"],
                condition=models.Q(is_shared=True),
                name="common_voice_asset_shared_key_unique",
            ),
            models.UniqueConstraint(
                fields=["hash"],
                condition=models.Q(is_shared=True),
                name="common_voice_asset_shared_hash_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "key"], name="common_voice_asset_scope_idx"),
        ]
        ordering = ("-created_at", "id")

    def save(self, *args, **kwargs):
        if self.is_shared:
            self.tenant = None
            return models.Model.save(self, *args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        scope = "shared" if self.is_shared else f"tenant:{self.tenant_id}"
        return f"{self.key} [{scope}] ({self.hash[:12]})"
