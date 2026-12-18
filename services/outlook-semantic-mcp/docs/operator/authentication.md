<!-- confluence-page-id: 2061664301 -->
<!-- confluence-space-key: PUBDOC -->

How the app registration is provisioned depends on your deployment model.

## Required Permissions

All permissions are **delegated** — they act on behalf of the signed-in user. The server requests only the permissions its configuration needs: `MCP_TOOLS` and `DELEGATED_ACCESS_SCAN` decide the list. See [Configuration — Requested Graph permissions](./configuration.md#Requested-Graph-permissions). Only `User.Read.All` requires admin consent: it is requested with shared mailboxes on. `Calendars.ReadWrite.Shared` is requested when a calendar tool is listed in `MCP_TOOLS`, and is user-consentable like the mail permissions.

| Permission | Type | Admin Consent | Requested when |
|------------|------|---------------|----------------|
| `User.Read` | Delegated | No | Always |
| `Mail.Read` | Delegated | No | Always, unless `Mail.ReadWrite` is requested |
| `Mail.ReadWrite` | Delegated | No | A draft tool is listed in `MCP_TOOLS` |
| `Mail.Read.Shared` | Delegated | No | `DELEGATED_ACCESS_SCAN` is not `disabled`, unless `Mail.ReadWrite.Shared` is requested |
| `Mail.ReadWrite.Shared` | Delegated | No | `DELEGATED_ACCESS_SCAN` is not `disabled` and a draft tool is listed |
| `User.Read.All` | Delegated | Yes | `DELEGATED_ACCESS_SCAN` is not `disabled` |
| `MailboxSettings.Read` | Delegated | No | `list_categories`, `search_emails`, `fetch_next_search_pages`, `open_email` or a calendar tool other than `list_calendars` and `respond_to_invite` is listed |
| `People.Read` | Delegated | No | `lookup_contacts` is listed |
| `Calendars.ReadWrite.Shared` | Delegated | No | A calendar tool is listed in `MCP_TOOLS` |
| `offline_access` | Delegated | No | Unless `MICROSOFT_OFFLINE_ACCESS` is `disabled` |

Register and grant at least the permissions your configuration requests. Asking for fewer permissions than the app was granted needs no consent; asking for one it was not granted does. A deployment without a draft tool requests `Mail.Read` rather than `Mail.ReadWrite`, so its app must grant `Mail.Read`. Changing `MCP_TOOLS` or `DELEGATED_ACCESS_SCAN` can change the list, and users then consent to any permission the app was not granted before.

For full justifications, see [Microsoft Graph Permissions](../technical/permissions.md).

## Unique SaaS

**Recommended for most clients.** When Unique runs Outlook Semantic MCP, Unique provisions the Entra ID app registration for you. You only need to grant admin consent. Open the `/admin/consent` path of your Outlook Semantic MCP server, the same address you connect to with `/mcp` replaced by `/admin/consent`:

```
https://<your-outlook-mcp-host>/admin/consent
```

The link needs no sign-in. It redirects to the Microsoft admin consent page for the app registration and sign-in tenant of that deployment. After approving, you are redirected to a Unique confirmation page.

The link asks for every permission registered on the app registration, which can be more than the deployment's configuration requests, for example `User.Read.All` with shared mailboxes off. Review the listed permissions before granting. Mail permissions do not require admin consent — users can also approve those themselves on first connection. Granting admin consent up front is optional for mail but skips the per-user consent prompt. `User.Read.All`, requested with shared mailboxes on, needs admin consent.

If your organization uses multiple Azure tenants, confirm you are granting consent for the correct directory. Unless Unique pinned your deployment to one directory, Microsoft opens the directory of the admin account you sign in with. See [Admin consent link](#Admin-consent-link).

## Self-Hosted

When your organization hosts Outlook Semantic MCP, your team manages the full setup: Entra app registration, redirect URIs, secret rotation, and server configuration.

### App Registration

The server authenticates to Entra as the app registration with one of two credentials, chosen once per deployment. [Deployment — Microsoft Credential](./deployment.md#Microsoft-Credential) lists what to configure for each.

- **Client secret** (`MICROSOFT_AUTH_MODE=client_secret`, the default): the app registration has a client secret, and the server reads it from `MICROSOFT_CLIENT_SECRET` and sends it to Entra.
- **Certificate** (`MICROSOFT_AUTH_MODE=certificate`): the app registration has a certificate and no client secret, and the server signs each token request with the certificate's private key. See [Certificate instead of a client secret](#Certificate-instead-of-a-client-secret).

#### Option 1: Terraform (Recommended)

> **Prerequisite:** Assumes an existing Azure Key Vault resource (referenced as `azurerm_key_vault.main` below). The Terraform module writes the client secret to Key Vault automatically.

```hcl
module "outlook_semantic_mcp_app" {
  # Adjust path based on your working directory — see note below
  source = "<path-to-connectors-repo>/services/outlook-semantic-mcp/deploy/terraform/azure/outlook-semantic-mcp-entra-application"

  display_name     = "Outlook Semantic MCP Server"
  sign_in_audience = "AzureADMyOrg"  # Single tenant
  notes            = "MCP server for Outlook email access"

  # The service's MCP_TOOLS and DELEGATED_ACCESS_SCAN: the module registers exactly the
  # Microsoft Graph permissions they need. Name tool groups (mail, calendar, sync, debug) in
  # tools_preset, or the tools themselves in tools_enabled. Without either, the mail tools.
  tools_preset          = ["mail"]
  delegated_access_scan = "full_access_only"

  redirect_uris = [
    "https://outlook.semantic.mcp.example.com/auth/callback"
  ]

  confidential_clients = {
    production = {
      client_secret = {
        key_vault_id     = azurerm_key_vault.main.id
        end_date         = "2027-01-01T00:00:00Z"
        rotation_counter = 1
      }
    }
  }
}
```

> **Certificate:** leave out `confidential_clients`. The module creates a client secret for every entry, and a certificate deployment has none. The module does not upload certificates; upload yours as described in [Certificate instead of a client secret](#Certificate-instead-of-a-client-secret).

> **Note:** Run Terraform from the `services/outlook-semantic-mcp/` directory, or adjust the source path to the full path from your repository root (e.g., `./services/outlook-semantic-mcp/deploy/terraform/azure/outlook-semantic-mcp-entra-application`).

> **`service_principal_configuration` (optional):** Defaults to `{}`. Unless it is `null`, the module creates a service principal and pre-grants delegated permissions tenant-wide via `azuread_service_principal_delegated_permission_grant`. Set it to `null` for multi-tenant deployments where admin consent is granted by each customer tenant individually.

> **Registered permissions:** The module registers the Microsoft Graph permissions the server requests for the same `tools_preset`/`tools_enabled` and `delegated_access_scan`, by the rule in [Configuration — Requested Graph permissions](./configuration.md#Requested-Graph-permissions). It grants them tenant-wide unless `service_principal_configuration` is `null`; with `null`, users consent at sign-in, or an admin consents where a scope needs it, such as `User.Read.All`. It reads that rule and the tools from `registry.generated.tf.json`, which the service generates (`pnpm terraform:registry`). It does not register `offline_access`, `openid`, `profile` or `email`; they need no registration. The defaults (the mail tools, shared mailboxes on) register what earlier versions of the module did: `User.Read`, `User.Read.All`, `Mail.ReadWrite`, `Mail.ReadWrite.Shared`, `MailboxSettings.Read` and `People.Read`. Keep the module inputs and the service's `MCP_TOOLS` and `DELEGATED_ACCESS_SCAN` in step: a scope the server requests but the app does not register fails token refresh.

> **Upgrading from `calendar_integration`:** the module no longer has that variable; calendar follows the tools, as in the service. Replace `calendar_integration = "enabled"` with `tools_preset = ["mail", "calendar"]`, and drop `calendar_integration = "disabled"`.

#### Option 2: Azure Portal (Manual)

1. Go to [Azure Portal](https://portal.azure.com) → **Azure Active Directory** → **App registrations** → **New registration**:
   - **Name**: Outlook Semantic MCP Server
   - **Supported account types**: Accounts in this organizational directory only
   - **Redirect URI**: Web — `https://outlook.semantic.mcp.example.com/auth/callback`

2. Go to **API permissions** → **Add a permission** → **Microsoft Graph** → **Delegated permissions**:
   - Add the permissions your configuration requests, listed under [Required Permissions](#Required-Permissions)
   - If you will list calendar tools in `MCP_TOOLS`, also add `Calendars.ReadWrite.Shared` before listing them

3. Go to **Certificates & secrets**:
   - **Client secret:** **New client secret**, set description and expiration, and **copy the secret value immediately** (shown only once)
   - **Certificate:** **Certificates** → **Upload certificate**, as described in [Certificate instead of a client secret](#Certificate-instead-of-a-client-secret)

4. Go to **Overview** and note the **Application (client) ID** and **Directory (tenant) ID**

### Redirect URI Configuration

The redirect URI must match exactly what's configured in the app registration:

```
https://<your-domain>/auth/callback
```

Examples:

- Production: `https://outlook.semantic.mcp.example.com/auth/callback`
- Local development: `http://localhost:9542/auth/callback`

**Multiple redirect URIs** can be configured for different environments. If you run multiple server instances (e.g. staging and production), add each instance's redirect URI to the same app registration — you do not need a separate app registration per instance.

The redirect URI is derived from `SELF_URL`: the app registration redirect URI must be `<SELF_URL>/auth/callback`. This is unrelated to the `MICROSOFT_PUBLIC_WEBHOOK_URL` variable, which controls webhook callbacks only.

### Tenant Configuration

The Entra ID app registration's **sign-in audience** controls which users can authenticate. That choice is made once at app registration time. Separately, `MICROSOFT_SIGN_IN_TENANT_ID` can pin the OAuth login window to a specific directory — see [OAuth authority](#OAuth-authority-(MICROSOFT_SIGN_IN_TENANT_ID)).

| Question | → Pick |
|----------|--------|
| Will **only users from your own Microsoft 365 organization** connect? | **Single Tenant** |
| Will **users from multiple organizations** (e.g. customer tenants) connect to the same deployment? | **Multi-Tenant** |

#### Single Tenant

| Setting | Value |
|---------|-------|
| Azure Portal → "Supported account types" | **Accounts in this organizational directory only** |
| Terraform `sign_in_audience` | `"AzureADMyOrg"` |

Only users from the tenant where the app is registered can sign in. The module pre-grants the permissions tenant-wide by default (`service_principal_configuration` defaults to `{}`), so users see no per-user consent prompt. Set it to `null` to leave consent to each user or an admin.

#### Multi-Tenant

| Setting | Value |
|---------|-------|
| Azure Portal → "Supported account types" | **Accounts in any organizational directory** |
| Terraform `sign_in_audience` | `"AzureADMultipleOrgs"` (Terraform default) |

Users from any Microsoft 365 organization can sign in. When a user authenticates, Microsoft's OAuth flow automatically routes them to their home tenant.

**Customer onboarding:**

1. Create a single app registration in your own tenant with one `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET`.
2. Each customer tenant admin grants consent for their organization by opening the [admin consent link](#Admin-consent-link) of your deployment:
   ```
   {SELF_URL}/admin/consent
   ```
   When approved, Microsoft creates an Enterprise Application in their tenant and grants the delegated permissions tenant-wide.
3. After consent, users from that tenant can sign in and connect their mailbox.

**Considerations:**

- **No `service_principal_configuration`**: Set to `null` for multi-tenant — service principals are created per-customer-tenant via the admin consent URL, not Terraform.
- **Data isolation**: All tenants share the same database. Data is scoped per-user; there is no tenant-level isolation boundary within the service.
- **Enterprise Application management**: Each customer tenant admin can independently control user assignment and revoke access from their Azure Portal.
- **Compliance**: Some organizations require dedicated infrastructure for data residency — deploy a separate instance per tenant with single-tenant configuration in that case.

#### OAuth authority (`MICROSOFT_SIGN_IN_TENANT_ID`)

Outlook Semantic MCP talks to Microsoft identity on:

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

The service requires four secrets for authentication and data protection. All must be stored in Kubernetes Secrets (not ConfigMaps). With `MICROSOFT_AUTH_MODE=certificate`, a certificate private key takes the place of `MICROSOFT_CLIENT_SECRET` — see [Certificate instead of a client secret](#Certificate-instead-of-a-client-secret).

| Variable | Format | Generation | Purpose |
|----------|--------|------------|---------|
| `MICROSOFT_CLIENT_SECRET` | Azure-generated string | Created in Entra ID app registration | Authenticates the server to Microsoft Entra ID during OAuth flows (`MICROSOFT_AUTH_MODE=client_secret`, the default) |
| `MICROSOFT_WEBHOOK_SECRET` | 128-char hex string | `openssl rand -hex 64` | Validates that incoming webhook notifications come from Microsoft Graph |
| `AUTH_HMAC_SECRET` | 64-char hex string | `openssl rand -hex 32` | Signs OAuth session state during the MCP client authentication flow (HMAC-SHA256) |
| `ENCRYPTION_KEY` | 64-char hex string | `openssl rand -hex 32` | Encrypts Microsoft OAuth tokens (access + refresh) at rest in PostgreSQL using AES-256-GCM |

#### `MICROSOFT_CLIENT_SECRET`

**What happens if it expires or is deleted:** All OAuth flows fail immediately — no new users can connect, and existing users' tokens cannot be refreshed. Once an access token expires (~1 hour), that user's sync and tool calls stop working.

**How to rotate:**

1. Create a new client secret in the Entra ID app registration (keep the old one active during transition)
2. Update the Kubernetes secret with the new value
3. Restart pods to pick up the new secret
4. Verify authentication works (connect a test user)
5. Delete the old secret from Entra ID

Zero-downtime rotation is supported because Microsoft allows multiple active client secrets simultaneously.

**Best practices:** Set an appropriate expiration; rotate before expiration; store in Key Vault (the Terraform module does this automatically); set up Azure alerts for upcoming expiration.

#### Certificate instead of a client secret

Set `MICROSOFT_AUTH_MODE=certificate` (Helm `mcpConfig.microsoft.authMode: certificate`) when the app registration must not have a client secret. The server then signs a short-lived client assertion with the certificate's private key each time it calls the Entra token endpoint, both when it exchanges a sign-in code and when it refreshes a user's token, and sends no client secret.

The certificate only changes how the server proves it is the app registration. Users still sign in themselves and the server still requests delegated permissions, so it reaches only the mailboxes the signed-in users' delegated permissions allow. That can include a shared mailbox whose owner never signs in. The app registration needs no application permissions.

**Set up:**

1. Create an RSA certificate. You need two files: the private key (`key.pem`) and the certificate alone (`cert.pem`). The server reads the private key from a PEM file: PKCS#8 or PKCS#1, encrypted or not, alone or in one file with the certificate. It does not read a `.pfx`.
   - **Azure Key Vault:** create the certificate with the content type `application/x-pem-file` (PEM) and an exportable key (the default). The Key Vault secret of the same name then holds the private key and the certificate as one PEM file, which the server reads as it is: `az keyvault secret download --vault-name <vault> --name <certificate-name> --file key.pem`. Get the certificate alone with `az keyvault certificate download --vault-name <vault> --name <certificate-name> --file cert.pem`.
   - **A `.pfx`:** `openssl pkcs12 -in cert.pfx -nocerts -nodes -out key.pem` and `openssl pkcs12 -in cert.pfx -clcerts -nokeys -out cert.pem`. An older `.pfx` may need `-legacy` with OpenSSL 3.
   - **Self-signed:** `openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj "/CN=outlook-semantic-mcp"`.
2. Upload `cert.pem` to the app registration under **Certificates & secrets** → **Certificates**, or with `az ad app credential reset --id <client-id> --cert @cert.pem --append`. Without `--append`, that command deletes the app registration's client secrets and replaces its certificates. It also ends the credential after one year unless you pass `--end-date`. Never upload a file that contains the private key, such as the PEM file from Key Vault. The Terraform module does not upload certificates.
3. Store `key.pem` in a Kubernetes Secret and mount it into the container with `volumes` and `volumeMounts`. Store an encrypted key's password in a Secret of its own and load it through `envVars`. [Manual provisioning](./deployment.md#Manual-provisioning) shows the `kubectl` commands, and [Microsoft Credential Values](./deployment.md#Microsoft-Credential-Values) the Helm values. With the External Secrets Operator, have an `ExternalSecret` read the Key Vault secret named after the certificate into the Secret's `key.pem` key.
4. Set:

   | Variable | Helm key | Value |
   |----------|----------|-------|
   | `MICROSOFT_AUTH_MODE` | `mcpConfig.microsoft.authMode` | `certificate` |
   | `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH` | `mcpConfig.microsoft.certificate.privateKeyPath` | Path of the mounted PEM key |
   | `MICROSOFT_CERTIFICATE_THUMBPRINT` | `mcpConfig.microsoft.certificate.thumbprint` | The SHA-1 thumbprint the app registration lists for the certificate, or its SHA-256 thumbprint, in hex with or without colons (see below) |
   | `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD` | `envVars`, from a Secret | Only when the key is encrypted |

   Print the thumbprint with `-sha1` or `-sha256`:

   ```bash
   openssl x509 -in cert.pem -noout -fingerprint -sha1 | cut -d= -f2
   ```

   Do not set `MICROSOFT_CLIENT_SECRET`, and leave it out of `envVars`.
5. Deploy and connect a test user.

The server reads the key at startup and does not start if the key is missing, cannot be decrypted, or is not an RSA key of at least 2048 bits. When the key file also holds the certificate, as the PEM file from Key Vault does, the server also checks that the certificate belongs to the key, that `MICROSOFT_CERTIFICATE_THUMBPRINT` is its thumbprint, and that it is valid today. It cannot check that the certificate is uploaded to the app registration. A failed check logs one of these messages:

| Message | Cause |
|---------|-------|
| `Cannot read MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH (…): ENOENT` | Nothing is mounted at `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH` |
| `Cannot load the private key … MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD is not its password …` | `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD` is not the key's password, or the file holds no PEM private key, for example a `.pfx` or only the certificate |
| `Cannot load the private key … the key is encrypted and MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD is not set …` | The key is encrypted and has no password, or the file holds no PEM private key |
| `must be an RSA private key of at least 2048 bits` | The key is not RSA, or shorter than 2048 bits |
| `No certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH belongs to its private key` | The certificates in the file were issued for another key |
| `Cannot read the certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH` | A certificate block in the file is not a valid certificate |
| `MICROSOFT_CERTIFICATE_THUMBPRINT is not the thumbprint of the certificate …` | The thumbprint names another certificate |
| `… is valid only from … to …` | The certificate in the file has expired or is not valid yet |

Each assertion names the certificate by its thumbprint and is addressed to the Entra token endpoint.

**How to rotate:**

1. Upload the new certificate to the app registration next to the old one.
2. Store the new private key in a **new** Kubernetes Secret. If the key is encrypted, store its password in a new Secret as well. Leave the Secrets the pods use now as they are.
3. In one Helm upgrade, point the `microsoft-certificate` volume at the new Secret, set `mcpConfig.microsoft.certificate.thumbprint` to the new thumbprint, and, for an encrypted key, point the `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD` entry in `envVars` at the new password Secret. Each new pod starts with the new key, password and thumbprint, while the pods still running keep the old pair. Entra accepts every certificate on the app registration, so both pairs work during the rollout.
4. Wait until the rollout has finished (`kubectl rollout status deploy/outlook-semantic-mcp -n outlook-semantic-mcp`). A pod from the old rollout still signs with the old certificate, and deleting that certificate while such a pod runs makes the pod's token requests fail. Then connect a test user and delete the old certificate from the app registration and the old Secrets.

Do not overwrite the mounted Secret with the new key, or the password Secret with the new password. The chart sets `reloader.stakater.com/auto`, so Reloader restarts the pods as soon as the Secret changes, while the thumbprint still names the old certificate. Entra then answers every token request with `invalid_client`: no one can sign in, and token refreshes fail until the thumbprint matches the key again. Stored tokens are kept, so users do not have to sign in again once it does, but each waits up to 30 minutes, or as long as Entra's `Retry-After` asks, before the server tries their refresh again.

#### `MICROSOFT_WEBHOOK_SECRET`

Passed to Microsoft as the `clientState` field when creating Graph subscriptions. Microsoft returns it unchanged in every webhook payload — the server rejects any notification where the value does not match.

**What happens if it is changed:** All existing subscriptions break.

- **Live catch-up stops** — all incoming email notifications are rejected until subscriptions are recreated.
- **Full sync is unaffected** — it pulls directly from Microsoft Graph and does not use webhooks.
- **Emails received during the gap** are not ingested until subscriptions are recreated. Once a user calls `reconnect_inbox`, live catch-up picks them up from the last watermark.

**How to rotate:**

1. Generate a new secret: `openssl rand -hex 64`
2. Update the Kubernetes secret and redeploy the service
3. All users must call `reconnect_inbox` to recreate their subscriptions with the new secret

Plan this as a maintenance window — there is no zero-downtime rotation path.

#### `ENCRYPTION_KEY`

Encrypts Microsoft OAuth tokens at rest in PostgreSQL using AES-256-GCM. Tokens are decrypted in memory when the server needs to call Microsoft Graph.

**What happens if it is changed:** All stored tokens become unreadable. Every user's sync stops and all tool calls fail. Users must re-authenticate by calling `reconnect_inbox`.

**How to rotate:**

1. Generate a new key: `openssl rand -hex 32`
2. Update the Kubernetes secret and redeploy
3. All users must call `reconnect_inbox` to re-authenticate

Plan this as a maintenance window — there is no zero-downtime rotation path.

#### `AUTH_HMAC_SECRET`

Signs and validates OAuth session state during the MCP client authentication flow (HMAC-SHA256), preventing CSRF and session tampering during the OAuth redirect sequence.

**What happens if it is changed:** Only in-flight OAuth sessions are invalidated. Already-connected users are not affected — their existing tokens and subscriptions continue to work.

**How to rotate:**

1. Generate a new secret: `openssl rand -hex 32`
2. Update the Kubernetes secret and redeploy
3. Users mid-OAuth-flow will see an error and need to restart the flow; already-authenticated users are unaffected

This is the lowest-impact secret to rotate.

For the full security context, see [Secret Management](../technical/security.md#Secret-Management).

### Understanding Consent Flows

**This is standard Microsoft behavior, not Outlook Semantic MCP specific.** All Microsoft 365 apps use the same consent model.

With shared mailboxes off, no requested permission needs admin consent, so users can complete the full consent flow independently:

1. **User consent** — on first connection, the user sees the Microsoft consent screen and approves the listed permissions
2. **Optional admin pre-consent** — an admin can grant consent organisation-wide via Azure Portal to skip the per-user consent prompt

**User Reconnection Experience (The "Login Flicker"):**

After first connection, subsequent reconnections show a quick "flicker" (brief redirect sequence). This is **normal** — Microsoft validates the existing session through rapid OAuth redirects. See [FAQ - Login "Flicker"](../faq.md#Authentication-&-Permissions) for details.

For detailed explanation, see [Microsoft Graph Permissions - Understanding Consent Requirements](../technical/permissions.md#Understanding-Consent-Requirements).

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
