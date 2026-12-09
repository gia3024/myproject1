from django.urls import path

from .super_admin_views import (
    SuperAdminTenantAdminCreateView,
    SuperAdminTenantAdminDetailView,
    SuperAdminTenantDetailView,
    SuperAdminTenantDomainCreateView,
    SuperAdminTenantDomainDetailView,
    SuperAdminTenantListCreateView,
)

urlpatterns = [
    path("tenants/", SuperAdminTenantListCreateView.as_view(), name="super-admin-tenant-list-create"),
    path("tenants/<int:tenant_id>/", SuperAdminTenantDetailView.as_view(), name="super-admin-tenant-detail"),
    path(
        "tenants/<int:tenant_id>/domains/",
        SuperAdminTenantDomainCreateView.as_view(),
        name="super-admin-tenant-domain-create",
    ),
    path(
        "tenants/<int:tenant_id>/domains/<int:domain_id>/",
        SuperAdminTenantDomainDetailView.as_view(),
        name="super-admin-tenant-domain-detail",
    ),
    path(
        "tenants/<int:tenant_id>/admins/",
        SuperAdminTenantAdminCreateView.as_view(),
        name="super-admin-tenant-admin-create",
    ),
    path(
        "tenants/<int:tenant_id>/admins/<int:user_id>/",
        SuperAdminTenantAdminDetailView.as_view(),
        name="super-admin-tenant-admin-detail",
    ),
]
