from django import forms
from django.contrib import admin

from .models import Tenant, TenantDomain, VoiceAsset


class TenantDomainInline(admin.TabularInline):
    model = TenantDomain
    extra = 1
    fields = ("domain", "is_primary")


class TenantAdminForm(forms.ModelForm):
    new_api_key = forms.CharField(
        required=False,
        label="New ElevenLabs API key",
        widget=forms.PasswordInput(render_value=False),
        help_text=(
            "Leave blank to keep the current key. The key is encrypted at rest "
            "and is never displayed."
        ),
    )
    clear_api_key = forms.BooleanField(
        required=False,
        label="Clear stored key (fall back to platform key)",
    )

    class Meta:
        model = Tenant
        exclude = ("elevenlabs_api_key",)

    def save(self, commit=True):
        tenant = super().save(commit=False)
        if self.cleaned_data.get("clear_api_key"):
            tenant.elevenlabs_api_key = ""
        elif self.cleaned_data.get("new_api_key"):
            tenant.set_elevenlabs_api_key(self.cleaned_data["new_api_key"])
        if commit:
            tenant.save()
            self.save_m2m()
        return tenant


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    form = TenantAdminForm
    list_display = ("name", "slug", "is_active", "key_status", "voice_pack_revision", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "domains__domain")
    prepopulated_fields = {"slug": ("name",)}
    inlines = (TenantDomainInline,)
    readonly_fields = ("key_status", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("name", "slug", "is_active")}),
        (
            "ElevenLabs",
            {
                "fields": (
                    "key_status",
                    "new_api_key",
                    "clear_api_key",
                    "elevenlabs_model_id",
                    "elevenlabs_pack_model_id",
                    "voice_pack_revision",
                    "voice_overrides",
                )
            },
        ),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

    @admin.display(description="API key")
    def key_status(self, obj):
        if obj is None or not obj.pk:
            return "-"
        return "set" if obj.has_elevenlabs_api_key() else "not set"


@admin.register(TenantDomain)
class TenantDomainAdmin(admin.ModelAdmin):
    list_display = ("domain", "tenant", "is_primary", "created_at")
    list_filter = ("is_primary",)
    search_fields = ("domain", "tenant__name", "tenant__slug")


@admin.register(VoiceAsset)
class VoiceAssetAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "key", "hash", "created_at")
    list_filter = ("tenant",)
    search_fields = ("key", "hash", "text")
    readonly_fields = ("created_at",)
