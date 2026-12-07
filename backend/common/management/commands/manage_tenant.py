from django.core.management.base import BaseCommand, CommandError

from common.models import Tenant, TenantDomain
from common.tenancy import normalize_host


class Command(BaseCommand):
    help = (
        "Create or update a tenant: domain mapping, encrypted ElevenLabs key, "
        "model and per-pack voice overrides. Safe to rerun."
    )

    def add_arguments(self, parser):
        parser.add_argument("--slug", help="Tenant slug, for example acme.")
        parser.add_argument("--name", help="Human-readable tenant name.")
        parser.add_argument(
            "--domain",
            action="append",
            dest="domains",
            default=[],
            help="Domain that maps to this tenant (repeatable).",
        )
        parser.add_argument(
            "--remove-domain",
            action="append",
            dest="remove_domains",
            default=[],
            help="Domain to remove from this tenant (repeatable).",
        )
        parser.add_argument(
            "--api-key",
            help="ElevenLabs API key. Stored encrypted; never printed back.",
        )
        parser.add_argument(
            "--clear-api-key",
            action="store_true",
            help="Remove the tenant's stored API key (falls back to the platform key).",
        )
        parser.add_argument("--model-id", help="Model for /api/voice/ fallback TTS.")
        parser.add_argument("--pack-model-id", help="Model for pre-generated voice packs.")
        parser.add_argument("--revision", type=int, help="Voice pack revision integer.")
        parser.add_argument(
            "--voice",
            action="append",
            dest="voices",
            default=[],
            help="Per-pack voice override in pack=voice_id form (repeatable).",
        )
        parser.add_argument(
            "--unset-voice",
            action="append",
            dest="unset_voices",
            default=[],
            help="Remove a per-pack voice override (repeatable).",
        )
        parser.add_argument("--deactivate", action="store_true", help="Disable the tenant.")
        parser.add_argument("--activate", action="store_true", help="Enable the tenant.")
        parser.add_argument("--list", action="store_true", help="List tenants and domains.")

    def handle(self, *args, **options):
        if options.get("list"):
            for tenant in Tenant.objects.order_by("slug", "id"):
                domains = ", ".join(tenant.domains.values_list("domain", flat=True))
                status = "active" if tenant.is_active else "inactive"
                key_state = "key set" if tenant.has_elevenlabs_api_key() else "no key"
                self.stdout.write(
                    f"{tenant.slug}\t{tenant.name}\t{status}\t{key_state}\t{domains or '-'}"
                )
            return

        slug = str(options.get("slug") or "").strip().lower()
        if not slug:
            raise CommandError("--slug is required (or use --list).")

        tenant = Tenant.objects.filter(slug=slug).first()
        created = tenant is None
        if tenant is None:
            tenant = Tenant(slug=slug, name=str(options.get("name") or slug).strip() or slug)

        if options.get("name"):
            tenant.name = str(options["name"]).strip()
        if options.get("model_id") is not None:
            tenant.elevenlabs_model_id = str(options["model_id"]).strip()
        if options.get("pack_model_id") is not None:
            tenant.elevenlabs_pack_model_id = str(options["pack_model_id"]).strip()
        if options.get("revision") is not None:
            if int(options["revision"]) < 1:
                raise CommandError("--revision must be at least 1.")
            tenant.voice_pack_revision = int(options["revision"])
        if options.get("deactivate"):
            tenant.is_active = False
        if options.get("activate"):
            tenant.is_active = True
        if options.get("clear_api_key"):
            tenant.elevenlabs_api_key = ""
        elif options.get("api_key") is not None:
            tenant.set_elevenlabs_api_key(str(options["api_key"]).strip())

        overrides = dict(tenant.voice_overrides or {}) if isinstance(tenant.voice_overrides, dict) else {}
        for entry in options.get("voices") or []:
            pack, separator, voice_id = str(entry).partition("=")
            pack = pack.strip().lower()
            voice_id = voice_id.strip()
            if not separator or not pack or not voice_id:
                raise CommandError(f"Invalid --voice value: {entry!r}. Use pack=voice_id.")
            overrides[pack] = voice_id
        for pack in options.get("unset_voices") or []:
            overrides.pop(str(pack).strip().lower(), None)
        tenant.voice_overrides = overrides

        tenant.save()

        for raw_domain in options.get("domains") or []:
            domain = normalize_host(raw_domain)
            if not domain:
                continue
            existing = TenantDomain.objects.filter(domain=domain).first()
            if existing is not None and existing.tenant_id != tenant.id:
                raise CommandError(
                    f"Domain {domain} is already assigned to tenant {existing.tenant.slug}."
                )
            if existing is None:
                TenantDomain.objects.create(
                    tenant=tenant,
                    domain=domain,
                    is_primary=not tenant.domains.exists(),
                )

        for raw_domain in options.get("remove_domains") or []:
            TenantDomain.objects.filter(
                tenant=tenant, domain=normalize_host(raw_domain)
            ).delete()

        action = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(f"{action} tenant {tenant.slug} ({tenant.name}).")
        )
        self.stdout.write(
            "Domains: "
            + (", ".join(tenant.domains.values_list("domain", flat=True)) or "-")
        )
        self.stdout.write(
            "ElevenLabs: "
            + ("key set" if tenant.has_elevenlabs_api_key() else "no key")
            + f", pack revision {tenant.voice_pack_revision}"
        )
