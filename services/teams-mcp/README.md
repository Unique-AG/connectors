# Teams MCP Server

A NestJS-based microservice that gives Unique AI agents access to Microsoft Teams chats and channels through the Model Context Protocol (MCP). Users connect their Microsoft account and the agent reads and sends messages on their behalf.

## Table of Contents

- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Development](#development)
- [Deployment](#deployment)
- [Observability](#observability)
- [Technical Documentation](#technical-documentation)

## Quick Start

```bash
# Install dependencies
pnpm install

# Copy environment template
cp .env.example .env

# Build the workspace packages; drizzle.config.ts loads @unique-ag/utils from its build
pnpm --filter @unique-ag/utils build

# Run database migrations
pnpm db:migrate

# Start development server
pnpm dev
```

## Configuration

Copy `.env.example` to `.env` and configure the following:

### Required Variables

| Variable | Description |
|----------|-------------|
| `SELF_URL` | Base URL for OAuth callbacks |
| `DATABASE_URL` | PostgreSQL connection string |
| `MICROSOFT_CLIENT_ID` | Azure AD application client ID |
| `MICROSOFT_CLIENT_SECRET` | Azure AD application client secret |
| `MICROSOFT_SIGN_IN_TENANT_ID` | Optional. Sign-in tenant ID the OAuth login should open (`common` by default; set a GUID to pin a foreign tenant's service principal) |
| `MICROSOFT_ADMIN_CONSENT_REDIRECT_URI` | Optional. Where Entra sends a tenant admin after admin consent through `/admin/consent` (`https://www.unique.ai/setup/consent-completed/entra-id` by default; must be registered on the app registration) |
| `AUTH_HMAC_SECRET` | 64-char hex secret for JWT signing |
| `ENCRYPTION_KEY` | 64-char hex secret for AES-GCM token encryption |

For complete configuration reference, see [Configuration Guide](./docs/operator/configuration.md).

### Optional Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LOG_LEVEL` | `info` | Logging level (debug, info, warn, error) |
| `AUTH_ACCESS_TOKEN_EXPIRES_IN_SECONDS` | `60` | Access token TTL |
| `AUTH_REFRESH_TOKEN_EXPIRES_IN_SECONDS` | `2592000` | Refresh token TTL (30 days) |
| `AUTH_DISABLE_RATE_LIMITING` | `false` | Emergency switch: skip the rate limit on every OAuth route. Leave off unless rate limiting itself is suspected in an incident |

For complete configuration reference, see [Configuration Guide](./docs/operator/configuration.md).

### Generating Secrets

```bash
# Generate 64-char hex secret (for AUTH_HMAC_SECRET, ENCRYPTION_KEY)
openssl rand -hex 32
```

## Development

### Prerequisites

- Node.js 26
- pnpm
- PostgreSQL 17
- Microsoft Azure AD application with required permissions

### Available Scripts

| Script | Description |
|--------|-------------|
| `pnpm dev` | Start development server |
| `pnpm build` | Build for production |
| `pnpm test` | Run unit tests |
| `pnpm test:e2e` | Run end-to-end tests |
| `pnpm test:coverage` | Run tests with coverage |
| `pnpm db:generate` | Generate database migrations |
| `pnpm db:migrate` | Apply database migrations |
| `pnpm style` | Check code style |
| `pnpm style:fix` | Fix code style issues |

## Deployment

### Docker Compose (Production)

```bash
docker compose -f docker-compose.prod.yaml up -d
```

Services:
- `teams-mcp`: Main application (port 3000)
- `teams-mcp-migration`: Database migration runner
- `postgres`: PostgreSQL 17

### Kubernetes (Helm)

```bash
helm install teams-mcp ./deploy/helm-charts/teams-mcp \
  --namespace teams-mcp \
  --create-namespace \
  -f values.yaml
```

### Terraform (Azure)

Infrastructure modules available in `deploy/terraform/`:
- `teams-mcp-secrets`: Azure Key Vault integration
- `teams-mcp-entra-application`: Microsoft Entra app registration

## Observability

The service includes comprehensive observability:

- **Logging**: Structured JSON logs via Pino with correlation IDs
- **Metrics**: OpenTelemetry instrumentation for Graph API calls
- **Tracing**: Distributed tracing via OpenTelemetry
- **Dashboards**: Grafana dashboard available in Helm chart

Configure with environment variables:
```env
OTEL_SERVICE_NAME=teams-mcp
OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318
OTEL_EXPORTER_PROMETHEUS_PORT=8081
```

## Documentation

Full documentation is available in the `docs/` directory:

| Document | Description |
|----------|-------------|
| [Overview](./docs/README.md) | Features, requirements, limitations, and how it works |
| [Operator Guide](./docs/operator/README.md) | Deployment, configuration, authentication, troubleshooting |
| [Technical Reference](./docs/technical/README.md) | Architecture, flows, permissions, security |

### Technical Deep Dives

| Document | Description |
|----------|-------------|
| [Architecture](./docs/technical/architecture.md) | System components, data model, infrastructure |
| [Flows](./docs/technical/flows.md) | User connection, token refresh, tool calls |
| [Security](./docs/technical/security.md) | Encryption, PKCE, threat model |
| [Permissions](./docs/technical/permissions.md) | Microsoft Graph permissions and least-privilege justification |
