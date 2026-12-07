from django.contrib.auth.models import AbstractUser
from django.db import models

from common.models import Tenant


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        AGENT = "AGENT", "Agent"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.ADMIN)
    tenant = models.ForeignKey(
        Tenant,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="users",
    )

    def __str__(self) -> str:
        return self.username
