from django.core.management.base import BaseCommand, CommandError

from common.models import Tenant
from common.services import (
    available_voice_pack_keys,
    generate_voice_pack,
    resolve_voice_pack,
)
from common.tenancy import get_fallback_tenant, get_only_active_tenant, tenant_context


class Command(BaseCommand):
    help = (
        "Pre-generate ElevenLabs voice-pack clips and store them under MEDIA_ROOT. "
        "Clips are generated per tenant so each customer has an independent voice "
        "pack and API key. Run this once after provisioning a tenant (and whenever "
        "a pack changes) so gameplay never waits for text-to-speech."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--pack",
            action="append",
            dest="packs",
            default=[],
            help=(
                "Pack key to generate (repeatable). Available: "
                + ", ".join(available_voice_pack_keys())
            ),
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Generate every voice pack. This is the default when --pack is omitted.",
        )
        parser.add_argument(
            "--tenant",
            action="append",
            dest="tenants",
            default=[],
            help="Tenant slug to generate for (repeatable). Defaults to the fallback tenant.",
        )
        parser.add_argument(
            "--all-tenants",
            action="store_true",
            help="Generate clips for every active tenant.",
        )
        parser.add_argument(
            "--shared",
            action="store_true",
            help=(
                "Generate shared platform voice packs (stored once under media/voice_assets/shared/) "
                "that all clients can use concurrently without conflict."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Delete existing clips for the selected packs and regenerate them.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be generated without calling ElevenLabs.",
        )

    def _resolve_tenants(self, slugs, all_tenants):
        if all_tenants:
            tenants = list(Tenant.objects.filter(is_active=True).order_by("slug", "id"))
            if not tenants:
                raise CommandError("No active tenants found.")
            return tenants

        if slugs:
            tenants = []
            for slug in slugs:
                tenant = Tenant.objects.filter(slug=str(slug).strip().lower(), is_active=True).first()
                if tenant is None:
                    raise CommandError(f"Unknown or inactive tenant: {slug}")
                tenants.append(tenant)
            return tenants

        tenant = get_fallback_tenant() or get_only_active_tenant()
        if tenant is None:
            raise CommandError(
                "No tenant selected. Pass --tenant <slug> or --all-tenants."
            )
        return [tenant]

    def handle(self, *args, **options):
        requested = list(options.get("packs") or [])
        is_all = bool(options.get("all")) or not requested
        if is_all:
            requested = list(available_voice_pack_keys())

        force = bool(options.get("force"))
        dry_run = bool(options.get("dry_run"))
        shared = bool(options.get("shared"))
        failures: list[tuple[str, str, list[dict[str, str]]]] = []

        if shared:
            for pack_key in requested:
                try:
                    resolve_voice_pack(pack_key, shared=True)
                except ValueError as exc:
                    raise CommandError(str(exc)) from exc

            self.stdout.write(self.style.MIGRATE_HEADING("Shared Platform Voice Packs"))
            for pack_key in requested:
                self.stdout.write(f"Generating shared voice pack: {pack_key}")
                result = generate_voice_pack(
                    pack_key,
                    shared=True,
                    force=force,
                    dry_run=dry_run,
                )
                self.stdout.write(
                    f"  {result['generated']} generated, {result['skipped']} skipped, "
                    f"{len(result['failed'])} failed, {result['total']} total"
                )
                if result["failed"]:
                    failures.append(("shared", pack_key, result["failed"]))
                    for failure in result["failed"]:
                        self.stderr.write(
                            f"  FAILED {failure['clip']}: {failure['error']}"
                        )
        else:
            tenants = self._resolve_tenants(
                list(options.get("tenants") or []),
                bool(options.get("all_tenants")),
            )

            for tenant in tenants:
                # Validate every key before starting a potentially long run.
                for pack_key in requested:
                    try:
                        resolve_voice_pack(pack_key, tenant=tenant)
                    except ValueError as exc:
                        raise CommandError(str(exc)) from exc

                with tenant_context(tenant):
                    self.stdout.write(
                        self.style.MIGRATE_HEADING(
                            f"Tenant {tenant.name} ({tenant.slug})"
                        )
                    )
                    for pack_key in requested:
                        self.stdout.write(f"Generating voice pack: {pack_key}")
                        result = generate_voice_pack(
                            pack_key,
                            tenant=tenant,
                            force=force,
                            dry_run=dry_run,
                        )
                        self.stdout.write(
                            f"  {result['generated']} generated, {result['skipped']} skipped, "
                            f"{len(result['failed'])} failed, {result['total']} total"
                        )
                        if result["failed"]:
                            failures.append((tenant.slug, pack_key, result["failed"]))
                            for failure in result["failed"]:
                                self.stderr.write(
                                    f"  FAILED {failure['clip']}: {failure['error']}"
                                )

        if failures:
            raise CommandError(
                "Some voice clips could not be generated. Check the tenant's "
                "ElevenLabs API key, voice overrides, and network access."
            )

        self.stdout.write(self.style.SUCCESS("Voice packs are ready."))
