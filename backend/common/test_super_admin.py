from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from common.models import Tenant, TenantDomain


@override_settings(ALLOWED_HOSTS=["*"])
class SuperAdminApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.default_tenant = Tenant.objects.filter(slug="default").first() or Tenant.objects.create(
            name="Default", slug="default", is_active=True
        )
        self.superuser = user_model.objects.create_superuser(
            username="platform-root",
            email="root@example.com",
            password="root-password-123",
        )
        self.tenant_admin = user_model.objects.create_user(
            username="tenant-only-admin",
            password="admin-password-123",
            role="ADMIN",
            is_staff=True,
            is_superuser=False,
            tenant=self.default_tenant,
        )

    def test_anonymous_and_tenant_admin_are_blocked(self):
        anon_res = self.client.get("/api/super-admin/tenants/")
        self.assertIn(anon_res.status_code, (401, 403))

        self.client.force_authenticate(user=self.tenant_admin)
        admin_res = self.client.get("/api/super-admin/tenants/")
        self.assertEqual(admin_res.status_code, 403)

        create_res = self.client.post(
            "/api/super-admin/tenants/",
            {"name": "Acme", "slug": "acme"},
            format="json",
        )
        self.assertEqual(create_res.status_code, 403)

    def test_superuser_can_onboard_client_domain_and_admin_and_login_works(self):
        self.client.force_authenticate(user=self.superuser)

        create_res = self.client.post(
            "/api/super-admin/tenants/",
            {
                "name": "Acme Housie",
                "slug": "acme",
                "domain": "bingo.acme.example",
                "admin_username": "acme_admin",
                "admin_password": "acme-password-123",
                "admin_email": "admin@acme.example",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        data = create_res.json()
        self.assertEqual(data["slug"], "acme")
        self.assertEqual(len(data["domains"]), 1)
        self.assertEqual(data["domains"][0]["domain"], "bingo.acme.example")
        self.assertTrue(data["domains"][0]["is_primary"])
        self.assertEqual([a["username"] for a in data["admins"]], ["acme_admin"])

        tenant_id = data["id"]

        # Add a secondary domain
        add_domain_res = self.client.post(
            f"/api/super-admin/tenants/{tenant_id}/domains/",
            {"domain": "www.acme.example"},
            format="json",
        )
        self.assertEqual(add_domain_res.status_code, 201)
        domains = [d["domain"] for d in add_domain_res.json()["domains"]]
        self.assertIn("www.acme.example", domains)

        # Verify the newly created tenant admin can log in on the new client domain
        self.client.force_authenticate(user=None)
        login_res = self.client.post(
            "/api/users/login/",
            {"username": "acme_admin", "password": "acme-password-123"},
            format="json",
            HTTP_HOST="bingo.acme.example",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertTrue(login_res.json().get("success"))

        # Verify the tenant admin cannot log in on the default tenant domain
        self.client.logout()
        cross_login_res = self.client.post(
            "/api/users/login/",
            {"username": "acme_admin", "password": "acme-password-123"},
            format="json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(cross_login_res.status_code, 400)

    def test_superuser_can_remove_domain_and_toggle_tenant_status(self):
        self.client.force_authenticate(user=self.superuser)
        tenant = Tenant.objects.create(name="Beta", slug="beta", is_active=True)
        dom = TenantDomain.objects.create(tenant=tenant, domain="beta.example", is_primary=True)

        del_res = self.client.delete(f"/api/super-admin/tenants/{tenant.id}/domains/{dom.id}/")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.json()["domains"], [])

        patch_res = self.client.patch(
            f"/api/super-admin/tenants/{tenant.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertFalse(patch_res.json()["is_active"])
