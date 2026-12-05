{{/* mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00 */}}
{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/*
mcpConfig as container env vars. A field renders only when set: a string or extraRedirectHosts
when not empty, any other value when not null, so 0, false and an empty allowlist still render.
*/}}
{{- define "chart.config.mcpEnv" -}}
{{- $config := .Values.mcpConfig }}
{{- $auth := $config.auth }}
{{- $morningstar := $config.morningstar }}
{{- if and $config.server.stateful (or (gt (int .Values.replicaCount) 1) (.Values.autoscaling).enabled (.Values.keda).enabled (.Values.eventBasedAutoscaling).enabled) }}
{{- fail "mcpConfig.server.stateful keeps each session in one pod's memory: set replicaCount to 1, and autoscaling.enabled, keda.enabled and eventBasedAutoscaling.enabled to false" }}
{{- end }}
- name: MCP_AUTH_ENCRYPTION_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $auth.encryptionKey.secretName | quote }}
      key: {{ $auth.encryptionKey.secretKey | quote }}
{{- $strings := list
  (list $config.server.baseUrl "MCP_BASE_URL")
  (list $morningstar.apiUrl "UPSTREAM_API_URL")
  (list $morningstar.mcpUrl "UPSTREAM_MCP_URL")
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
  (list $config.server.stateful "MCP_STATEFUL_HTTP")
  (list $auth.storePassword "MCP_AUTH_STORE_PASSWORD")
  (list $auth.maxFailedSignIns "MCP_AUTH_MAX_FAILED_SIGN_INS")
  (list $auth.failedSignInWindowMinutes "MCP_AUTH_FAILED_SIGN_IN_WINDOW_MINUTES")
  (list $auth.accessTokenMinutes "MCP_AUTH_ACCESS_TOKEN_MINUTES")
  (list $auth.refreshTokenDays "MCP_AUTH_REFRESH_TOKEN_DAYS")
  (list $morningstar.timeoutSeconds "UPSTREAM_TIMEOUT_SECONDS")
  (list $morningstar.retry.maxAttempts "UPSTREAM_RETRY_MAX_ATTEMPTS")
  (list $morningstar.retry.maxWaitSeconds "UPSTREAM_RETRY_MAX_WAIT_SECONDS")
}}
{{- range $pair := $values }}
{{- if not (kindIs "invalid" (first $pair)) }}
- name: {{ last $pair }}
  value: {{ first $pair | toString | quote }}
{{- end }}
{{- end }}
{{- if $auth.extraRedirectHosts }}
- name: MCP_AUTH_EXTRA_REDIRECT_HOSTS
  value: {{ join "," $auth.extraRedirectHosts | quote }}
{{- end }}
{{- $lists := list
  (list $auth.allowedRedirectHosts "MCP_AUTH_ALLOWED_REDIRECT_HOSTS")
  (list $auth.allowedRedirectSchemes "MCP_AUTH_ALLOWED_REDIRECT_SCHEMES")
}}
{{- range $pair := $lists }}
{{- if not (kindIs "invalid" (first $pair)) }}
- name: {{ last $pair }}
  value: {{ join "," (first $pair) | quote }}
{{- end }}
{{- end }}
{{- if $config.logging.libraryLevels }}
- name: LIBRARY_LOG_LEVELS
  value: {{ toJson $config.logging.libraryLevels | quote }}
{{- end }}
{{- end -}}
