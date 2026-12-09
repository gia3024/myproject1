import { TENANT_KEY } from '@/config'

const TENANT_STORAGE_KEY = 'housie_tenant_key'

/**
 * Multi-tenant deployments can identify the tenant either by domain (the
 * preferred setup, handled server-side) or explicitly with this header when
 * the frontend and API live on different hostnames, or via ?tenant=<slug>
 * during multi-tenant testing/previews.
 */
export const getTenantKey = (): string => {
  if (typeof window !== 'undefined') {
    try {
      const params = new URLSearchParams(window.location.search)
      const fromQuery = String(params.get('tenant') || '').trim().toLowerCase()
      if (fromQuery) {
        window.sessionStorage.setItem(TENANT_STORAGE_KEY, fromQuery)
        return fromQuery
      }
      const fromStorage = String(window.sessionStorage.getItem(TENANT_STORAGE_KEY) || '')
        .trim()
        .toLowerCase()
      if (fromStorage) return fromStorage
    } catch {
      // Ignore storage/URL access errors in restricted contexts.
    }
  }
  return String(TENANT_KEY || '').trim()
}

export const tenantHeaders = (): Record<string, string> => {
  const key = getTenantKey()
  return key ? { 'X-Tenant-Key': key } : {}
}

export const withTenantQuery = (url: string): string => {
  const key = getTenantKey()
  if (!key) return url
  const separator = url.includes('?') ? '&' : '?'
  return `${url}${separator}tenant=${encodeURIComponent(key)}`
}
