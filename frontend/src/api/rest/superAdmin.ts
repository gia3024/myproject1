import { adminApiClient } from '@/api/rest/client'

export type TenantDomainItem = {
  id: number
  domain: string
  is_primary: boolean
  created_at: string
}

export type TenantAdminItem = {
  id: number
  username: string
  email: string
  role: string
  is_staff: boolean
  is_active: boolean
}

export type SuperAdminTenant = {
  id: number
  name: string
  slug: string
  is_active: boolean
  has_elevenlabs_api_key: boolean
  voice_pack_revision: number
  games_count: number
  domains: TenantDomainItem[]
  admins: TenantAdminItem[]
  created_at: string
  updated_at: string
}

export type CreateTenantPayload = {
  name: string
  slug: string
  domain?: string
  elevenlabs_api_key?: string
  is_active?: boolean
  admin_username?: string
  admin_password?: string
  admin_email?: string
}

export const fetchSuperAdminTenants = async (): Promise<SuperAdminTenant[]> => {
  const response = await adminApiClient.get<SuperAdminTenant[]>('/super-admin/tenants/')
  return response.data
}

export const createSuperAdminTenant = async (
  payload: CreateTenantPayload,
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.post<SuperAdminTenant>('/super-admin/tenants/', payload)
  return response.data
}

export const updateSuperAdminTenant = async (
  tenantId: number,
  payload: {
    name?: string
    is_active?: boolean
    elevenlabs_api_key?: string
    clear_api_key?: boolean
    voice_pack_revision?: number
  },
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.patch<SuperAdminTenant>(
    `/super-admin/tenants/${tenantId}/`,
    payload,
  )
  return response.data
}

export const deleteSuperAdminTenant = async (tenantId: number): Promise<void> => {
  await adminApiClient.delete(`/super-admin/tenants/${tenantId}/`)
}

export const addTenantDomain = async (
  tenantId: number,
  payload: { domain: string; is_primary?: boolean },
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.post<SuperAdminTenant>(
    `/super-admin/tenants/${tenantId}/domains/`,
    payload,
  )
  return response.data
}

export const removeTenantDomain = async (
  tenantId: number,
  domainId: number,
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.delete<SuperAdminTenant>(
    `/super-admin/tenants/${tenantId}/domains/${domainId}/`,
  )
  return response.data
}

export const createTenantAdmin = async (
  tenantId: number,
  payload: { username: string; password: string; email?: string },
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.post<SuperAdminTenant>(
    `/super-admin/tenants/${tenantId}/admins/`,
    payload,
  )
  return response.data
}

export const updateTenantAdmin = async (
  tenantId: number,
  userId: number,
  payload: { is_active?: boolean; password?: string },
): Promise<SuperAdminTenant> => {
  const response = await adminApiClient.patch<SuperAdminTenant>(
    `/super-admin/tenants/${tenantId}/admins/${userId}/`,
    payload,
  )
  return response.data
}
