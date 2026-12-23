# teams-mcp

An experimental MCP server for Teams leveraging the Microsoft Graph API.

## Requirements

| Repository | Name | Version |
|------------|------|---------|
| oci://ghcr.io/unique-ag/helm | base | 0.1.0-4c726f |

## Installation

Use OCI charts only. Prefer `getunique.azurecr.io`; `uniquecr.azurecr.io` is private and kept for consistency, and GHCR is maintained best-effort.

- `oci://getunique.azurecr.io/helm/teams-mcp`
- `oci://uniquecr.azurecr.io/connectors/helm/teams-mcp`
- `oci://ghcr.io/unique-ag/connectors/helm/teams-mcp`

### Helm

```bash
helm template teams-mcp \
  oci://getunique.azurecr.io/helm/teams-mcp \
  --version <version>
```

### [`helmfile`](https://helmfile.readthedocs.io)

```yaml
# helmfile version v1.1.7
releases:
  - name: teams-mcp
    chart: oci://getunique.azurecr.io/helm/teams-mcp
    version: <version>
```

### [Argo Application](https://argo-cd.readthedocs.io/en/stable/user-guide/application-specification)

Pin the chart by OCI digest in GitOps. Keep the version as a comment for humans.

```yaml
spec:
  name: teams-mcp
  sources:
    - repoURL: oci://getunique.azurecr.io/helm/teams-mcp
      path: .
      targetRevision: sha256:<chart-digest> # <version>
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| deployment.metadata.annotations."reloader.stakater.com/auto" | string | `"true"` |  |
| deployment.revisionHistoryLimit | int | `3` |  |
| env.LOG_LEVEL | string | `"info"` |  |
| env.MAX_HEAP_MB | int | `1920` |  |
| env.NODE_ENV | string | `"production"` |  |
| env.OTEL_EXPORTER_PROMETHEUS_HOST | string | `"0.0.0.0"` |  |
| env.OTEL_EXPORTER_PROMETHEUS_PORT | string | `"51346"` |  |
| env.OTEL_METRICS_EXPORTER | string | `"prometheus"` |  |
| envVars | list | `[]` | Environment variables from secrets (required secrets listed at bottom of file) |
| fullnameOverride | string | `"teams-mcp"` |  |
| grafana.dashboard.enabled | bool | `true` | Enable Grafana dashboard ConfigMap creation |
| grafana.dashboard.folder | string | `"mcp-servers"` | Grafana folder where the dashboard will be placed |
| hooks.migration.command | string | `"cd /app && ./node_modules/.bin/drizzle-kit migrate\n"` |  |
| hooks.migration.enabled | bool | `true` |  |
| image.pullPolicy | string | `"IfNotPresent"` |  |
| image.registry | string | `"ghcr.io"` |  |
| image.repository | string | `"unique-ag/connectors/services/teams-mcp"` |  |
| image.tag | string | `"0.4.12"` |  |
| ingress.additionalLabels | object | `{}` | Additional labels for the ingress resource |
| ingress.annotations | object | `{"konghq.com/plugins":"unique-route-metrics"}` | Annotations for the ingress resource |
| ingress.enabled | bool | `false` | Enable ingress resource creation |
| ingress.hosts | list | `[]` | Ingress hosts configuration |
| ingress.ingressClassName | string | `"kong"` | Ingress class name (e.g., nginx, traefik) |
| ingress.tls | list | `[]` | TLS configuration for the ingress |
| internalServices.dependents.ingressGateway.name | string | `"gateway"` |  |
| internalServices.dependents.ingressGateway.namespace | string | `"system"` |  |
| mcpConfig | object | `{"app":{"selfUrl":"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}"},"auth":{"accessTokenExpiresInSeconds":60,"refreshTokenExpiresInSeconds":2592000},"enabled":true,"microsoft":{"allowedTenantIds":[],"clientId":"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}","signInTenantId":"common"}}` | Configuration for the deployed Teams MCP Server, will be mapped to environment variables |
| mcpConfig.app | object | `{"selfUrl":"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}"}` | Application configuration |
| mcpConfig.app.selfUrl | string | `"{{ fail \"mcpConfig.app.selfUrl is mandatory. Override in your deployment values.\" }}"` | The URL of the MCP Server. Used for OAuth callbacks. The URL must be reachable from the redirect location, e.g. must be publicly accessible. example: https://teams.mcp.unique.app |
| mcpConfig.auth | object | `{"accessTokenExpiresInSeconds":60,"refreshTokenExpiresInSeconds":2592000}` | Authentication configuration for the MCP server |
| mcpConfig.auth.accessTokenExpiresInSeconds | int | `60` | Access token expiration time in seconds |
| mcpConfig.auth.refreshTokenExpiresInSeconds | int | `2592000` | Refresh token expiration time in seconds (default: 30 days) |
| mcpConfig.microsoft | object | `{"allowedTenantIds":[],"clientId":"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}","signInTenantId":"common"}` | Microsoft Graph API configuration |
| mcpConfig.microsoft.allowedTenantIds | list | `[]` | Entra tenant IDs (GUIDs) allowed to use the MCP server. Empty allows any tenant. A sign-in from an unlisted tenant is rejected, and a user whose tenant is removed loses access at their next Microsoft token refresh. example: ["d050ee55-f842-4802-8263-d802dc017162"] |
| mcpConfig.microsoft.clientId | string | `"{{ fail \"mcpConfig.microsoft.clientId is mandatory. Override in your deployment values.\" }}"` | The client ID of the Microsoft App Registration example: 12345678-1234-1234-1234-123456789012 |
| mcpConfig.microsoft.signInTenantId | string | `"common"` | Sign-in tenant ID the OAuth login should open. Set a GUID when sign-in must use the Enterprise Application (service principal) in a foreign tenant. Leave as "common" when users choose their directory at login. Independent of clientId/clientSecret; not the tenant that owns the app registration. |
| nameOverride | string | `"teams-mcp"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[0].matchName | string | `"login.microsoftonline.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[1].matchName | string | `"graph.microsoft.com"` |  |
| networkPolicy.baseline.egress.microsoft.toFQDNs[2].matchPattern | string | `"*.microsoft.com"` |  |
| networkPolicy.baseline.egress.microsoft.toPorts[0].ports[0].port | string | `"443"` |  |
| networkPolicy.baseline.egress.microsoft.toPorts[0].ports[0].protocol | string | `"TCP"` |  |
| networkPolicy.baseline.prometheus.namespace | string | `"system"` |  |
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
| rabbitmq.enabled | bool | `false` |  |
| resources.limits.memory | string | `"2048Mi"` |  |
| resources.requests.cpu | int | `1` |  |
| resources.requests.memory | string | `"1984Mi"` |  |
| routes.hostname | string | `""` |  |
| selectorComponentLabel | string | `"server"` |  |
| service.port | int | `80` |  |
| serviceAccount.enabled | bool | `true` |  |
| volumeMounts[0].mountPath | string | `"/tmp"` |  |
| volumeMounts[0].name | string | `"tmp"` |  |
| volumes[0].emptyDir.sizeLimit | string | `"64Mi"` |  |
| volumes[0].name | string | `"tmp"` |  |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)
