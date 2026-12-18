# outlook-semantic-mcp

An experimental MCP server for Outlook leveraging the Microsoft Graph API.

## Requirements

| Repository | Name | Version |
|------------|------|---------|
| oci://ghcr.io/unique-ag/helm | base | 0.1.0-3aa55e |

## Installation

Use OCI charts only. Prefer `getunique.azurecr.io`; `uniquecr.azurecr.io` is private and kept for consistency, and GHCR is maintained best-effort.

- `oci://getunique.azurecr.io/helm/outlook-semantic-mcp`
- `oci://uniquecr.azurecr.io/connectors/helm/outlook-semantic-mcp`
- `oci://ghcr.io/unique-ag/connectors/helm/outlook-semantic-mcp`

### Helm

```bash
helm template outlook-semantic-mcp \
  oci://getunique.azurecr.io/helm/outlook-semantic-mcp \
  --version <version>
```

### [`helmfile`](https://helmfile.readthedocs.io)

```yaml
# helmfile version v1.1.7
releases:
  - name: outlook-semantic-mcp
    chart: oci://getunique.azurecr.io/helm/outlook-semantic-mcp
    version: <version>
```

### [Argo Application](https://argo-cd.readthedocs.io/en/stable/user-guide/application-specification)

Pin the chart by OCI digest in GitOps. Keep the version as a comment for humans.

```yaml
spec:
  name: outlook-semantic-mcp
  sources:
    - repoURL: oci://getunique.azurecr.io/helm/outlook-semantic-mcp
      path: .
      targetRevision: sha256:<chart-digest> # <version>
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| deployment.metadata.annotations."reloader.stakater.com/auto" | string | `"true"` |  |
| deployment.revisionHistoryLimit | int | `3` |  |
| env.LOG_LEVEL | string | `"info"` |  |
| env.MAX_HEAP_MB | int | `850` |  |
| env.NODE_ENV | string | `"production"` |  |
| env.OTEL_EXPORTER_OTLP_ENDPOINT.if | string | `"{{ .Values.internalServices.dependencies.otelTraces.enabled }}"` |  |
| env.OTEL_EXPORTER_OTLP_ENDPOINT.value | string | `"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.otelTraces) }}"` |  |
| env.OTEL_EXPORTER_OTLP_TRACES_ENDPOINT.if | string | `"{{ .Values.internalServices.dependencies.otelTraces.enabled }}"` |  |
| env.OTEL_EXPORTER_OTLP_TRACES_ENDPOINT.value | string | `"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.otelTraces) }}/v1/traces"` |  |
| env.OTEL_EXPORTER_PROMETHEUS_HOST | string | `"0.0.0.0"` |  |
| env.OTEL_EXPORTER_PROMETHEUS_PORT | string | `"51346"` |  |
| env.OTEL_METRICS_EXPORTER | string | `"prometheus"` |  |
| envVars | list | `[]` | Environment variables from secrets. Example for loading secrets (uncomment and customize as needed):   envVars:     # For Zitadel authentication (required when authMode is 'external')     - name: UNIQUE_ZITADEL_CLIENT_SECRET       valueFrom:         secretKeyRef:           name: outlook-semantic-mcp-zitadel-secret           key: UNIQUE_ZITADEL_CLIENT_SECRET     # For proxy basic auth (required when proxyConfig.authMode is 'username_password').     # Keep credentials out of Helm values with os.environ/ references:     #   proxyConfig.username: os.environ/PROXY_USERNAME_SECRET     - name: PROXY_USERNAME_SECRET       valueFrom:         secretKeyRef:           name: outlook-semantic-mcp-secret           key: PROXY_USERNAME     - name: PROXY_PASSWORD       valueFrom:         secretKeyRef:           name: outlook-semantic-mcp-secret           key: PROXY_PASSWORD     # For an encrypted certificate key (required when mcpConfig.microsoft.authMode is 'certificate'     # and the key has a password)     - name: MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD       valueFrom:         secretKeyRef:           name: outlook-semantic-mcp-certificate-password           key: MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD |
| fullnameOverride | string | `"outlook-semantic-mcp"` |  |
| grafana.dashboard.enabled | bool | `true` | Enable Grafana dashboard ConfigMap creation |
| grafana.dashboard.folder | string | `"mcp-servers"` | Grafana folder where the dashboard will be placed |
| hooks.migration.command | string | `"cd /app && ./node_modules/.bin/drizzle-kit migrate\n"` |  |
| hooks.migration.enabled | bool | `true` |  |
| image.pullPolicy | string | `"IfNotPresent"` |  |
| image.registry | string | `"ghcr.io"` |  |
| image.repository | string | `"unique-ag/connectors/services/outlook-semantic-mcp"` |  |
| image.tag | string | `"6.0.1"` |  |
| ingress.additionalLabels | object | `{}` | Additional labels for the ingress resource |
| ingress.annotations | object | `{"konghq.com/plugins":"unique-route-metrics"}` | Annotations for the ingress resource |
| ingress.enabled | bool | `false` | Enable ingress resource creation |
| ingress.hosts | list | `[]` | Ingress hosts configuration |
| ingress.ingressClassName | string | `"kong"` | Ingress class name (e.g., nginx, traefik) |
| ingress.tls | list | `[]` | TLS configuration for the ingress |
| internalServices.dependencies.ingestion.name | string | `"ingestion"` |  |
| internalServices.dependencies.ingestion.podPort | int | `8080` |  |
| internalServices.dependencies.ingestion.servicePort | int | `8091` |  |
| internalServices.dependencies.otelTraces.enabled | bool | `false` |  |
| internalServices.dependencies.otelTraces.name | string | `"otel-traces"` |  |
| internalServices.dependencies.otelTraces.servicePort | int | `4318` |  |
| internalServices.dependencies.scopeManagement.name | string | `"scope-management"` |  |
| internalServices.dependencies.scopeManagement.podPort | int | `8080` |  |
| internalServices.dependencies.scopeManagement.servicePort | int | `8094` |  |
| internalServices.dependents.ingressGateway.name | string | `"gateway"` |  |
| internalServices.dependents.ingressGateway.namespace | string | `"system"` |  |
| mcpConfig | object | `{"app":{"directorySyncMode":"scheduled","excludedSensitivity":{"labels":[],"legacy":[]},"mcpBackend":"microsoft_graph_and_unique_api","mcpDebugMode":"disabled","selfUrl":"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}","tools":[]},"delegatedAccess":{"scan":"disabled"},"enabled":true,"ingestion":{"defaultMailFilters":{"ignoredContents":[],"ignoredSenders":[],"retentionWindowInDays":95}},"microsoft":{"allowedTenantIds":[],"authMode":"client_secret","certificate":{"privateKeyPath":"","thumbprint":""},"clientId":"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}","offlineAccess":"enabled","profileScopes":"enabled","signInTenantId":"common"},"unique":{"attachments":"enabled","ingestionServiceBaseUrl":"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.ingestion) }}","scopeManagementServiceBaseUrl":"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.scopeManagement) }}","serviceAuthMode":"cluster_local","serviceExtraHeaders":{},"zitadel":{"clientId":"{{ fail \"mcpConfig.unique.zitadel.clientId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","oauthTokenUrl":"{{ fail \"mcpConfig.unique.zitadel.oauthTokenUrl is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","projectId":"{{ fail \"mcpConfig.unique.zitadel.projectId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}"}}}` | Configuration for the deployed Outlook Semantic MCP Server, will be mapped to environment variables |
| mcpConfig.app | object | `{"directorySyncMode":"scheduled","excludedSensitivity":{"labels":[],"legacy":[]},"mcpBackend":"microsoft_graph_and_unique_api","mcpDebugMode":"disabled","selfUrl":"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}","tools":[]}` | Application configuration |
| mcpConfig.app.directorySyncMode | string | `"scheduled"` | How the folder cache is refreshed. Env var: DIRECTORY_SYNC_MODE   scheduled - a cron (directorySyncCronSchedule) and a scan at startup refresh every user's folders   on_demand - no cron and no startup scan. list_mailboxes_and_directories refreshes the caller's folders on               every call, and search_emails with a folder filter does when they are over 4 hours old.               Needs mcpBackend: microsoft_graph and delegatedAccess.scan: disabled. |
| mcpConfig.app.excludedSensitivity.labels | list | `[]` | Purview sensitivity label ids or names, matched ignoring case. Env var: EXCLUDED_SENSITIVITY_LABELS (JSON array) |
| mcpConfig.app.excludedSensitivity.legacy | list | `[]` | Legacy Outlook sensitivity flags: personal, private, confidential. Env var: EXCLUDED_LEGACY_SENSITIVITY (JSON array) |
| mcpConfig.app.mcpBackend | string | `"microsoft_graph_and_unique_api"` | Search backend. microsoft_graph_and_unique_api: dual backend, KB ingestion + semantic search (default). microsoft_graph: direct Graph search, no ingestion. Listing a sync or debug tool in tools then fails startup. |
| mcpConfig.app.mcpDebugMode | string | `"disabled"` | Debug mode for the MCP server. "enabled" adds debugging data to tool responses, and is    needed before a debug tool may be listed in tools. Env var: MCP_DEBUG_MODE |
| mcpConfig.app.selfUrl | string | `"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}"` | The URL of the MCP Server. Used for OAuth callbacks. The URL must be reachable from the redirect location, e.g. must be publicly accessible. example: https://outlook.mcp.unique.app |
| mcpConfig.app.tools | list | `[]` | Mandatory, non-empty list of the tools to register. Env var: MCP_TOOLS (JSON array).    A calendar tool needs Calendars.ReadWrite.Shared on the Entra app first. |
| mcpConfig.delegatedAccess | object | `{"scan":"disabled"}` | Delegated access configuration. Controls whether the service discovers shared mailbox access. |
| mcpConfig.delegatedAccess.scan | string | `"disabled"` | Scanning mode. Values: disabled | full_access_only | granular_access   disabled         - delegated access scanning is off (default). Also drops User.Read.All and the .Shared                      permissions; the draft tools and open_email accept only the user's own mailbox.   full_access_only - discovers Full Access (Read & Manage) delegation via /messages endpoint   granular_access  - discovers folder-level delegation via /mailFolders endpoint + runs verification Env var: DELEGATED_ACCESS_SCAN |
| mcpConfig.ingestion | object | `{"defaultMailFilters":{"ignoredContents":[],"ignoredSenders":[],"retentionWindowInDays":95}}` | Ingestion backend configuration. Required when mcpBackend is 'microsoft_graph_and_unique_api'. Omit entirely for 'microsoft_graph'. |
| mcpConfig.ingestion.defaultMailFilters | object | `{"ignoredContents":[],"ignoredSenders":[],"retentionWindowInDays":95}` | Required. Default mail filters applied when creating a new inbox configuration. retentionWindowInDays: limits sync to emails received within the last N days (rolling). Env var: INGESTION_DEFAULT_MAIL_FILTERS (JSON string) |
| mcpConfig.microsoft | object | `{"allowedTenantIds":[],"authMode":"client_secret","certificate":{"privateKeyPath":"","thumbprint":""},"clientId":"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}","offlineAccess":"enabled","profileScopes":"enabled","signInTenantId":"common"}` | Microsoft Graph API configuration |
| mcpConfig.microsoft.allowedTenantIds | list | `[]` | Entra tenant IDs (GUIDs) allowed to use the MCP server. Empty allows any tenant. A sign-in from an unlisted tenant is rejected, and a user whose tenant is removed loses access at their next Microsoft token refresh. example: ["d050ee55-f842-4802-8263-d802dc017162"] |
| mcpConfig.microsoft.authMode | string | `"client_secret"` | How the server proves to Microsoft Entra that it is the App Registration when it exchanges a sign-in code or refreshes a user token. Env var: MICROSOFT_AUTH_MODE   client_secret - sends MICROSOFT_CLIENT_SECRET, loaded from a secret, see envVars   certificate   - sends an assertion signed with the private key of a certificate uploaded to                   the App Registration. Set certificate below and mount the key with volumes and                   volumeMounts. Users still sign in themselves: the permissions stay delegated. |
| mcpConfig.microsoft.certificate | object | `{"privateKeyPath":"","thumbprint":""}` | Certificate the server authenticates with when authMode is certificate. Example, with the key under key.pem in the secret outlook-semantic-mcp-certificate:   volumes:     - name: tmp       emptyDir:         sizeLimit: 20Gi     - name: microsoft-certificate       secret:         secretName: outlook-semantic-mcp-certificate         items:           - key: key.pem             path: key.pem   volumeMounts:     - name: tmp       mountPath: /tmp     - name: microsoft-certificate       mountPath: /app/microsoft-certificate       readOnly: true   mcpConfig.microsoft.certificate.privateKeyPath: /app/microsoft-certificate/key.pem An encrypted key's password is loaded from a secret into MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD, see envVars. |
| mcpConfig.microsoft.certificate.privateKeyPath | string | `""` | Path of the certificate's PEM private key in the container. Must be an RSA key of at least 2048 bits. Env var: MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH |
| mcpConfig.microsoft.certificate.thumbprint | string | `""` | Thumbprint of the certificate: the SHA-1 thumbprint the App Registration lists (40 hex characters) or its SHA-256 thumbprint (64). Colons, as openssl prints them, are fine. Env var: MICROSOFT_CERTIFICATE_THUMBPRINT |
| mcpConfig.microsoft.clientId | string | `"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}"` | The client ID of the Microsoft App Registration example: 12345678-1234-1234-1234-123456789012 |
| mcpConfig.microsoft.offlineAccess | string | `"enabled"` | Whether sign-in requests offline_access, so Microsoft returns a refresh token. Env var: MICROSOFT_OFFLINE_ACCESS   enabled  - the server refreshes Microsoft tokens and runs background jobs with them   disabled - no refresh token: the MCP session ends when the Microsoft sign-in would. Needs              app.mcpBackend: microsoft_graph, app.directorySyncMode: on_demand, delegatedAccess.scan: disabled              and auth.refreshTokenExpiresInSeconds of at most 3600. |
| mcpConfig.microsoft.profileScopes | string | `"enabled"` | Whether sign-in requests the profile and email scopes. openid is always requested. The profile is read from Microsoft Graph GET /me, so disabling them changes nothing the server stores. Env var: MICROSOFT_PROFILE_SCOPES |
| mcpConfig.microsoft.signInTenantId | string | `"common"` | Sign-in tenant ID the OAuth login should open. Set a GUID when sign-in must use the Enterprise Application (service principal) in a foreign tenant. Leave as "common" when users choose their directory at login. Independent of clientId/clientSecret; not the tenant that owns the app registration. |
| mcpConfig.unique | object | `{"attachments":"enabled","ingestionServiceBaseUrl":"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.ingestion) }}","scopeManagementServiceBaseUrl":"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.scopeManagement) }}","serviceAuthMode":"cluster_local","serviceExtraHeaders":{},"zitadel":{"clientId":"{{ fail \"mcpConfig.unique.zitadel.clientId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","oauthTokenUrl":"{{ fail \"mcpConfig.unique.zitadel.oauthTokenUrl is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","projectId":"{{ fail \"mcpConfig.unique.zitadel.projectId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}"}}` | Unique API configuration |
| mcpConfig.unique.attachments | string | `"enabled"` | Whether the draft tools attach files from the Unique knowledge base (unique://content/...). Unique is needed, and the settings below are rendered, in microsoft_graph_and_unique_api mode or when this is enabled. Values: enabled or disabled. Env var: UNIQUE_ATTACHMENTS |
| mcpConfig.unique.ingestionServiceBaseUrl | string | `"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.ingestion) }}"` | Base URL for Unique ingestion service; auto-derived from internalServices.dependencies.ingestion override with an explicit URL when serviceAuthMode is external, e.g. https://api.unique.app/ingestion |
| mcpConfig.unique.scopeManagementServiceBaseUrl | string | `"{{ include \"base.internalService.url\" (dict \"root\" . \"dep\" .Values.internalServices.dependencies.scopeManagement) }}"` | Base URL for Unique scope management; auto-derived from internalServices.dependencies.scopeManagement override with an explicit URL when serviceAuthMode is external, e.g. https://api.unique.app/scope-management |
| mcpConfig.unique.serviceAuthMode | string | `"cluster_local"` | Authentication mode for Unique API services possible values: cluster_local, external cluster_local: communicates using in-cluster URLs with service headers external: communicates using external URLs with app key authentication |
| mcpConfig.unique.serviceExtraHeaders | object | `{}` | Extra headers to send with requests to Unique API services (JSON string) For cluster_local mode: '{"x-company-id": "...", "x-user-id": "..."}' |
| mcpConfig.unique.zitadel | object | `{"clientId":"{{ fail \"mcpConfig.unique.zitadel.clientId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","oauthTokenUrl":"{{ fail \"mcpConfig.unique.zitadel.oauthTokenUrl is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}","projectId":"{{ fail \"mcpConfig.unique.zitadel.projectId is mandatory when serviceAuthMode is external. Override in your deployment values.\" }}"}` | Optional. Whether to store emails internally in the Unique knowledge base. To override: storeInternally: enabled Or set env var directly: UNIQUE_STORE_INTERNALLY=enabled Zitadel config |
| nameOverride | string | `"outlook-semantic-mcp"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[0].matchName | string | `"login.microsoftonline.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[1].matchName | string | `"graph.microsoft.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[2].matchPattern | string | `"*.microsoft.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[3].matchName | string | `"outlook.office.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[4].matchName | string | `"outlook.office365.com"` |  |
| networkPolicy.baseline.egress.microsoft.toPorts[0].ports[0].port | string | `"443"` |  |
| networkPolicy.baseline.egress.microsoft.toPorts[0].ports[0].protocol | string | `"TCP"` |  |
| networkPolicy.baseline.ephemeralPorts.enabled | bool | `false` |  |
| networkPolicy.baseline.prometheus.namespace | string | `"system"` |  |
| networkPolicy.egressDeny[0].toCIDR[0] | string | `"169.254.169.254/32"` |  |
| networkPolicy.egressDeny[0].toCIDR[1] | string | `"10.0.0.0/8"` |  |
| networkPolicy.egressDeny[0].toCIDR[2] | string | `"172.16.0.0/12"` |  |
| networkPolicy.egressDeny[0].toCIDR[3] | string | `"192.168.0.0/16"` |  |
| networkPolicy.enableDefaultDeny.egress | bool | `true` |  |
| networkPolicy.enableDefaultDeny.ingress | bool | `true` |  |
| networkPolicy.enabled | bool | `false` |  |
| networkPolicy.flavor | string | `"cilium"` |  |
| podLabels."logging.unique.app/format" | string | `"pino-json"` |  |
| ports.application | int | `51345` |  |
| ports.metrics | int | `51346` |  |
| postgresql.connection.sslMode | string | `"verify"` |  |
| postgresql.enabled | bool | `true` |  |
| probes.enabled | bool | `true` |  |
| probes.liveness.failureThreshold | int | `6` |  |
| probes.liveness.httpGet.path | string | `"/probe"` |  |
| probes.liveness.httpGet.port | string | `"http"` |  |
| probes.liveness.initialDelaySeconds | int | `10` |  |
| probes.liveness.periodSeconds | int | `5` |  |
| probes.readiness.failureThreshold | int | `6` |  |
| probes.readiness.httpGet.path | string | `"/probe"` |  |
| probes.readiness.httpGet.port | string | `"http"` |  |
| probes.readiness.initialDelaySeconds | int | `10` |  |
| probes.readiness.periodSeconds | int | `5` |  |
| probes.startup.failureThreshold | int | `30` |  |
| probes.startup.httpGet.path | string | `"/probe"` |  |
| probes.startup.httpGet.port | string | `"http"` |  |
| probes.startup.initialDelaySeconds | int | `10` |  |
| probes.startup.periodSeconds | int | `10` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.alert | string | `"OutlookSemanticMcpGraphQLErrors"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.annotations.description | string | `"The Outlook Semantic MCP server is experiencing GraphQL API errors (4xx/5xx responses). Current error rate: {{ $value | humanizePercentage }}."` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.annotations.runbook | string | `"1. Inspect application logs for specific error messages\n2. Check for recent deployments or configuration changes\n3. Verify network connectivity between MCP server and GraphQL API\n4. Verify authentication credentials and token validity\n5. Check for rate limiting or throttling issues\n"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.annotations.summary | string | `"Outlook Semantic MCP GraphQL API errors detected"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.expr | string | `"(\n  sum(rate(outlook_semantic_mcp_unique_graphql_api_request_duration_seconds_count{http_status_class=~\"4xx|5xx\"}[5m]))\n  /\n  sum(rate(outlook_semantic_mcp_unique_graphql_api_request_duration_seconds_count[5m]))\n) > 0.01\n"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.for | string | `"30s"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.labels.alertGroup | string | `"outlook-semantic-mcp"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpGraphQLErrors.labels.severity | string | `"warning"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.alert | string | `"OutlookSemanticMcpUniqueAPIErrors"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.annotations.description | string | `"The Outlook Semantic MCP server is experiencing Unique REST API errors (4xx/5xx responses). Current error rate: {{ $value | humanizePercentage }}."` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.annotations.runbook | string | `"1. Inspect application logs for specific error messages\n2. Check for recent deployments or configuration changes (both the MCP server and the Unique Services)\n3. Verify network connectivity between MCP server and Unique Services\n4. Verify service user settings and permissions within Unique\n"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.annotations.summary | string | `"Outlook Semantic MCP Unique REST API errors detected"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.expr | string | `"(\n  sum(rate(outlook_semantic_mcp_unique_rest_api_request_duration_seconds_count{http_status_class=~\"4xx|5xx\"}[5m]))\n  /\n  sum(rate(outlook_semantic_mcp_unique_rest_api_request_duration_seconds_count[5m]))\n) > 0.01\n"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.for | string | `"30s"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.labels.alertGroup | string | `"outlook-semantic-mcp"` |  |
| prometheus.additionalAlerts.OutlookSemanticMcpUniqueAPIErrors.labels.severity | string | `"warning"` |  |
| proxyConfig | object | `{"authMode":"none","enabled":true}` | HTTP proxy configuration for external API calls Required for environments where internet access is only available through a proxy. When enabled, PROXY_* env vars are rendered into the deployment and hook job via templates/_ext.tpl. |
| proxyConfig.authMode | string | `"none"` | Proxy authentication mode none: proxy disabled no_auth: proxy enabled, no authentication username_password: username/password authentication ssl_tls: TLS client certificate authentication |
| rabbitmq.connection | object | `{}` |  |
| rabbitmq.enabled | bool | `true` |  |
| resources.limits.memory | string | `"1Gi"` |  |
| resources.requests.cpu | int | `1` |  |
| resources.requests.memory | string | `"512Mi"` |  |
| routes.hostname | string | `""` |  |
| selectorComponentLabel | string | `"server"` |  |
| service.port | int | `80` |  |
| serviceAccount.enabled | bool | `true` |  |
| volumeMounts[0].mountPath | string | `"/tmp"` |  |
| volumeMounts[0].name | string | `"tmp"` |  |
| volumes[0].emptyDir.sizeLimit | string | `"20Gi"` |  |
| volumes[0].name | string | `"tmp"` |  |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)
