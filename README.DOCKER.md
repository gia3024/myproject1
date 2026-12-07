# Docker Workflows

This project now has two Docker modes without changing game logic:

- Local development: `docker-compose.dev.yml` (hot reload for backend and frontend).
- VPS hosting: `docker-compose.yml` (production stack with Nginx + Django + Celery + Postgres + Redis).

## Local Development

1. Create local dev env file (optional, defaults are already in compose):

```bash
cp .env.dev.example .env.dev
```

2. Start dev stack:

```bash
docker compose --env-file .env.dev -f docker-compose.dev.yml up --build
```

3. Access:

- Frontend (Vite): `http://localhost:5173`
- Backend API: `http://localhost:8000/api/`

### Local Recovery (Fix 502 / DB Auth Errors)

If you see `502 Bad Gateway` in frontend and backend logs show
`password authentication failed`, your local Postgres volume was created with older credentials.

Reset local dev state and recreate containers:

```bash
docker compose --env-file .env.dev -f docker-compose.dev.yml down -v
docker compose --env-file .env.dev -f docker-compose.dev.yml up --build
```

Important: for local development, run `docker-compose.dev.yml` (not `docker-compose.yml`).

Dev details:

- Backend runs with `uvicorn --reload`.
- Frontend runs with Vite + proxy (`/api`, `/ws`, `/media`, `/static`).
- Celery worker runs alongside backend so auto-calling/background tasks work.

## VPS Hosting (Production)

1. Prepare production env:

```bash
cp .env.vps.example .env
```

2. Edit `.env` with real values (`DJANGO_SECRET_KEY`, DB credentials, domain hosts/origins).

3. Start production stack:

```bash
docker compose --env-file .env -f docker-compose.yml up -d --build
```

4. Access app on `NGINX_PORT` (default `80`).

Production details:

- Nginx serves frontend build, proxies `/api` and `/ws` to Django ASGI.
- Static/media are shared via Docker volumes.
- Celery worker is included and uses the same Redis broker/database config.

## Voice Packs (ElevenLabs)

Gameplay audio uses pre-generated voice clips, not the browser's speech
synthesis. Clips are generated **per tenant** and stored independently, so two
customers never share files, keys, or voice settings.

Generate a tenant's packs once after provisioning it (and whenever the tenant's
revision or voice settings change):

```bash
# All packs for the default tenant
docker compose exec backend python manage.py generate_voice_packs --all

# All packs for one tenant, or every active tenant
docker compose exec backend python manage.py generate_voice_packs --tenant acme --all
docker compose exec backend python manage.py generate_voice_packs --all-tenants

# One pack, or force-regenerate after changing its voice
docker compose exec backend python manage.py generate_voice_packs --tenant acme --pack funny
docker compose exec backend python manage.py generate_voice_packs --tenant acme --pack funny --force

# Preview without calling ElevenLabs
docker compose exec backend python manage.py generate_voice_packs --tenant acme --all --dry-run
```

Requirements:

- Each tenant can store its own ElevenLabs key (encrypted at rest) with
  `manage_tenant --api-key ...`. If it has none, the platform `ELEVEN_API_KEY`
  from `.env` is used as a fallback.
- Clips are stored under `MEDIA_ROOT/voice_assets/tenant_<id>/` and served by
  Nginx with `Cache-Control: public, max-age=31536000, immutable`.
- Optional per-tenant voice overrides:
  `manage_tenant --slug acme --voice funny=<voice_id> --revision 2`.
- Bump the tenant revision after changing a voice or settings so clips
  regenerate.
- The frontend downloads and caches the selected pack automatically; the first
  call for an ungenerated clip falls back to server TTS, so generate packs
  before a live game.


## Multi-Tenancy (Multiple Client Domains)

One backend and one database serve every customer. Tenant-owned rows (agents,
games, tickets, claims, prizes, settings and voice assets) carry a tenant id and
are filtered automatically. Domain and API requests are mapped to a tenant by
`TenantDomain` or the `X-Tenant-Key` header.

1. Create a tenant and map its domains:

```bash
docker compose exec backend python manage.py manage_tenant \
  --slug acme --name "Acme Bingo" \
  --domain acme.example --domain www.acme.example \
  --api-key <elevenlabs-key> \
  --pack-model-id eleven_multilingual_v2 --revision 1
```

2. Point every client domain at the same stack (DNS + Nginx `server_name _` is
   already wildcard), then generate that tenant's voice packs:

```bash
docker compose exec backend python manage.py generate_voice_packs --tenant acme --all
```

3. Log in on the client's domain and create games/tickets as usual. Data from
other tenants is not visible or writable.

Notes:

- The existing single deployment is migrated into a tenant named `default`.
  Requests with an unmapped host fall back to it only while exactly one tenant
  exists, so existing installs keep working after upgrade.
- `TENANT_REQUIRE_RESOLUTION=True` (production default) rejects unknown hosts
  with `404` instead of exposing another tenant.
- `TENANT_DYNAMIC_HOSTS=True` lets new domains be added at runtime without
  editing `DJANGO_ALLOWED_HOSTS`; the middleware performs the real domain check.
- Django admin (`/admin`) is the platform console and is intentionally not
  tenant-filtered. Use the `Tenant` admin or `manage_tenant` to manage customers.
- If the frontend and API are on different hostnames, build the frontend with
  `VITE_TENANT_KEY=<slug>` (or set it in the dev Vite env). The recommended
  same-domain Nginx setup needs no header.
- Sessions are bound to a tenant; a cookie from one tenant cannot be replayed
  against another.

## Migrate Local State To VPS

To move your current local project status (database + media) to VPS:

1. Export local state:

```bash
./scripts/export-local-state.sh
```

2. Copy generated folder (inside `artifacts/`) to VPS:

```bash
scp -r artifacts/state-YYYYMMDD-HHMMSS user@your-vps:/opt/tambola/
```

3. On VPS, restore state into production stack:

```bash
./scripts/restore-vps-state.sh /opt/tambola/state-YYYYMMDD-HHMMSS
```

See `README.HOSTINGER.md` for the full Hostinger VPS workflow.

## Important HTTPS Note For VPS

`DJANGO_ENV=production` enforces secure cookies and HTTPS redirect. Use TLS in front of this stack (or terminate TLS at your edge proxy) and forward `X-Forwarded-Proto: https`.

If you must do a temporary HTTP-only smoke test, set these env vars to `False`:
`DJANGO_ENFORCE_HTTPS`, `DJANGO_FORCE_SECURE_COOKIES`, `DJANGO_ENABLE_HSTS`.

## Useful Commands

```bash
# Follow logs
docker compose -f docker-compose.dev.yml logs -f
docker compose -f docker-compose.yml logs -f

# Stop stacks
docker compose -f docker-compose.dev.yml down
docker compose -f docker-compose.yml down
```
