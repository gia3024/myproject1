import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { fetchCurrentUser, logoutCurrentUser } from '@/api/rest/auth'
import { adminApiClient } from '@/api/rest/client'
import '../admin-login/AdminLogin.css'

const SuperAdminLogin = () => {
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const ensureCsrf = async () => {
    try {
      await adminApiClient.get('/users/csrf/')
    } catch {
      // Ignore CSRF bootstrap failures and let backend validation respond.
    }
  }

  const handleLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    setLoading(true)

    try {
      await ensureCsrf()
      const response = await adminApiClient.post('/users/login/', { username, password })

      if (response?.data?.success) {
        const currentUser = await fetchCurrentUser()
        if (!currentUser.is_superuser) {
          await logoutCurrentUser().catch(() => {})
          setError('Access denied. This portal is restricted to platform super admins.')
          return
        }
        navigate('/super-admin', { replace: true })
      } else {
        setError('Invalid credentials')
      }
    } catch (loginError) {
      let message = 'Invalid credentials'
      if (loginError && typeof loginError === 'object') {
        const typedError = loginError as {
          message?: string
          response?: { data?: { detail?: string } }
        }
        if (typedError.response?.data?.detail) {
          message = typedError.response.data.detail
        } else if (typeof typedError.message === 'string' && typedError.message) {
          message = typedError.message
        }
      }
      setError(message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="admin-login-page">
      <section className="admin-login-panel">
        <div className="admin-login-hero">
          <p className="admin-login-kicker">Platform Owner Portal</p>
          <h1>
            Manage
            <span> Clients & Domains </span>
            securely.
          </h1>
          <p className="admin-login-subtitle">
            Register tenant clients, assign custom domains, and provision client admin accounts.
          </p>
          <div className="admin-login-badges">
            <span>Multi-Tenant</span>
            <span>Domain Routing</span>
            <span>Client Admins</span>
          </div>
        </div>
        <form onSubmit={handleLogin} className="admin-login-form">
          <div className="admin-login-form-head">
            <h2>Super Admin Login</h2>
            <p>Sign in with your platform superuser credentials.</p>
          </div>
          <label className="admin-login-field">
            <span>Username</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Enter superuser username"
              autoComplete="username"
            />
          </label>
          <label className="admin-login-field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="Enter superuser password"
              autoComplete="current-password"
            />
          </label>
          <button type="submit" className="admin-login-submit" disabled={loading}>
            {loading ? 'Logging in...' : 'Login to Super Admin'}
          </button>
          {error ? <div className="admin-login-error">{error}</div> : null}
        </form>
      </section>
    </main>
  )
}

export default SuperAdminLogin
