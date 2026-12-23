<!-- confluence-page-id: 2064449566 -->
<!-- confluence-space-key: PUBDOC -->

## Deployment Modes

**Choose your mode before following any other step in this guide** — prerequisites, configuration, and verification differ by mode. See [Configuration — Deployment Modes](./configuration.md#Deployment-Modes) for the full feature and configuration comparison.

## Prerequisites

Before deploying the Outlook Semantic MCP Server, ensure you have:

- Kubernetes cluster (1.25+)
- Helm 3.x installed
- PostgreSQL 17+ database
- RabbitMQ 4+ instance
- Kong Gateway 3+ with public access configured (Kong is the default but any ingress controller that supports the required routing will work)
- Microsoft Entra ID app registration ([Authentication Guide](./authentication.md))
- Public DNS hostname for webhook callbacks

## Microsoft Credential

The server authenticates to Entra as the app registration with a client secret or with a certificate, set by `MICROSOFT_AUTH_MODE` (Helm `mcpConfig.microsoft.authMode`). Pick one per deployment before you create any credential or secret; [Authentication — App Registration](./authentication.md#App-Registration) describes both. Then configure only the column of the credential you picked:

| What | Client secret | Certificate |
|------|---------------|-------------|
| App registration | A client secret, from the Terraform module's `confidential_clients` or the portal | An uploaded certificate and no client secret; see [Certificate instead of a client secret](./authentication.md#Certificate-instead-of-a-client-secret) |
| Terraform and Key Vault | The secret from `confidential_clients`, which the Entra module stores in Key Vault, or one from the portal in the secrets module's placeholder; see [Provisioning with Terraform](#Provisioning-with-Terraform-(recommended)) | The private key as a Key Vault secret, and no client secret placeholder; see [Provisioning with Terraform](#Provisioning-with-Terraform-(recommended)) |
| Kubernetes Secrets | `MICROSOFT_CLIENT_SECRET` in `outlook-semantic-mcp-secrets` | `outlook-semantic-mcp-certificate` with the key `key.pem`, and `outlook-semantic-mcp-certificate-password` for an encrypted key |
| `envVars` | `MICROSOFT_CLIENT_SECRET` | `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD`, for an encrypted key only |
| `volumes`, `volumeMounts` | The chart's defaults | The chart's defaults plus the key's Secret |
| `mcpConfig.microsoft` | `clientId`; `authMode` defaults to `client_secret` | `clientId`, `authMode: certificate`, `certificate.privateKeyPath` and `certificate.thumbprint` |

[Microsoft Credential Values](#Microsoft-Credential-Values) has the Helm values for each.

## Helm Chart

The Outlook Semantic MCP Server is deployed using a Helm chart built on Unique's `base` chart, which provides the deployment, the migration job, the database and queue connections, monitoring and network policies.

### Add Helm Repository

```bash
helm registry login ghcr.io
```

Use a GitHub Personal Access Token (PAT) with `read:packages` scope as the password.

### Install

```bash
helm install outlook-semantic-mcp oci://ghcr.io/unique-ag/helm-charts/outlook-semantic-mcp \
  --namespace outlook-semantic-mcp \
  --create-namespace \
  --values values.yaml
```

### Upgrade

```bash
helm upgrade outlook-semantic-mcp oci://ghcr.io/unique-ag/helm-charts/outlook-semantic-mcp \
  --namespace outlook-semantic-mcp \
  --values values.yaml
```

## Required Secrets

The required secrets depend on the service auth mode and the [Microsoft credential](#Microsoft-Credential). For the full reference (format, description, and generation commands), see [Configuration — Required Secrets](./configuration.md#Required-Secrets).

### Provisioning with Terraform (recommended)

A Terraform module is provided to provision all secrets in Azure Key Vault:

```
deploy/terraform/azure/outlook-semantic-mcp-secrets/
```

This module:

- **Auto-generates** cryptographic secrets (`AUTH_HMAC_SECRET`, `ENCRYPTION_KEY`, `MICROSOFT_WEBHOOK_SECRET`) using secure random bytes and stores them in Azure Key Vault.
- **Creates placeholders** for manually managed secrets (`DATABASE_URL`, `AMQP_URL`, `MICROSOFT_CLIENT_SECRET`, `UNIQUE_ZITADEL_CLIENT_SECRET`) that must be set directly in Azure Key Vault after provisioning.
- Supports **secret rotation** via the `rotation_counter` field of each `secrets_to_create` entry. The map replaces the module's default, so pass all three entries when you rotate one.

Once secrets are in Azure Key Vault, sync them to Kubernetes using the [External Secrets Operator](https://external-secrets.io/) (ESO). Create an `ExternalSecret` resource that references each Key Vault entry and produces the corresponding Kubernetes secret.

**Client secret:**

- From the Entra application module's `confidential_clients`: the module already stores the secret in Key Vault, under the name its `client_secrets` output gives. Sync that secret into the `MICROSOFT_CLIENT_SECRET` key of `outlook-semantic-mcp-secrets`, and leave out the placeholder with the map below.
- From the portal: keep the module's default `secrets_placeholders`, put the value into `manual-outlook-semantic-mcp-client-secret`, and sync that into the `MICROSOFT_CLIENT_SECRET` key of `outlook-semantic-mcp-secrets`.

**Certificate:** the deployment has no `MICROSOFT_CLIENT_SECRET`, so leave out the placeholder with the map below.

- A certificate created in Key Vault with the content type `application/x-pem-file` has its private key in the Key Vault secret of the same name (the default content type gives a `.pfx`, which the server cannot read; see [Certificate instead of a client secret](./authentication.md#Certificate-instead-of-a-client-secret)); reference that secret in the `ExternalSecret`, not the certificate object, which holds no key. For a certificate made elsewhere, store the key first: `az keyvault secret set --vault-name <vault> --name <name> --file key.pem`.
- Sync the key into the `outlook-semantic-mcp-certificate` Secret under the key `key.pem`. Pin the secret's version in the `ExternalSecret` (`remoteRef.version`), and in the certificate's policy set the lifetime action to email contacts rather than auto-renew. Otherwise a renewed key reaches the pods while the thumbprint still names the old certificate, and every token request fails. Rotate as [Certificate instead of a client secret](./authentication.md#Certificate-instead-of-a-client-secret) describes.
- A key from Key Vault is not encrypted. If you store an encrypted key, also store its password and sync it into the `outlook-semantic-mcp-certificate-password` Secret under the key `MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD`.

To leave out the client secret placeholder, pass the whole `secrets_placeholders` map, since it replaces the module's default:

```hcl
secrets_placeholders = {
  outlook-semantic-mcp-client-secret  = { create = false }
  outlook-semantic-mcp-database-url   = {}
  outlook-semantic-mcp-amqp-url       = {}
  outlook-semantic-mcp-zitadel-secret = {}
}
```

See [Authentication Guide](./authentication.md) for Terraform usage details on the Entra application module.

### Manual provisioning

If you are not using Terraform and ESO, create the Kubernetes secrets directly:

```bash
kubectl create secret generic outlook-semantic-mcp-secrets \
  --namespace outlook-semantic-mcp \
  --from-literal=DATABASE_URL="postgresql://user:<percent-encoded-password>@host:5432/outlook_semantic_mcp" \
  --from-literal=AMQP_URL="amqp://user:password@rabbitmq:5672/outlook-semantic-mcp" \
  --from-literal=MICROSOFT_WEBHOOK_SECRET="$(openssl rand -hex 64)" \
  --from-literal=AUTH_HMAC_SECRET="$(openssl rand -hex 32)" \
  --from-literal=ENCRYPTION_KEY="$(openssl rand -hex 32)"
```

Percent-encode the password in `DATABASE_URL`: `p@ss#w0rd/1` becomes `p%40ss%23w0rd%2F1`. [Special characters in the database password](./configuration.md#Special-characters-in-the-database-password) has a one-liner that encodes it.

**Client secret:** add `--from-literal=MICROSOFT_CLIENT_SECRET="<from-entra-app-registration>"` to that command.

**Certificate:** create a Secret for the private key (`key.pem`, from [Certificate instead of a client secret](./authentication.md#Certificate-instead-of-a-client-secret)), plus one for its password if the key is encrypted. The names match the examples in `values.yaml`:

```bash
kubectl create secret generic outlook-semantic-mcp-certificate \
  --namespace outlook-semantic-mcp \
  --from-file=key.pem=./key.pem

# Only for an encrypted key
kubectl create secret generic outlook-semantic-mcp-certificate-password \
  --namespace outlook-semantic-mcp \
  --from-literal=MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD="<key-password>"
```

For `external` service auth:

```bash
kubectl create secret generic outlook-semantic-mcp-zitadel-secret \
  --namespace outlook-semantic-mcp \
  --from-literal=UNIQUE_ZITADEL_CLIENT_SECRET="<your-zitadel-client-secret>"
```

## Minimal Values Configuration

### Mode A Minimal Values Example

The following example uses `cluster_local` service auth mode. The chart builds `DATABASE_URL` and `AMQP_URL` from `postgresql.connection` and `rabbitmq.connection`, and the Unique service URLs from `internalServices.dependencies` (see [Configuration — cluster_local](./configuration.md#cluster_local-(Default))); the other secrets are referenced individually with `secretKeyRef`.

For `external` service auth, set the Unique URLs and the Zitadel settings instead, and load `UNIQUE_ZITADEL_CLIENT_SECRET` through `envVars`; see [Configuration — external](./configuration.md#external).

```yaml
postgresql:
  connection:
    url:
      fromSecret:
        name: outlook-semantic-mcp-secrets
        key: DATABASE_URL

rabbitmq:
  connection:
    url:
      fromSecret:
        name: outlook-semantic-mcp-secrets
        key: AMQP_URL

envVars:
  - name: MICROSOFT_WEBHOOK_SECRET
    valueFrom:
      secretKeyRef:
        name: outlook-semantic-mcp-secrets
        key: MICROSOFT_WEBHOOK_SECRET
  - name: AUTH_HMAC_SECRET
    valueFrom:
      secretKeyRef:
        name: outlook-semantic-mcp-secrets
        key: AUTH_HMAC_SECRET
  - name: ENCRYPTION_KEY
    valueFrom:
      secretKeyRef:
        name: outlook-semantic-mcp-secrets
        key: ENCRYPTION_KEY
  # Plus the entries for your Microsoft credential, see Microsoft Credential Values

internalServices:
  dependencies:
    ingestion:
      namespace: <unique-namespace>
    scopeManagement:
      namespace: <unique-namespace>

mcpConfig:
  app:
    selfUrl: https://outlook.semantic.mcp.example.com
    mcpBackend: microsoft_graph_and_unique_api
    # Mandatory: the tools to register. See Configuration — MCP_TOOLS.
    tools:
      - list_mailboxes_and_directories
      - list_categories
      - draft_email
      - update_draft_email
      - add_attachments_to_draft_email
      - remove_attachments_from_draft_email
      - lookup_contacts
      - search_emails
      - fetch_next_search_pages
      - open_email
      - sync_progress
      - verify_inbox_connection
      - delete_inbox_data
      - reconnect_inbox

  microsoft:
    clientId: "12345678-1234-1234-1234-123456789012"
    # Plus the settings for your Microsoft credential, see Microsoft Credential Values

  unique:
    serviceAuthMode: cluster_local
    # The Unique service URLs come from internalServices.dependencies; see Configuration — cluster_local
    serviceExtraHeaders:
      x-company-id: "<your-company-id>"
      x-user-id: "<your-service-account-user-id>"

  ingestion:
    # IMPORTANT: `retentionWindowInDays` is mandatory — the application will not start without it.
    # Adjust it to control how far back the initial email sync goes. Setting a large value can
    # cause very large initial syncs for users with large mailboxes, potentially taking hours
    # and consuming significant Microsoft Graph API quota.
    defaultMailFilters:
      retentionWindowInDays: 95
      ignoredContents: []
      ignoredSenders: []
```

**PostgreSQL backups:** Strongly recommended. Without a backup, all users must re-authenticate and full sync restarts from scratch. See [Disaster Recovery — Backup Recommendations](./disaster-recovery.md#Backup-recommendations).

**Note:** Ingress is disabled by default. Enable it and configure hosts/TLS in the `ingress` section of your `values.yaml`. The chart defaults to `ingressClassName: kong` but any ingress controller can be used. The application listens on port `51345` (set via `ports.application` in the Helm values; the default `9542` only applies outside Helm). MCP servers need to be hosted on their own domain because the OAuth redirect URI (`<SELF_URL>/auth/callback`) must resolve to this service — sharing a domain with other services would cause routing conflicts. Ensure your ingress allows large request bodies (for attachment uploads) and has appropriate timeouts for long-running OAuth flows.

For Mode B, see [Mode B Minimal Values Example](./configuration.md#Mode-B-Minimal-Values-Example). Add the values for your credential from below to it as well.

### Microsoft Credential Values

These values apply in Mode A and Mode B. Merge the ones for the credential you picked into the minimal values above: add the `envVars` entries to the existing `envVars` list, since a second `envVars` key would replace the first, and the keys under `mcpConfig.microsoft` to the existing `microsoft` block. [Microsoft Credential](#Microsoft-Credential) lists what each credential needs.

#### Client secret

```yaml
envVars:
  - name: MICROSOFT_CLIENT_SECRET
    valueFrom:
      secretKeyRef:
        name: outlook-semantic-mcp-secrets
        key: MICROSOFT_CLIENT_SECRET
```

`mcpConfig.microsoft.authMode` defaults to `client_secret`, so `mcpConfig` needs nothing more.

#### Certificate

Mount the key and set the certificate, and leave `MICROSOFT_CLIENT_SECRET` out of `envVars`. Keep the `tmp` volume: setting `volumes` and `volumeMounts` replaces the chart's defaults.

```yaml
envVars:
  # Only for an encrypted key:
  - name: MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD
    valueFrom:
      secretKeyRef:
        name: outlook-semantic-mcp-certificate-password
        key: MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD

volumes:
  - name: tmp
    emptyDir:
      sizeLimit: 20Gi
  - name: microsoft-certificate
    secret:
      secretName: outlook-semantic-mcp-certificate
      items:
        - key: key.pem
          path: key.pem

volumeMounts:
  - name: tmp
    mountPath: /tmp
  - name: microsoft-certificate
    mountPath: /app/microsoft-certificate
    readOnly: true

mcpConfig:
  microsoft:
    authMode: certificate
    certificate:
      privateKeyPath: /app/microsoft-certificate/key.pem
      thumbprint: "<SHA-1 or SHA-256 thumbprint, 40 or 64 hex characters, colons allowed>"
```

See [Certificate instead of a client secret](./authentication.md#Certificate-instead-of-a-client-secret) for creating and uploading the certificate.

## Database Migration

Database migrations run automatically on deployment via a Helm hook:

```yaml
hooks:
  migration:
    enabled: true
    command: |
      cd /app && ./node_modules/.bin/drizzle-kit migrate
```

To run migrations manually:

```bash
kubectl exec -it deploy/outlook-semantic-mcp -n outlook-semantic-mcp -- sh -c 'cd /app && ./node_modules/.bin/drizzle-kit migrate'
```

## Health Checks

The service exposes health endpoints:

| Endpoint | Purpose |
|----------|---------|
| `/probe` | Kubernetes liveness and readiness probe (configured via the Helm chart's probe settings) |

## Monitoring

### Prometheus Metrics

Metrics are exposed on port `51346` at `/metrics`.

```yaml
ports:
  metrics: 51346
env:
  OTEL_EXPORTER_PROMETHEUS_HOST: "0.0.0.0"
  OTEL_EXPORTER_PROMETHEUS_PORT: "51346"
  OTEL_METRICS_EXPORTER: "prometheus"
```

### Grafana Dashboard

A Grafana dashboard is automatically created when enabled:

```yaml
grafana:
  dashboard:
    enabled: true
    folder: mcp-servers
```

### Prometheus Alerts

The chart includes alerts for GraphQL and Unique API errors (`prometheus.additionalAlerts`), next to the `base` chart's default alerts (`prometheus.defaultAlerts`). They render as `PrometheusRule` resources, together with the metrics monitor, whenever the cluster has the Prometheus Operator's `monitoring.coreos.com/v1` CRDs. To opt out of all Prometheus resources:

```yaml
prometheus:
  enabled: false
```

To switch off one of the `base` chart's alert groups only, for example where Argo CD is not used, set `prometheus.defaultAlerts.<group>.enabled: false` (`argocd`, `kubernetesApplication` or `kubernetesResources`).

## Network Policies

If your cluster enforces network policies, the following traffic must be allowed for the service to function correctly.

### Ingress (who calls the service)

| Source | Port | Purpose |
|--------|------|---------|
| API Gateway (e.g. Kong) | `51345` (TCP) | MCP tool requests from MCP clients; OAuth redirect callbacks from user browsers; Microsoft Graph webhook notifications |
| Prometheus | `51346` (TCP) | Metrics scraping |
| kubelet | `51345` (TCP) | Startup, liveness, and readiness probes |

> **Note:** The API Gateway is the single ingress point for all external traffic. Microsoft Graph calls the service directly (via `MICROSOFT_PUBLIC_WEBHOOK_URL`) to deliver webhook notifications, and user browsers redirect to it at the end of the OAuth flow — both routes must be reachable from the public internet through the gateway.

### Egress (what the service calls)

| Destination | Port | Purpose | Mode |
|-------------|------|---------|------|
| DNS (kube-dns) | `53` (UDP/TCP) | Cluster DNS resolution | Both |
| PostgreSQL | `5432` (TCP) | Database access | Both |
| RabbitMQ | `5672` (TCP) | Message queue | Both |
| Unique ingestion service (`internalServices.dependencies.ingestion`) | `8080` (TCP, pod port) | Ingestion and file upload, with `cluster_local` service auth | Both, when Unique is needed |
| Unique scope management service (`internalServices.dependencies.scopeManagement`) | `8080` (TCP, pod port) | Scopes and users, with `cluster_local` service auth | Both, when Unique is needed |
| Unique API and Zitadel token URL | `443` (TCP) | With `external` service auth | Both, when Unique is needed |
| `login.microsoftonline.com`, `graph.microsoft.com` | `443` (TCP) | Microsoft OAuth and Graph API | Both |
| `outlook.office.com`, `outlook.office365.com` | `443` (TCP) | Attachment upload sessions (Microsoft Graph) | Both |

With `networkPolicy.enabled: true` the chart renders a `CiliumNetworkPolicy`, so the cluster needs Cilium. Without Cilium, leave network policies off in the chart and write your own policy from the tables above.

The policy's rules come from these values; change them to match your cluster:

- Ingress from the gateway: `internalServices.dependents.ingressGateway` (default: pods labelled `app.kubernetes.io/name: gateway` in the namespace `system`).
- Ingress from Prometheus: `networkPolicy.baseline.prometheus` (default: pods labelled `app.kubernetes.io/name: prometheus` in the namespace `system`).
- Egress to Microsoft: `networkPolicy.baseline.egress.microsoft`.
- Egress to the Unique services: `internalServices.dependencies`.
- Egress to PostgreSQL and RabbitMQ set through `connection.host` as a literal host or `fromKubernetesService`: derived from that host. A host from `fromSecret` or `fromConfigMap` gets no rule; add it to `networkPolicy.egress`.
- Anything else, such as PostgreSQL or RabbitMQ reached through `connection.url` or a host from a Secret or ConfigMap, the Unique API and Zitadel with `external` service auth, or a proxy: add it to `networkPolicy.egress`.

The policy also denies egress to private and link-local ranges (`networkPolicy.egressDeny`), and a deny wins over any allow. The deny does not apply to pods in the cluster. If PostgreSQL, RabbitMQ, the proxy, or the Unique API with `external` service auth has a private IP outside the cluster, set `networkPolicy.egressDeny` without the range that covers it; the list replaces the default.

## Terraform Modules

Terraform modules are available for:

- **Entra Application**: `deploy/terraform/azure/outlook-semantic-mcp-entra-application/`
- **Secrets Management**: `deploy/terraform/azure/outlook-semantic-mcp-secrets/` (provisions the secrets in Azure Key Vault; see [Provisioning with Terraform](#Provisioning-with-Terraform-(recommended)))

See [Authentication Guide](./authentication.md) for Terraform usage.
