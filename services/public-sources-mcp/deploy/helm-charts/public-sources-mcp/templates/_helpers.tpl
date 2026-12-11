{{/* mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00 */}}
{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/*
mcpConfig as container env vars. A field renders only when set: a string when not empty, any
other value when not null, so 0 and false still render.
*/}}
{{- define "chart.config.mcpEnv" -}}
{{- $config := .Values.mcpConfig }}
{{- $client := dict }}
{{- if eq $config.auth.mode "client" }}
{{- $client = $config.auth.client }}
{{- end }}
{{- $strings := list
  (list $config.server.baseUrl "MCP_BASE_URL")
  (list $config.auth.mode "MCP_AUTH_MODE")
  (list $client.clientId "MCP_AUTH_CLIENT_ID")
  (list $client.tokenEndpointAuthMethod "MCP_AUTH_TOKEN_ENDPOINT_AUTH_METHOD")
  (list $config.unique.apiUrl "UPSTREAM_API_URL")
  (list $config.unique.companyId "UPSTREAM_COMPANY_ID")
  (list $config.unique.userId "UPSTREAM_USER_ID")
  (list $config.reports.spaceId "REPORTS_SPACE_ID")
  (list $config.logging.level "LOG_LEVEL")
  (list $config.logging.diagnosticsDataPolicy "LOGS_DIAGNOSTICS_DATA_POLICY")
  (list $config.logging.errorDetailsPolicy "ERROR_DETAILS_POLICY")
}}
{{- range $pair := $strings }}
{{- if first $pair }}
- name: {{ last $pair }}
  value: {{ tpl (first $pair) $ | quote }}
{{- end }}
{{- end }}
{{- $values := list
  (list $client.accessTokenMinutes "MCP_AUTH_ACCESS_TOKEN_MINUTES")
  (list $client.refreshTokenDays "MCP_AUTH_REFRESH_TOKEN_DAYS")
  (list $config.unique.timeoutSeconds "UPSTREAM_TIMEOUT_SECONDS")
  (list $config.unique.retry.maxAttempts "UPSTREAM_RETRY_MAX_ATTEMPTS")
  (list $config.unique.retry.maxWaitSeconds "UPSTREAM_RETRY_MAX_WAIT_SECONDS")
  (list $config.reports.maxEntries "REPORTS_MAX_ENTRIES")
  (list $config.reports.waitSeconds "REPORTS_WAIT_SECONDS")
  (list $config.reports.pollIntervalSeconds "REPORTS_POLL_INTERVAL_SECONDS")
  (list $config.reports.maxRunSeconds "REPORTS_MAX_RUN_SECONDS")
  (list $config.reports.unreadWarnSeconds "REPORTS_UNREAD_WARN_SECONDS")
}}
{{- range $pair := $values }}
{{- if not (kindIs "invalid" (first $pair)) }}
- name: {{ last $pair }}
  value: {{ first $pair | toString | quote }}
{{- end }}
{{- end }}
{{- if $client.redirectUris }}
- name: MCP_AUTH_REDIRECT_URIS
  value: {{ toJson $client.redirectUris | quote }}
{{- end }}
{{- if $config.logging.libraryLevels }}
- name: LIBRARY_LOG_LEVELS
  value: {{ toJson $config.logging.libraryLevels | quote }}
{{- end }}
{{- end -}}
