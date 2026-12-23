<!-- confluence-page-id: 1802371115 -->
<!-- confluence-space-key: PUBDOC -->

This guide walks through setting up the Teams MCP Server for local development and testing.

## Prerequisites

| Requirement | Version | Purpose |
|-------------|---------|---------|
| Node.js | 20+ | Runtime |
| pnpm | 9+ | Package manager |
| Docker | 24+ | Run PostgreSQL |
| Azure CLI | Latest | Configure Entra app registration |
| MCP Inspector | 0.17.2 | MCP Client |

## Quick Start

```bash
# Clone and install
git clone git@github.com:Unique-AG/connectors.git
cd services/teams-mcp
pnpm install

# Start infrastructure
docker compose up -d

# Configure environment
cp .env.example .env
# Edit .env with your values (see below)

# Build the workspace packages; drizzle.config.ts loads @unique-ag/utils from its build
pnpm --filter @unique-ag/utils build

# Run migrations
pnpm db:migrate

# Start development server
pnpm dev
```

The server starts at the configured port.

## Infrastructure Setup

### Docker Compose

The included `docker-compose.yaml` provides PostgreSQL:

```bash
docker compose up -d
```

| Service | Credentials |
|---------|-------------|
| PostgreSQL | postgres:postgres |

## Microsoft Entra App Registration

You need a Microsoft Entra ID app registration for OAuth. See [Authentication Setup](./authentication.md) for detailed instructions.

For local development, configure:

| Setting | Value |
|---------|-------|
| Redirect URI | `http://localhost:<port>/auth/callback` |
| Supported account types | Your organization only |

## Environment Configuration

Create `.env` from the template:

```bash
cp .env.example .env
```

### Required Variables

```env
# Application
SELF_URL=http://localhost:<port>

# Database
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/teams_mcp

# Microsoft (from Entra app registration)
MICROSOFT_CLIENT_ID=<your-client-id>
MICROSOFT_CLIENT_SECRET=<your-client-secret>
# MICROSOFT_SIGN_IN_TENANT_ID=common  # optional; set a foreign-tenant GUID to pin login to that service principal

# Security (generate with: openssl rand -hex 32)
AUTH_HMAC_SECRET=<64-char-hex>
ENCRYPTION_KEY=<64-char-hex>
```

## Development Workflow

### Available Scripts

| Script | Description |
|--------|-------------|
| `pnpm dev` | Start with hot reload |
| `pnpm build` | Build for production |
| `pnpm test` | Run unit tests |
| `pnpm test:watch` | Run tests in watch mode |
| `pnpm test:coverage` | Run tests with coverage |
| `pnpm test:e2e` | Run end-to-end tests |
| `pnpm db:generate` | Generate migrations from schema changes |
| `pnpm db:migrate` | Apply pending migrations |
| `pnpm db:studio` | Open Drizzle Studio (database GUI) |
| `pnpm style` | Check code style (Biome) |
| `pnpm style:fix` | Fix code style issues |

### Testing the OAuth Flow

1. Start the dev server: `pnpm dev`
2. Open `http://localhost:<port>/.well-known/oauth-authorization-server`
3. You should see the OAuth metadata JSON
4. Connect with an MCP client that supports OAuth

### Testing Chat Tools

After connecting a test user via MCP Inspector:

1. **Discover ids** — call `list_teams` to find team ids and `list_chats` to find chat ids. Both return ids alongside display names and metadata so you can identify the right target unambiguously.
2. **Read messages** — call `get_chat_messages` with a chat id, or `get_channel_messages` with a team id and channel id (use `list_channels` to find channel ids). Both return a bounded window of recent messages, newest first, sized by `limit`.
3. **Search** — call `search_messages` with a keyword query. Results span both chats and channels, and each hit normally carries its full message content (absent for an `unknown` hit, a channel-thread reply, or a fetch that was denied).
4. **Send** — call `send_chat_message` with a chat id to post to a 1:1 or group chat, or `send_channel_message` with a team id and channel id to post to a channel. Verify the message appears in the Teams client.

All tool inputs accept ids only (no display-name lookup at call time) — always use the `list_*` tools first to obtain the correct id.

### Database Inspection

Use Drizzle Studio to inspect the database:

```bash
pnpm db:studio
```

Opens a browser UI at `https://local.drizzle.studio`.

## Debugging

### Common Issues

**OAuth redirect mismatch:**

- Verify `SELF_URL` matches the redirect URI in your Entra app registration
- Include the exact path: `http://localhost:<port>/auth/callback`

## Related Documentation

- [Configuration Reference](./configuration.md) - All environment variables
- [Authentication Setup](./authentication.md) - Entra app registration
- [FAQ](../faq.md) - Frequently asked questions
- [Architecture](../technical/architecture.md) - System design

