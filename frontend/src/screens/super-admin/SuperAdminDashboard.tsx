import { useCallback, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { logoutCurrentUser } from '@/api/rest/auth'
import {
  addTenantDomain,
  createSuperAdminTenant,
  createTenantAdmin,
  deleteSuperAdminTenant,
  fetchSuperAdminTenants,
  removeTenantDomain,
  updateSuperAdminTenant,
  updateTenantAdmin,
  type SuperAdminTenant,
} from '@/api/rest/superAdmin'
import './SuperAdminDashboard.css'

const toSlug = (value: string): string =>
  value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)

const readError = (error: unknown, fallback: string): string => {
  if (error && typeof error === 'object' && 'response' in error) {
    const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail.trim()
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

const SuperAdminDashboard = () => {
  const navigate = useNavigate()
  const [tenants, setTenants] = useState<SuperAdminTenant[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [search, setSearch] = useState('')

  // Create tenant form state
  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [slugTouched, setSlugTouched] = useState(false)
  const [domain, setDomain] = useState('')
  const [elevenLabsKey, setElevenLabsKey] = useState('')
  const [adminUsername, setAdminUsername] = useState('')
  const [adminPassword, setAdminPassword] = useState('')
  const [adminEmail, setAdminEmail] = useState('')
  const [creating, setCreating] = useState(false)

  // Per-tenant inline action inputs
  const [domainInputs, setDomainInputs] = useState<Record<number, string>>({})
  const [adminForms, setAdminForms] = useState<
    Record<number, { username: string; password: string; email: string }>
  >({})
  const [busyTenantId, setBusyTenantId] = useState<number | null>(null)

  const loadTenants = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const list = await fetchSuperAdminTenants()
      setTenants(list)
    } catch (err) {
      setError(readError(err, 'Unable to load clients.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadTenants()
  }, [loadTenants])

  const replaceTenant = (updated: SuperAdminTenant) => {
    setTenants((prev) => prev.map((t) => (t.id === updated.id ? updated : t)))
  }

  const handleCreateTenant = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    setNotice('')
    setCreating(true)
    try {
      const created = await createSuperAdminTenant({
        name: name.trim(),
        slug: (slug.trim() || toSlug(name)).toLowerCase(),
        domain: domain.trim() || undefined,
        elevenlabs_api_key: elevenLabsKey.trim() || undefined,
        admin_username: adminUsername.trim() || undefined,
        admin_password: adminPassword || undefined,
        admin_email: adminEmail.trim() || undefined,
      })
      setTenants((prev) => [...prev, created])
      setNotice(`Client "${created.name}" (${created.slug}) created.`)
      setName('')
      setSlug('')
      setSlugTouched(false)
      setDomain('')
      setElevenLabsKey('')
      setAdminUsername('')
      setAdminPassword('')
      setAdminEmail('')
    } catch (err) {
      setError(readError(err, 'Unable to create client.'))
    } finally {
      setCreating(false)
    }
  }

  const handleToggleTenantActive = async (tenant: SuperAdminTenant) => {
    setBusyTenantId(tenant.id)
    setError('')
    setNotice('')
    try {
      const updated = await updateSuperAdminTenant(tenant.id, { is_active: !tenant.is_active })
      replaceTenant(updated)
      setNotice(`Client "${updated.name}" is now ${updated.is_active ? 'active' : 'inactive'}.`)
    } catch (err) {
      setError(readError(err, 'Unable to update client status.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleDeleteTenant = async (tenant: SuperAdminTenant) => {
    if (!window.confirm(`Delete client "${tenant.name}" (${tenant.slug}) and all its data?`)) {
      return
    }
    setBusyTenantId(tenant.id)
    setError('')
    setNotice('')
    try {
      await deleteSuperAdminTenant(tenant.id)
      setTenants((prev) => prev.filter((t) => t.id !== tenant.id))
      setNotice(`Client "${tenant.name}" deleted.`)
    } catch (err) {
      setError(readError(err, 'Unable to delete client.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleAddDomain = async (tenantId: number) => {
    const raw = String(domainInputs[tenantId] ?? '').trim()
    if (!raw) return
    setBusyTenantId(tenantId)
    setError('')
    setNotice('')
    try {
      const updated = await addTenantDomain(tenantId, { domain: raw })
      replaceTenant(updated)
      setDomainInputs((prev) => ({ ...prev, [tenantId]: '' }))
      setNotice(`Domain "${raw}" added to ${updated.name}.`)
    } catch (err) {
      setError(readError(err, 'Unable to add domain.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleRemoveDomain = async (tenantId: number, domainId: number, domainName: string) => {
    if (!window.confirm(`Remove domain "${domainName}"?`)) return
    setBusyTenantId(tenantId)
    setError('')
    setNotice('')
    try {
      const updated = await removeTenantDomain(tenantId, domainId)
      replaceTenant(updated)
      setNotice(`Domain "${domainName}" removed.`)
    } catch (err) {
      setError(readError(err, 'Unable to remove domain.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleCreateAdmin = async (tenantId: number) => {
    const form = adminForms[tenantId] ?? { username: '', password: '', email: '' }
    if (!form.username.trim() || !form.password) {
      setError('Admin username and password are required.')
      return
    }
    setBusyTenantId(tenantId)
    setError('')
    setNotice('')
    try {
      const updated = await createTenantAdmin(tenantId, {
        username: form.username.trim(),
        password: form.password,
        email: form.email.trim() || undefined,
      })
      replaceTenant(updated)
      setAdminForms((prev) => ({ ...prev, [tenantId]: { username: '', password: '', email: '' } }))
      setNotice(`Admin user "${form.username.trim()}" added to ${updated.name}.`)
    } catch (err) {
      setError(readError(err, 'Unable to add admin user.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleToggleAdminActive = async (tenantId: number, userId: number, currentActive: boolean) => {
    setBusyTenantId(tenantId)
    setError('')
    setNotice('')
    try {
      const updated = await updateTenantAdmin(tenantId, userId, { is_active: !currentActive })
      replaceTenant(updated)
    } catch (err) {
      setError(readError(err, 'Unable to update admin user.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const handleResetAdminPassword = async (tenantId: number, userId: number, username: string) => {
    const nextPassword = window.prompt(`Enter new password for ${username}`)
    if (!nextPassword) return
    setBusyTenantId(tenantId)
    setError('')
    setNotice('')
    try {
      const updated = await updateTenantAdmin(tenantId, userId, { password: nextPassword })
      replaceTenant(updated)
      setNotice(`Password updated for "${username}".`)
    } catch (err) {
      setError(readError(err, 'Unable to update password.'))
    } finally {
      setBusyTenantId(null)
    }
  }

  const filteredTenants = useMemo(() => {
    const query = search.trim().toLowerCase()
    if (!query) return tenants
    return tenants.filter((t) => {
      const domainMatch = t.domains.some((d) => d.domain.toLowerCase().includes(query))
      return (
        t.name.toLowerCase().includes(query) ||
        t.slug.toLowerCase().includes(query) ||
        domainMatch
      )
    })
  }, [search, tenants])

  return (
    <main className="sa-page">
      <header className="sa-header">
        <div>
          <p className="sa-kicker">Platform Control</p>
          <h1>Super Admin — Client & Domain Manager</h1>
        </div>
        <div className="sa-header-actions">
          <button type="button" className="sa-btn sa-btn--ghost" onClick={() => navigate('/admin')}>
            Admin Dashboard
          </button>
          <button
            type="button"
            className="sa-btn sa-btn--danger"
            onClick={() => void logoutCurrentUser().then(() => navigate('/super-admin/login', { replace: true }))}
          >
            Logout
          </button>
        </div>
      </header>

      {error ? <div className="sa-banner sa-banner--error">{error}</div> : null}
      {notice ? <div className="sa-banner sa-banner--success">{notice}</div> : null}

      <section className="sa-card">
        <h2>Register New Client</h2>
        <form className="sa-form" onSubmit={(e) => void handleCreateTenant(e)}>
          <div className="sa-form-grid">
            <label>
              Client Name *
              <input
                value={name}
                onChange={(e) => {
                  const val = e.target.value
                  setName(val)
                  if (!slugTouched) setSlug(toSlug(val))
                }}
                placeholder="Acme Housie"
                required
              />
            </label>
            <label>
              Tenant Slug *
              <input
                value={slug}
                onChange={(e) => {
                  setSlugTouched(true)
                  setSlug(e.target.value)
                }}
                placeholder="acme"
                required
              />
            </label>
            <label>
              Primary Domain
              <input
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                placeholder="bingo.acme.com"
              />
            </label>
            <label>
              ElevenLabs API Key (optional)
              <input
                type="password"
                value={elevenLabsKey}
                onChange={(e) => setElevenLabsKey(e.target.value)}
                placeholder="xi-..."
              />
            </label>
            <label>
              Initial Admin Username
              <input
                value={adminUsername}
                onChange={(e) => setAdminUsername(e.target.value)}
                placeholder="acme_admin"
              />
            </label>
            <label>
              Initial Admin Password
              <input
                type="password"
                value={adminPassword}
                onChange={(e) => setAdminPassword(e.target.value)}
                placeholder="Strong password"
              />
            </label>
            <label>
              Initial Admin Email (optional)
              <input
                type="email"
                value={adminEmail}
                onChange={(e) => setAdminEmail(e.target.value)}
                placeholder="admin@acme.com"
              />
            </label>
          </div>
          <button type="submit" className="sa-btn sa-btn--primary" disabled={creating}>
            {creating ? 'Creating Client...' : 'Register Client'}
          </button>
        </form>
      </section>

      <section className="sa-card">
        <div className="sa-list-head">
          <h2>Clients ({filteredTenants.length})</h2>
          <input
            className="sa-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name, slug, or domain..."
          />
        </div>

        {loading ? <p>Loading clients...</p> : null}

        <div className="sa-tenant-list">
          {filteredTenants.map((tenant) => {
            const busy = busyTenantId === tenant.id
            const adminForm = adminForms[tenant.id] ?? { username: '', password: '', email: '' }
            return (
              <article key={tenant.id} className="sa-tenant-card">
                <div className="sa-tenant-top">
                  <div>
                    <h3>
                      {tenant.name} <span className="sa-slug">({tenant.slug})</span>
                    </h3>
                    <div className="sa-meta">
                      <span className={`sa-pill ${tenant.is_active ? 'ok' : 'off'}`}>
                        {tenant.is_active ? 'Active' : 'Inactive'}
                      </span>
                      <span className="sa-pill">{tenant.games_count} games</span>
                      <span className="sa-pill">
                        Voice key: {tenant.has_elevenlabs_api_key ? 'Set' : 'Platform/None'}
                      </span>
                    </div>
                  </div>
                  <div className="sa-tenant-actions">
                    {tenant.slug !== 'default' && (
                      <>
                        <button
                          type="button"
                          className="sa-btn sa-btn--ghost"
                          disabled={busy}
                          onClick={() => void handleToggleTenantActive(tenant)}
                        >
                          {tenant.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                        <button
                          type="button"
                          className="sa-btn sa-btn--danger"
                          disabled={busy}
                          onClick={() => void handleDeleteTenant(tenant)}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </div>

                <div className="sa-subsection">
                  <h4>Domains</h4>
                  <ul className="sa-chip-list">
                    {tenant.domains.length === 0 ? (
                      <li className="sa-muted">No domains mapped yet.</li>
                    ) : (
                      tenant.domains.map((d) => (
                        <li key={d.id} className="sa-domain-chip">
                          <span>
                            {d.domain}
                            {d.is_primary ? ' (primary)' : ''}
                          </span>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleRemoveDomain(tenant.id, d.id, d.domain)}
                            aria-label={`Remove ${d.domain}`}
                          >
                            ✕
                          </button>
                        </li>
                      ))
                    )}
                  </ul>
                  <div className="sa-inline-add">
                    <input
                      value={domainInputs[tenant.id] ?? ''}
                      onChange={(e) =>
                        setDomainInputs((prev) => ({ ...prev, [tenant.id]: e.target.value }))
                      }
                      placeholder="Add domain (e.g. play.client.com)"
                    />
                    <button
                      type="button"
                      className="sa-btn sa-btn--primary"
                      disabled={busy || !(domainInputs[tenant.id] ?? '').trim()}
                      onClick={() => void handleAddDomain(tenant.id)}
                    >
                      Add Domain
                    </button>
                  </div>
                </div>

                <div className="sa-subsection">
                  <h4>Client Admins</h4>
                  {tenant.admins.length === 0 ? (
                    <p className="sa-muted">No admin users assigned yet.</p>
                  ) : (
                    <div className="sa-admin-list">
                      {tenant.admins.map((u) => (
                        <div key={u.id} className="sa-admin-row">
                          <span>
                            <strong>{u.username}</strong> ({u.role}) —{' '}
                            {u.is_active ? 'Active' : 'Disabled'}
                          </span>
                          <div className="sa-admin-row-actions">
                            <button
                              type="button"
                              className="sa-btn sa-btn--ghost"
                              disabled={busy}
                              onClick={() => void handleResetAdminPassword(tenant.id, u.id, u.username)}
                            >
                              Reset Password
                            </button>
                            <button
                              type="button"
                              className="sa-btn sa-btn--ghost"
                              disabled={busy}
                              onClick={() =>
                                void handleToggleAdminActive(tenant.id, u.id, u.is_active)
                              }
                            >
                              {u.is_active ? 'Disable' : 'Enable'}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="sa-inline-admin-add">
                    <input
                      value={adminForm.username}
                      onChange={(e) =>
                        setAdminForms((prev) => ({
                          ...prev,
                          [tenant.id]: { ...adminForm, username: e.target.value },
                        }))
                      }
                      placeholder="New admin username"
                    />
                    <input
                      type="password"
                      value={adminForm.password}
                      onChange={(e) =>
                        setAdminForms((prev) => ({
                          ...prev,
                          [tenant.id]: { ...adminForm, password: e.target.value },
                        }))
                      }
                      placeholder="Password"
                    />
                    <input
                      type="email"
                      value={adminForm.email}
                      onChange={(e) =>
                        setAdminForms((prev) => ({
                          ...prev,
                          [tenant.id]: { ...adminForm, email: e.target.value },
                        }))
                      }
                      placeholder="Email (optional)"
                    />
                    <button
                      type="button"
                      className="sa-btn sa-btn--primary"
                      disabled={busy || !adminForm.username.trim() || !adminForm.password}
                      onClick={() => void handleCreateAdmin(tenant.id)}
                    >
                      Add Admin
                    </button>
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      </section>
    </main>
  )
}

export default SuperAdminDashboard
