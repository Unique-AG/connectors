<!-- confluence-page-id: 1803026436 -->
<!-- confluence-space-key: PUBDOC -->

## Overview

The Teams MCP Server requires a Microsoft Entra ID (formerly Azure AD) app registration with **delegated permissions** to access Microsoft Graph API on behalf of users.

How the app registration is provisioned depends on your deployment model:

- **Unique SaaS** — Unique provisions and manages the registration; you grant admin consent
- **Self-Hosted** — your organization provisions the registration, manages secrets, and operates the server

For technical details about the OAuth flow, see [Microsoft OAuth Setup Flow](../technical/flows.md#microsoft-oauth-setup-flow) and [FAQ - Why do I need a client ID and client secret?](../faq.md#why-do-i-need-a-client-id-and-client-secret).

## Required Permissions

All permissions are **delegated** — they act on behalf of the signed-in user. Identity and Teams messaging scopes only; `ChannelMessage.Read.All` is the one that requires admin consent.

| Permission | Type | Admin Consent |
|------------|------|---------------|
| `User.Read` | Delegated | No |
| `offline_access` | Delegated | No |
| `ChannelMessage.Send` | Delegated | No |
| `ChatMessage.Send` | Delegated | No |
| `Chat.ReadBasic` | Delegated | No |
| `Chat.Read` | Delegated | No |
| `Team.ReadBasic.All` | Delegated | No |
| `Channel.ReadBasic.All` | Delegated | No |
| `ChannelMessage.Read.All` | Delegated | **Yes** |

No meeting, transcript, or recording scope is requested. For full justifications, see [Microsoft Graph Permissions](../technical/permissions.md).

!!! note "Transcript capture adds three scopes"
    A deployment with `UNIQUE_INTEGRATION=enabled` additionally requests `OnlineMeetings.Read`, `OnlineMeetingTranscript.Read.All`, and `OnlineMeetingRecording.Read.All`, the last two of which require admin consent. Only enable that mode if you intend to store meeting content in the Unique knowledge base — see [Recordings & Transcripts](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2534866977/Recordings+Transcripts).

!!! note "Ingestion-only omits the messaging scopes"
    The messaging scopes above are requested only when `CHAT_INTEGRATION=enabled` (the default). Setting `CHAT_INTEGRATION=disabled` together with `UNIQUE_INTEGRATION=enabled` yields an **ingestion-only** deployment whose app registration requests only the identity and transcript scopes — none of the chat/messaging permissions. See [Configuration — Chat Integration](./configuration.md#chat-integration).

## Unique SaaS

**Recommended for most clients.** When Unique runs Teams MCP, Unique provisions the Entra ID app registration for you. You only need to grant admin consent. Open the `/admin/consent` path of your Teams MCP server, the same address you connect to with `/mcp` replaced by `/admin/consent`:

```
https://<your-teams-mcp-host>/admin/consent
```

The link needs no sign-in. It redirects to the Microsoft admin consent page for the app registration and sign-in tenant of that deployment. After approving, you are redirected to a Unique confirmation page.

The consent prompt lists the [Required Permissions](#Required-Permissions) above, of which `ChannelMessage.Read.All` is the one that needs admin consent. Without it, users will see an error when trying to connect.

If your organization uses multiple Azure tenants, confirm you are granting consent for the correct directory. Unless Unique pinned your deployment to one directory, Microsoft opens the directory of the admin account you sign in with. See [Admin consent link](#Admin-consent-link).

!!! note "Transcript capture uses a different app registration"
    The link above consents to the app of the deployment you open it on. A deployment with `UNIQUE_INTEGRATION=enabled` runs on its own app registration, which additionally requests the meeting-content scopes — grant consent for it as described in [Recordings & Transcripts — Grant admin consent](https://unique-ch.atlassian.net/wiki/spaces/PUBDOC/pages/2535522323/Recordings+Transcripts+-+Operator+Manual#Grant-admin-consent).

## Self-Hosted

When your organization hosts Teams MCP, your team manages the full setup: Entra app registration, redirect URIs, secret management, and server configuration.

### App Registration

#### Option 1: Terraform (Recommended)

```hcl
module "teams_mcp_app" {
  source = "./deploy/terraform/azure/teams-mcp-entra-application"

  display_name     = "Teams MCP Server"
  sign_in_audience = "AzureADMyOrg"  # Single tenant
  notes              = "MCP server for Teams chats and channels"
  unique_integration = "disabled" # chat-only: omits meeting/transcript scopes

  redirect_uris = [
    "https://teams.mcp.example.com/auth/callback"
  ]

  confidential_clients = {
    production = {
      client_secret = {
        key_vault_id     = azurerm_key_vault.main.id
        end_date         = "2026-01-01T00:00:00Z"
        rotation_counter = 1
      }
    }
  }
}
```

#### Option 2: Azure Portal (Manual)

1. Go to [Azure Portal](https://portal.azure.com) → **Azure Active Directory** → **App registrations** → **New registration**:
   - **Name**: Teams MCP Server
   - **Supported account types**: Accounts in this organizational directory only
   - **Redirect URI**: Web — `https://teams.mcp.example.com/auth/callback`

2. Go to **API permissions** → **Add a permission** → **Microsoft Graph** → **Delegated permissions**:
   - Add all permissions listed under [Required Permissions](#Required-Permissions)

3. Click **Grant admin consent for [Tenant]** and confirm.
   Chat-only deployments only need admin consent for `ChannelMessage.Read.All`. With transcript capture enabled, `OnlineMeetingRecording.Read.All` and `OnlineMeetingTranscript.Read.All` need it too.

4. Go to **Certificates & secrets** → **New client secret**:
   - Set description and expiration
   - **Copy the secret value immediately** (shown only once)

5. Go to **Overview** and note the **Application (client) ID** and **Directory (tenant) ID**

### Redirect URI Configuration

The redirect URI must match exactly what's configured in the app registration:

```
https://<your-domain>/auth/callback
```

Examples:

- Production: `https://teams.mcp.example.com/auth/callback`
- Development: `http://localhost:<port>/auth/callback`

**Multiple redirect URIs** can be configured for different environments.

### Tenant Configuration

#### Single Tenant (Recommended)

For enterprise deployments within one organization:

| Setting | Value |
|---------|-------|
| Azure Portal → "Supported account types" | **Accounts in this organizational directory only** |
| Terraform `sign_in_audience` | `"AzureADMyOrg"` |

#### Multi-Tenant

For SaaS deployments serving users from multiple Microsoft 365 organizations:

| Setting | Value |
|---------|-------|
| Azure Portal → "Supported account types" | **Accounts in any organizational directory** |
| Terraform `sign_in_audience` | `"AzureADMultipleOrgs"` |

**How it works:** One app registration serves all tenants. When each organization's admin grants consent, Microsoft creates an Enterprise Application in their tenant. Users then authenticate via that Enterprise Application.

**Considerations:**

- Data isolation: All tenant data stored in the same database (with tenant-scoped access controls)
- Enterprise Application management: Each tenant admin controls user assignment and access
- Compliance: Some organizations may require dedicated infrastructure for data residency

See [Authentication Architecture - Single App Registration Architecture](../technical/architecture.md#single-app-registration-architecture) for details.

#### OAuth authority (`MICROSOFT_SIGN_IN_TENANT_ID`)

Teams MCP talks to Microsoft identity on:

```
https://login.microsoftonline.com/<tenant>/v2.0/.well-known/openid-configuration
https://login.microsoftonline.com/<tenant>/oauth2/v2.0/authorize
https://login.microsoftonline.com/<tenant>/oauth2/v2.0/token
```

Each pod reads the `.well-known/openid-configuration` document when it starts and takes the
`authorize` and `token` URLs from it. For `common` and `organizations` they keep that name. For a
domain such as `contoso.onmicrosoft.com` they use the tenant ID the domain belongs to.

If Microsoft rejects that request, for example because the tenant does not exist, the pod logs
`The sign-in provider rejected OpenID Connect discovery` and stops before it serves requests. Check
`MICROSOFT_SIGN_IN_TENANT_ID`. If Microsoft cannot be reached, the pod retries three times with
backoff, then starts anyway and reads the document again at the next sign-in. Sign-ins answer 503
until it succeeds.

`<tenant>` comes from `MICROSOFT_SIGN_IN_TENANT_ID` (Helm `mcpConfig.microsoft.signInTenantId`). This is the directory the **login window should open** — the foreign tenant that holds the Enterprise Application (service principal). It is independent of `clientId`/`clientSecret` and is **not** the tenant that owns Unique's app registration.

| When | Value |
|------|-------|
| Users should choose their directory at login | `common` (default) |
| Login must open a specific tenant's service principal (for example a customer's UAT directory instead of the admin's home tenant) | That directory's GUID |

`organizations` and `consumers` are also valid Microsoft tenant aliases.

If Microsoft returns **AADSTS50194**, `/common` is not accepted for that Enterprise Application — set `signInTenantId` to the directory that holds it.

#### Admin consent link

`GET {SELF_URL}/admin/consent` needs no sign-in and redirects a tenant admin to:

```
https://login.microsoftonline.com/<tenant>/v2.0/adminconsent?client_id=<MICROSOFT_CLIENT_ID>&scope=https://graph.microsoft.com/.default&redirect_uri=<MICROSOFT_ADMIN_CONSENT_REDIRECT_URI>
```

- `<tenant>` is `organizations`, so Microsoft opens the directory of the admin's work or school account. When `MICROSOFT_SIGN_IN_TENANT_ID` pins one directory (a GUID or domain), `<tenant>` is that directory instead, and admins can only consent there. The aliases `common` and `consumers` also fall back to `organizations`, because personal Microsoft accounts cannot grant admin consent.
- `redirect_uri` is `MICROSOFT_ADMIN_CONSENT_REDIRECT_URI` (Helm `mcpConfig.microsoft.adminConsentRedirectUri`). It defaults to `https://www.unique.ai/setup/consent-completed/entra-id`, which the Terraform module registers by default through `admin_consent_redirect_uri`. If you change one, change the other: Microsoft rejects a redirect URI that is not registered on the app registration.

Share this link with tenant admins instead of assembling the Microsoft URL by hand.

### Secret Management

#### Client Secret

**Best practices:**

1. Set appropriate expiration — balance security vs. operational overhead
2. Rotate before expiration — create the new secret before the old one expires
3. Use Key Vault — store secrets in Azure Key Vault, not directly in Kubernetes
4. Monitor expiration — set up alerts for upcoming secret expiration

**Rotation process:**

1. Create new client secret in Entra app registration
2. Update Kubernetes secret with new value
3. Restart pods to pick up new secret
4. Verify authentication works
5. Delete old client secret from Entra

#### Webhook Secret

The `MICROSOFT_WEBHOOK_SECRET` validates incoming webhook notifications from Microsoft Graph. It is only needed with transcript capture enabled; a chat-only deployment receives no webhooks.

- **Length**: 128 characters (recommended)
- **Format**: Random alphanumeric string
- **Generation**: `openssl rand -hex 64`

This secret is passed to Microsoft when creating Graph subscriptions and returned in webhook payloads for validation.

### Understanding Consent Flows

**This is standard Microsoft behavior, not Teams MCP specific.** All Microsoft 365 apps use the same consent model.

Because admin-consent scopes depend on deployment mode (`ChannelMessage.Read.All` always; plus `OnlineMeetingRecording.Read.All` and `OnlineMeetingTranscript.Read.All` when transcript capture is enabled), the consent sequence is:

1. **Admin grants consent** for the admin-required permissions for your mode (organisation-wide or per-user). Remaining permissions — including other chat scopes (`ChannelMessage.Send`, `ChatMessage.Send`, `Chat.ReadBasic`, `Chat.Read`, `Team.ReadBasic.All`, `Channel.ReadBasic.All`) — are user-consentable and do not require admin action.
2. **User consent** — on first connection, the user sees the Microsoft consent screen and approves the remaining permissions

**How to grant admin consent:**

1. Azure Portal → App Registration → API permissions
2. Click "Grant admin consent for [Your Organization]"
3. Or use the [admin consent workflow](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/configure-admin-consent-workflow) for per-user approval

**User Reconnection Experience (The "Login Flicker"):**

After first connection, subsequent reconnections show a quick "flicker" (brief redirect sequence). This is **normal** — Microsoft validates the existing session through rapid OAuth redirects. See [FAQ - Login "Flicker"](../faq.md#what-is-the-login-flicker-when-users-reconnect) for details.

For troubleshooting consent issues, see [FAQ - Authentication & Permissions](../faq.md#authentication--permissions).

## Microsoft Documentation

### App Registration

- [Register an application](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app)
- [Configure permissions](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-configure-app-access-web-apis)

### Consent and Permissions

- [Grant admin consent to an application](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/grant-admin-consent)
- [Understanding user and admin consent](https://learn.microsoft.com/en-us/entra/identity-platform/howto-convert-app-to-be-multi-tenant#understand-user-and-admin-consent)
- [Configure user consent settings](https://learn.microsoft.com/en-us/entra/identity/manage-apps/configure-user-consent)
- [Admin consent workflow](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/configure-admin-consent-workflow)

### Reference

- [Microsoft Graph permissions reference](https://learn.microsoft.com/en-us/graph/permissions-reference)
- [Microsoft Graph API overview](https://learn.microsoft.com/en-us/graph/overview)
