# Financial System

## Overview

The Financial System is the licensing/launcher hub for a multi-system platform.
**Keycloak** (`~/Projects/idp`) owns identity (passwords, MFA, Microsoft Entra).
This Hub stores only local RBAC / membership (`role`, `organization`, `is_active`)
keyed by Keycloak’s immutable `sub` (`User.keycloak_id`).

## Architecture

### Core Components

1. **Django Backend**
   - Local user RBAC, organization, and licensing
   - OIDC exchange (strict allowlist by `sub` / email bind)
   - Keycloak Admin API sync for create/enable/disable
   - Authorization-only internal API for optional token mappers
   - Audit logging

2. **React Frontend** (`/frontend`)
   - Keycloak SSO login UI
   - System launcher with SSO redirects
   - Break-glass emergency access support

3. **Keycloak** (`~/Projects/idp`)
   - Native user store (no User Storage SPI)
   - Optional live-claim protocol mappers (soft-skip)
   - `financial-admin` service account for Hub provisioning

### Data Model

- **User**: Local membership with `keycloak_id`, role, organization; local passwords only for break-glass platform admins
- **ClientOrganization**: Client organizations that license systems
- **SystemLicense**: System licenses per organization
- **AuditLog**: Immutable audit trail

## Deployment

### Environment Variables

See `.env.example` for all available variables:

- `AUTH_MODE`: `keycloak` (SSO) or `native` (standalone)
- `DATABASE_URL`: PostgreSQL connection string
- `FINANCIAL_INTERNAL_IDP_API_KEY`: Shared secret for mapper authorization API
- `KEYCLOAK_ADMIN_CLIENT_SECRET`: Secret for `financial-admin` Admin REST client
- `FRONTEND_URL`: Frontend URL for redirects

### Docker Services

```bash
# Start all services
docker-compose up -d

# Start specific services
docker-compose up -d db redis backend
```

Services:
- `db`: PostgreSQL (port 5433)
- `redis`: Redis (port 6380)
- `financial-backend`: Django/Daphne (port 8001) on `idp-network`
- `frontend`: React/Vite (port 3001)

## Keycloak Integration

Keycloak is the identity source of truth. Hub login resolves `claims.sub` →
`User.keycloak_id` (falling back to email bind on first match). Unknown users
are **denied** (strict allowlist — no JIT local create).

### Provisioning

1. Create/disable users in Django admin (or future Hub UI) — syncs to Keycloak
   via Admin REST (`KEYCLOAK_ADMIN_CLIENT_ID` / `KEYCLOAK_ADMIN_CLIENT_SECRET`).
2. One-time migration: `python manage.py sync_users_to_keycloak`
   (does **not** import Django password hashes; sets `UPDATE_PASSWORD` unless
   `--skip-required-actions`).
3. Microsoft Entra users may be auto-created in Keycloak; Hub access still
   requires a pre-provisioned local User row.

### Authorization API (mapper enrichment)

`/api/v1/internal/idp/` (`Authorization: Bearer <FINANCIAL_INTERNAL_IDP_API_KEY>`):

- `GET /users/{id}/authorization/` and `GET /users/authorization/?email=` /
  `?keycloak_id=` — `financial_role`, `organization_id`, `is_staff`, `enabled`
- Former SPI CRUD / password endpoints return **410 Gone**

### Configuration

1. Set mapper secret in both `financial-system/.env` and `idp/.env`
2. Set `KEYCLOAK_ADMIN_CLIENT_SECRET` to match `financial-admin` in `idp-dev`
3. Join `idp-network` so `keycloak:8080` resolves

## Launcher System

### System Access Flow

1. User logs into financial system (Keycloak or native)
2. Launcher displays licensed systems for user's organization
3. User clicks a system
4. System checks:
   - Organization has license for system
   - User has role provisioned in system
5. If both checks pass, SSO redirect to target system
6. If checks fail, display appropriate error message

### Access States

- **Licensed + Provisioned**: Access granted; browser goes to the product origin (DMS `http://localhost:3000`)
- **Licensed + Not Provisioned**: Card stays visible; click is a no-op with “not provisioned… Contact your administrator”
- **Not Licensed**: System does not appear in the launcher

## Break-Glass Access

Emergency native authentication for platform administrators when Keycloak is unavailable.

### Access Route

```
http://localhost:8001/operations/console
```

### Security Features

- Intentionally obfuscated URL
- Restricted to platform admins in keycloak mode
- Distinct audit logging
- Full session management

See `BREAK_GLASS_README.md` for complete documentation.

## API Endpoints

### Public API

- `GET /api/v1/config/` - Public configuration (auth_mode, etc.)
- `POST /api/v1/auth/login/` - Native login (initiates OTP)
- `POST /api/v1/auth/verify-otp/` - OTP verification
- `GET /api/v1/auth/me/` - Current user info
- `POST /api/v1/token/refresh/` - JWT refresh

### Launcher API

- `GET /api/v1/launcher/systems/` - List licensed systems
- `POST /api/v1/launcher/sso/<system>/` - Initiate SSO redirect

### Internal authorization API

Mounted at `/api/v1/internal/idp/` with bearer `FINANCIAL_INTERNAL_IDP_API_KEY`.
Authorization lookup only — see Keycloak Integration above.

## Development

### Backend Development

```bash
# Run migrations
docker-compose exec backend python manage.py migrate

# Create superuser
docker-compose exec backend python manage.py createsuperuser

# Access Django shell
docker-compose exec backend python manage.py shell
```

### Frontend Development

```bash
# Install dependencies
cd frontend
npm install

# Start dev server
npm run dev

# Build for production
npm run build
```

## Audit Events

All significant events are logged in the audit log:

- Authentication events (login, login_failed, break_glass_login)
- User lifecycle (created, updated, deleted, activated, deactivated)
- Licensing events (license_granted, license_revoked)
- System role events (role_granted, role_revoked)
- SSO events (system_access_granted, system_access_denied)

## Cutover notes (Keycloak as identity SoT)

1. `openssl rand -hex 32` → mapper secrets + `KEYCLOAK_ADMIN_CLIENT_SECRET` (match `idp` realm `financial-admin`).
2. `docker compose down -v && up --build` in `~/Projects/idp` (drops old User Federation).
3. Start financial-system on `idp-network`; run migrations; `sync_users_to_keycloak`.
4. Login `financial-client` at `:3001` → launcher → DMS when provisioned.
5. Break-glass: `http://localhost:8001/operations/console` for platform admins when Keycloak is down.
6. IDM/DMS full `sub` cutover is a separate pass; DMS remains a relying party.

## Security Considerations

- All internal IDP endpoints protected by shared secret
- Authentication classes explicitly set to empty on internal views
- Break-glass URL intentionally obfuscated
- Audit logging for all authentication events
- Session management with JWT tokens
- Proper CORS configuration

## Troubleshooting

### Database Connection Issues

- Verify PostgreSQL is running: `docker-compose ps db`
- Check DATABASE_URL in .env
- Ensure network connectivity between containers

### Keycloak / SSO Issues

- Verify `KEYCLOAK_ADMIN_CLIENT_SECRET` matches `financial-admin` in idp-dev
- Confirm local `User.keycloak_id` / email allowlist row exists (strict)
- Mapper soft-skips if Hub is down — check Hub OIDC exchange errors instead
- Review Keycloak logs for Admin API / broker login failures

### Frontend Build Issues

- Clear node_modules: `rm -rf node_modules && npm install`
- Check Vite configuration
- Verify API base URL in environment

## Contact

For issues or questions:
- Platform operations team
- Review audit logs for troubleshooting
- Check Keycloak admin console for users / Microsoft IdP status





Note on Keycloak configuration: For monitorSession to detect cross-client logouts, the Keycloak realm needs the "Session" tab → check_session_iframe_supported enabled (it is by default in Keycloak 18+). No extra admin console changes are required. The id_token_hint on signoutRedirect triggers front-channel logout to other clients if you later register front-channel logout URLs in Keycloak admin — optional but adds an extra guarantee layer.