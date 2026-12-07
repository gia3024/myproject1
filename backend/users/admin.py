from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "tenant", "role", "is_staff", "is_superuser", "is_active")
    list_filter = ("tenant", "role", "is_staff", "is_superuser", "is_active")
    search_fields = ("username", "email", "tenant__name", "tenant__slug")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Tenancy & Role", {"fields": ("tenant", "role")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Tenancy & Role", {"fields": ("tenant", "role")}),
    )
