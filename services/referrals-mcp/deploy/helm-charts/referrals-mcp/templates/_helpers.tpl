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
{{- /* An overlay's null removes a map; read it as empty. A missing mode is the app's, client. */}}
{{- $server := $config.server | default dict }}
{{- $auth := $config.auth | default dict }}
{{- $unique := $config.unique | default dict }}
{{- $retry := $unique.retry | default dict }}
{{- $reports := $config.reports | default dict }}
{{- $network := $config.network | default dict }}
{{- $jobs := $config.jobs | default dict }}
{{- $logging := $config.logging | default dict }}
{{- $client := dict }}
{{- if ne ($auth.mode | default "client") "none" }}
{{- $client = $auth.client | default dict }}
{{- end }}
{{- $strings := list
  (list $server.baseUrl "MCP_BASE_URL")
  (list $auth.mode "MCP_AUTH_MODE")
  (list $client.clientId "MCP_AUTH_CLIENT_ID")
  (list $unique.apiUrl "UPSTREAM_API_URL")
  (list $unique.companyId "UPSTREAM_COMPANY_ID")
  (list $unique.userId "UPSTREAM_USER_ID")
  (list $unique.appId "UPSTREAM_APP_ID")
  (list $reports.spaceId "REPORTS_SPACE_ID")
  (list $network.spaceId "NETWORK_SPACE_ID")
  (list $logging.level "LOG_LEVEL")
  (list $logging.diagnosticsDataPolicy "LOGS_DIAGNOSTICS_DATA_POLICY")
  (list $logging.errorDetailsPolicy "ERROR_DETAILS_POLICY")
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
  (list $unique.timeoutSeconds "UPSTREAM_TIMEOUT_SECONDS")
  (list $retry.maxAttempts "UPSTREAM_RETRY_MAX_ATTEMPTS")
  (list $retry.maxWaitSeconds "UPSTREAM_RETRY_MAX_WAIT_SECONDS")
  (list $reports.maxRunSeconds "REPORTS_MAX_RUN_SECONDS")
  (list $network.maxRunSeconds "NETWORK_MAX_RUN_SECONDS")
  (list $jobs.maxEntries "JOBS_MAX_ENTRIES")
  (list $jobs.waitSeconds "JOBS_WAIT_SECONDS")
  (list $jobs.pollIntervalSeconds "JOBS_POLL_INTERVAL_SECONDS")
  (list $jobs.unreadWarnSeconds "JOBS_UNREAD_WARN_SECONDS")
}}
{{- range $pair := $values }}
{{- if not (kindIs "invalid" (first $pair)) }}
- name: {{ last $pair }}
  value: {{ first $pair | toString | quote }}
{{- end }}
{{- end }}
{{- /* Not through tpl, so braces stay the prompt's; toJson keeps its line breaks. */}}
{{- if $reports.prompt }}
- name: REPORTS_PROMPT
  value: {{ toJson $reports.prompt }}
{{- end }}
{{- if $network.prompt }}
- name: NETWORK_PROMPT
  value: {{ toJson $network.prompt }}
{{- end }}
{{- if $client.redirectUris }}
- name: MCP_AUTH_REDIRECT_URIS
  value: {{ toJson $client.redirectUris | quote }}
{{- end }}
{{- if $logging.libraryLevels }}
- name: LIBRARY_LOG_LEVELS
  value: {{ toJson $logging.libraryLevels | quote }}
{{- end }}
{{- end -}}
