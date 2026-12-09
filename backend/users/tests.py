from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from common.models import Tenant


class UserRegistrationPermissionTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.tenant = Tenant.objects.filter(slug="default").first() or Tenant.objects.create(
            name="Default", slug="default", is_active=True
        )
        self.admin_user = user_model.objects.create_user(
            username="reg-admin",
            password="pass1234",
            role="ADMIN",
            is_staff=True,
            tenant=self.tenant,
        )
        self.agent_user = user_model.objects.create_user(
            username="reg-agent",
            password="pass1234",
            role="AGENT",
            is_staff=False,
            tenant=self.tenant,
        )

    def test_anonymous_cannot_register_admin(self):
        response = self.client.post(
            "/api/users/register/",
            {"username": "hacker", "password": "secret", "role": "ADMIN"},
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))

    def test_non_admin_cannot_register_user(self):
        self.client.force_authenticate(user=self.agent_user)
        response = self.client.post(
            "/api/users/register/",
            {"username": "hacker2", "password": "secret", "role": "ADMIN"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_register_tenant_user(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.post(
            "/api/users/register/",
            {"username": "new-staff", "password": "strong-password-123", "role": "AGENT"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        created = get_user_model().objects.get(username="new-staff")
        self.assertEqual(created.tenant_id, self.tenant.id)
        self.assertEqual(created.role, "AGENT")
