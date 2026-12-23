<!-- confluence-page-id: 1802338327 -->
<!-- confluence-space-key: PUBDOC -->

## Environment Variables

All configuration is done via environment variables, either directly or through Helm values.

### Required Secrets

These must be provided via Kubernetes secrets:

| Variable | Description | Format |
|----------|-------------|--------|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql://user:pass@host:5432/db` |
| `MICROSOFT_CLIENT_SECRET` | Entra app client secret | String from Azure portal |
| `AUTH_HMAC_SECRET` | JWT signing key | 64-character hex string |
| `ENCRYPTION_KEY` | Token encryption key | 64-character hex string |

### Application Configuration

Set via `mcpConfig.app` in Helm values:

| Variable | Helm Path | Default | Description |
|----------|-----------|---------|-------------|
| `SELF_URL` | `mcpConfig.app.selfUrl` | (required) | Public URL of the MCP server |

### Microsoft Configuration

Set via `mcpConfig.microsoft` in Helm values:

| Variable | Helm Path | Default | Description |
|----------|-----------|---------|-------------|
| `MICROSOFT_CLIENT_ID` | `mcpConfig.microsoft.clientId` | (required) | Entra app client ID |
| `MICROSOFT_SIGN_IN_TENANT_ID` | `mcpConfig.microsoft.signInTenantId` | `common` | Sign-in tenant ID the OAuth login should open. Set a GUID when sign-in must use the Enterprise Application (service principal) in a foreign tenant. Leave as `common` when users choose their directory at login. Independent of `clientId`/`clientSecret`; not the tenant that owns the app registration |
| `MICROSOFT_ADMIN_CONSENT_REDIRECT_URI` | `mcpConfig.microsoft.adminConsentRedirectUri` | `https://www.unique.ai/setup/consent-completed/entra-id` | Where Microsoft Entra sends a tenant admin after they grant admin consent through `/admin/consent`. Must be registered as a redirect URI on the app registration |

### Authentication Configuration

Set via `mcpConfig.auth` in Helm values:

| Variable | Helm Path | Default | Description |
|----------|-----------|---------|-------------|
| `AUTH_ACCESS_TOKEN_EXPIRES_IN_SECONDS` | `mcpConfig.auth.accessTokenExpiresInSeconds` | `60` | MCP access token TTL |
| `AUTH_REFRESH_TOKEN_EXPIRES_IN_SECONDS` | `mcpConfig.auth.refreshTokenExpiresInSeconds` | `2592000` | MCP refresh token TTL (30 days) |
| `AUTH_DISABLE_RATE_LIMITING` | `mcpConfig.auth.disableRateLimiting` | `false` | Emergency switch: skip the rate limit on every OAuth route. Leave off unless rate limiting itself is suspected in an incident |

### Runtime Configuration

Set via `server.env` in Helm values:

| Variable | Default | Description |
|----------|---------|-------------|
| `LOG_LEVEL` | `info` | Log level: `debug`, `info`, `warn`, `error` |
| `MAX_HEAP_MB` | `1920` | Node.js max heap size |
| `NODE_ENV` | `production` | Node environment |

## Helm Values Reference

### Full Example

```yaml
server:
  # Environment variables from secrets
  envVars:
    - secretRef:
        name: teams-mcp-secrets

  # Static environment variables
  env:
    LOG_LEVEL: info
    MAX_HEAP_MB: 1920
    NODE_ENV: production

  # Resource limits
  resources:
    limits:
      memory: 2048Mi
    requests:
      cpu: 1
      memory: 1984Mi

  volumes:
    - name: tmp
      emptyDir:
        sizeLimit: 64Mi
  volumeMounts:
    - name: tmp
      mountPath: /tmp

# Application configuration
mcpConfig:
  enabled: true

  app:
    selfUrl: https://teams.mcp.example.com

  microsoft:
    clientId: "12345678-1234-1234-1234-123456789012"
    # signInTenantId: common  # optional; set a foreign-tenant GUID to pin login to that service principal

  auth:
    accessTokenExpiresInSeconds: 60
    refreshTokenExpiresInSeconds: 2592000

# Ingress is disabled by default - traffic routed via Kong Gateway
ingress:
  enabled: false

# Monitoring
grafana:
  dashboard:
    enabled: true
    folder: mcp-servers
```

## Database Configuration

### Connection String Format

```
postgresql://username:password@hostname:port/database?sslmode=require
```

### Special characters in the database password

`DATABASE_URL` is a URL, so percent-encode the username and password in it. Leave the database name as it is: `pg` does not decode reserved characters in it, so an encoded name fails with "database … does not exist". A database name containing `?` or `#` is not supported. Left unencoded, `#`, `?` and `/` end the password early. Usually the server then refuses to start, and the migration job fails, with "DATABASE_URL could not be parsed. If the password contains # ? / @ : % + [ ], it must be percent-encoded." Some combinations still parse, but to the wrong host, database or password, so a connection error can have the same cause. Encode `@ : % + [ ]`, spaces and non-ASCII characters too. Some of them happen to be read correctly unencoded, but a `%` followed by two hex digits is read as an encoded character.

Encode a password without it reaching your shell history:

```bash
read -rs DB_PASSWORD && export DB_PASSWORD   # type the password; it is not echoed
node -e 'console.log(encodeURIComponent(process.env.DB_PASSWORD))'
# or
python3 -c 'import os, urllib.parse; print(urllib.parse.quote(os.environ["DB_PASSWORD"], safe=""))'
```

For example, `p@ss#w0rd/1` becomes `p%40ss%23w0rd%2F1`, so the URL is `postgresql://user:p%40ss%23w0rd%2F1@host:5432/dbname`.

The Helm chart can take the database as `postgresql.connection` `host`, `database`, `username` and `password` instead of `url`. Then give the password unencoded: the server and the migration job build the URL from the `POSTGRESQL_*` values the chart sets, and encode it themselves.

### Required Extensions

The PostgreSQL database requires no special extensions. Migrations create all necessary tables and indexes.

## Security Best Practices

1. Rotate secrets regularly (especially `MICROSOFT_CLIENT_SECRET`)
2. Use managed identities where possible (Azure, AWS, GCP)
3. Encrypt secrets at rest (Kubernetes secrets encryption or external secret managers)
4. Limit network access (enable network policies)
5. Monitor for anomalies (use provided Grafana dashboards and alerts)

See [Security Documentation](../technical/security.md) for details.
