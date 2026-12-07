import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import RequestFactory, TestCase, override_settings

from common.models import Tenant, TenantDomain, VoiceAsset
from games.models import Agent
from common.services.voice_assets import (
    get_existing_voice_urls,
    get_or_create_voice,
)
from common.services.voice_packs import resolve_voice_pack
from users.models import User
from common.tenancy import (
    resolve_tenant_from_request,
    resolve_tenant_from_scope,
    tenant_context,
)


class TenantResolutionTests(TestCase):
    def setUp(self):
        self.tenant_a = Tenant.objects.create(name="Tenant A", slug="tenant-a")
        self.tenant_b = Tenant.objects.create(name="Tenant B", slug="tenant-b")
        TenantDomain.objects.create(tenant=self.tenant_a, domain="a.example")
        TenantDomain.objects.create(tenant=self.tenant_b, domain="b.example")

    def test_resolves_domain_to_tenant(self):
        request = RequestFactory().get("/api/games/public/current/", HTTP_HOST="a.example")
        self.assertEqual(resolve_tenant_from_request(request), self.tenant_a)

    def test_explicit_header_takes_priority_over_domain(self):
        request = RequestFactory().get(
            "/api/games/public/current/",
            HTTP_HOST="a.example",
            HTTP_X_TENANT_KEY="tenant-b",
        )
        self.assertEqual(resolve_tenant_from_request(request), self.tenant_b)

    @override_settings(DEBUG=False, TENANT_ALLOW_SINGLE_FALLBACK=False)
    def test_unknown_domain_does_not_fall_back_to_a_tenant(self):
        request = RequestFactory().get("/api/games/public/current/", HTTP_HOST="unknown.example")
        self.assertIsNone(resolve_tenant_from_request(request))

    def test_websocket_scope_uses_tenant_query_parameter(self):
        scope = {
            "type": "websocket",
            "headers": [(b"host", b"b.example")],
            "query_string": b"tenant=tenant-a",
        }
        self.assertEqual(resolve_tenant_from_scope(scope), self.tenant_a)

    def test_domain_is_normalized(self):
        domain = TenantDomain.objects.create(tenant=self.tenant_a, domain="  Mixed.Example.:443 ")
        self.assertEqual(domain.domain, "mixed.example")


class TenantScopedModelTests(TestCase):
    def setUp(self):
        self.tenant_a = Tenant.objects.create(name="Tenant A", slug="tenant-a")
        self.tenant_b = Tenant.objects.create(name="Tenant B", slug="tenant-b")

    def test_manager_only_returns_current_tenant_rows(self):
        with tenant_context(self.tenant_a):
            Agent.objects.create(name="A agent", whatsapp_number="+919000000001")
        with tenant_context(self.tenant_b):
            Agent.objects.create(name="B agent", whatsapp_number="+919000000002")

        with tenant_context(self.tenant_a):
            self.assertEqual(list(Agent.objects.values_list("name", flat=True)), ["A agent"])
            self.assertEqual(Agent.all_objects.count(), 2)

        with tenant_context(self.tenant_b):
            self.assertEqual(list(Agent.objects.values_list("name", flat=True)), ["B agent"])

    def test_save_assigns_current_tenant(self):
        with tenant_context(self.tenant_b):
            agent = Agent.objects.create(name="Scoped", whatsapp_number="+919000000003")
        self.assertEqual(agent.tenant_id, self.tenant_b.id)

    def test_save_without_context_and_multiple_tenants_is_rejected(self):
        with self.assertRaises(ValueError):
            Agent.objects.create(name="Orphan", whatsapp_number="+919000000004")

    def test_bulk_create_assigns_current_tenant(self):
        with tenant_context(self.tenant_a):
            Agent.objects.bulk_create(
                [
                    Agent(name="Bulk 1", whatsapp_number="+919000000005"),
                    Agent(name="Bulk 2", whatsapp_number="+919000000006"),
                ]
            )
        self.assertEqual(
            Agent.all_objects.filter(tenant=self.tenant_a).count(),
            2,
        )


class TenantVoiceIsolationTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(
            MEDIA_ROOT=self.temp_dir.name,
            MEDIA_URL="/media/",
        )
        self.settings_override.enable()
        self.tenant_a = Tenant.objects.create(
            name="Tenant A",
            slug="tenant-a",
            voice_overrides={"funny": "voice-a"},
            elevenlabs_pack_model_id="model-a",
            voice_pack_revision=3,
        )
        self.tenant_a.set_elevenlabs_api_key("key-a")
        self.tenant_a.save()
        self.tenant_b = Tenant.objects.create(
            name="Tenant B",
            slug="tenant-b",
            voice_overrides={"funny": "voice-b"},
        )

    def tearDown(self):
        self.settings_override.disable()
        self.temp_dir.cleanup()

    def test_voice_pack_config_is_tenant_specific(self):
        config_a = resolve_voice_pack("funny", tenant=self.tenant_a)
        config_b = resolve_voice_pack("funny", tenant=self.tenant_b)
        self.assertEqual(config_a.voice_id, "voice-a")
        self.assertEqual(config_b.voice_id, "voice-b")
        self.assertEqual(config_a.model_id, "model-a")
        self.assertNotEqual(config_a.hash_salt, config_b.hash_salt)

    def test_same_text_is_stored_separately_per_tenant(self):
        with patch(
            "common.services.voice_assets._generate_audio_bytes_with_elevenlabs",
            return_value=b"tenant-audio",
        ):
            url_a = get_or_create_voice(
                "shared_clip", "Same text", tenant=self.tenant_a, api_key="key-a"
            )
            url_b = get_or_create_voice(
                "shared_clip", "Same text", tenant=self.tenant_b, api_key="key-b"
            )

        self.assertIn(f"/tenant_{self.tenant_a.id}/", url_a)
        self.assertIn(f"/tenant_{self.tenant_b.id}/", url_b)
        self.assertNotEqual(url_a, url_b)
        self.assertEqual(VoiceAsset.all_objects.filter(key="shared_clip").count(), 2)
        self.assertEqual(
            get_existing_voice_urls({"shared_clip": "Same text"}, tenant=self.tenant_a),
            {"shared_clip": url_a},
        )
        self.assertEqual(
            get_existing_voice_urls({"shared_clip": "Same text"}, tenant=self.tenant_b),
            {"shared_clip": url_b},
        )
        self.assertFalse(Path(self.temp_dir.name, url_a.removeprefix("/media/")).samefile(
            Path(self.temp_dir.name, url_b.removeprefix("/media/"))
        ))

    def test_tenant_api_key_is_encrypted_at_rest(self):
        self.tenant_a.refresh_from_db()
        self.assertNotEqual(self.tenant_a.elevenlabs_api_key, "key-a")
        self.assertEqual(self.tenant_a.get_elevenlabs_api_key(), "key-a")

    def test_shared_voice_pack_is_reused_across_tenants_without_conflict(self):
        from common.services import generate_voice_pack, get_voice_pack_manifest

        tenant_c = Tenant.objects.create(name="Tenant C", slug="tenant-c")

        with patch.dict("os.environ", {"ELEVEN_API_KEY": "platform-key"}), patch(
            "common.services.voice_assets._generate_audio_bytes_with_elevenlabs",
            return_value=b"ID3-shared",
        ):
            for pack in ("funny_cartoon", "male_energetic", "royal_commander", "sports_commentator"):
                result = generate_voice_pack(pack, shared=True)
                self.assertEqual(result["failed"], [])
                self.assertEqual(result["generated"], result["total"])

        manifest_b = get_voice_pack_manifest("royal_commander", tenant=self.tenant_b)
        manifest_c = get_voice_pack_manifest("royal_commander", tenant=tenant_c)
        self.assertTrue(manifest_b["ready"])
        self.assertTrue(manifest_c["ready"])
        self.assertEqual(manifest_b["clips"], manifest_c["clips"])
        self.assertTrue(all("/voice_assets/shared/" in url for url in manifest_b["clips"].values()))

        # Overriding one pack on tenant_c leaves tenant_b using the shared pack unaffected.
        tenant_c.voice_overrides = {"royal_commander": "custom-voice-c"}
        tenant_c.save(update_fields=["voice_overrides"])
        manifest_c_override = get_voice_pack_manifest("royal_commander", tenant=tenant_c)
        manifest_b_after = get_voice_pack_manifest("royal_commander", tenant=self.tenant_b)
        self.assertFalse(manifest_c_override["ready"])
        self.assertTrue(manifest_b_after["ready"])


@override_settings(ALLOWED_HOSTS=["*"])
class TenantSessionIsolationTests(TestCase):
    def setUp(self):
        self.tenant_a = Tenant.objects.create(name="Tenant A", slug="tenant-a")
        self.tenant_b = Tenant.objects.create(name="Tenant B", slug="tenant-b")
        TenantDomain.objects.create(tenant=self.tenant_a, domain="a.example")
        TenantDomain.objects.create(tenant=self.tenant_b, domain="b.example")
        self.user = User.objects.create_user(
            username="tenant-a-admin",
            password="secret-pass",
            role="ADMIN",
            tenant=self.tenant_a,
        )

    def test_login_and_session_are_scoped_to_the_tenant(self):
        login_response = self.client.post(
            "/api/users/login/",
            {"username": self.user.username, "password": "secret-pass"},
            content_type="application/json",
            HTTP_HOST="a.example",
        )
        self.assertEqual(login_response.status_code, 200)
        self.assertTrue(login_response.json().get("success"))

        me_response = self.client.get("/api/users/me/", HTTP_HOST="a.example")
        self.assertEqual(me_response.status_code, 200)
        self.assertEqual(me_response.json()["username"], self.user.username)

        # The same cookie must not authenticate against another tenant.
        cross_tenant_response = self.client.get("/api/users/me/", HTTP_HOST="b.example")
        self.assertIn(cross_tenant_response.status_code, (401, 403))

    def test_user_cannot_log_in_to_another_tenant_domain(self):
        response = self.client.post(
            "/api/users/login/",
            {"username": self.user.username, "password": "secret-pass"},
            content_type="application/json",
            HTTP_HOST="b.example",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json().get("success"))


class TenantGameIsolationTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from games.models import Game

        self.Game = Game
        self.now = timezone.now()
        self.tenant_a = Tenant.objects.create(name="Tenant A", slug="tenant-a")
        self.tenant_b = Tenant.objects.create(name="Tenant B", slug="tenant-b")
        self.user_a = User.objects.create_user(
            username="admin-a", password="pass", role="ADMIN", tenant=self.tenant_a
        )
        self.user_b = User.objects.create_user(
            username="admin-b", password="pass", role="ADMIN", tenant=self.tenant_b
        )

    def _create_active_game(self, tenant, user, name):
        with tenant_context(tenant):
            return self.Game.objects.create(
                name=name,
                status=self.Game.Status.CREATED,
                game_datetime=self.now,
                ticket_price=100,
                total_ticket_limit=100,
                booking_status=self.Game.BookingStatus.OPEN,
                is_active=True,
                is_current=True,
                created_by=user,
            )

    def test_each_tenant_can_have_an_active_and_current_game(self):
        game_a = self._create_active_game(self.tenant_a, self.user_a, "A game")
        game_b = self._create_active_game(self.tenant_b, self.user_b, "B game")

        self.assertEqual(self.Game.all_objects.count(), 2)
        with tenant_context(self.tenant_a):
            self.assertEqual(list(self.Game.objects.values_list("id", flat=True)), [game_a.id])
        with tenant_context(self.tenant_b):
            self.assertEqual(list(self.Game.objects.values_list("id", flat=True)), [game_b.id])

    def test_fetching_another_tenants_game_is_not_possible(self):
        game_a = self._create_active_game(self.tenant_a, self.user_a, "A game")
        with tenant_context(self.tenant_b):
            self.assertFalse(self.Game.objects.filter(id=game_a.id).exists())

    def test_public_agents_endpoint_is_tenant_scoped(self):
        TenantDomain.objects.create(tenant=self.tenant_a, domain="agents-a.example")
        TenantDomain.objects.create(tenant=self.tenant_b, domain="agents-b.example")
        with tenant_context(self.tenant_a):
            Agent.objects.create(name="Agent Alpha", whatsapp_number="+919000000011", is_active=True)
        with tenant_context(self.tenant_b):
            Agent.objects.create(name="Agent Beta", whatsapp_number="+919000000022", is_active=True)

        with override_settings(ALLOWED_HOSTS=["*"]):
            res_a = self.client.get("/api/games/public/agents/", HTTP_HOST="agents-a.example")
            res_b = self.client.get("/api/games/public/agents/", HTTP_HOST="agents-b.example")

        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["name"] for item in res_a.json()], ["Agent Alpha"])
        self.assertEqual(res_b.status_code, 200)
        self.assertEqual([item["name"] for item in res_b.json()], ["Agent Beta"])
