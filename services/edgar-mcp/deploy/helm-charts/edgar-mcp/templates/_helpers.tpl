{{/* mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00 */}}
{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/*
mcpConfig as container env vars. A field renders only when set: a string when not empty, any
other value when not null, so 0 and false still render.
*/}}
{{- define "chart.config.mcpEnv" -}}
{{- $config := .Values.mcpConfig }}
{{- $zitadel := dict }}
{{- if eq $config.auth.mode "zitadel" }}
{{- $zitadel = $config.auth.zitadel }}
{{- end }}
{{- $strings := list
  (list $config.server.baseUrl "MCP_BASE_URL")
  (list $config.auth.mode "MCP_AUTH_MODE")
  (list $zitadel.baseUrl "ZITADEL_BASE_URL")
  (list $zitadel.clientId "ZITADEL_CLIENT_ID")
  (list $zitadel.orgId "ZITADEL_ORG_ID")
  (list $config.sec.userAgent "SEC_USER_AGENT")
  (list (join "," $config.tools) "MCP_TOOLS")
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
  (list $config.sec.requestsPerSecond "SEC_REQUESTS_PER_SECOND")
  (list $config.sec.maxConcurrentRequests "SEC_MAX_CONCURRENT_REQUESTS")
  (list $config.sec.toolWaitSeconds "SEC_TOOL_WAIT_SECONDS")
  (list $config.sec.throttlePauseSeconds "SEC_THROTTLE_PAUSE_SECONDS")
  (list $config.sec.leaseSeconds "SEC_LEASE_SECONDS")
  (list $config.sec.timeoutSeconds "SEC_TIMEOUT_SECONDS")
  (list $config.responseCache.maxBytes "RESPONSE_CACHE_MAX_BYTES")
  (list $config.rateLimit.toolCallsPerWindow "MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW")
  (list $config.rateLimit.windowSeconds "MCP_RATE_LIMIT_WINDOW_SECONDS")
}}
{{- range $pair := $values }}
{{- $value := first $pair }}
{{- if not (kindIs "invalid" $value) }}
- name: {{ last $pair }}
{{- /* YAML numbers arrive as floats, which toString writes as 2e+09 from a million up. */}}
{{- if eq (float64 $value) (float64 (int64 $value)) }}
  value: {{ int64 $value | toString | quote }}
{{- else }}
  value: {{ $value | toString | quote }}
{{- end }}
{{- end }}
{{- end }}
{{- if $config.logging.libraryLevels }}
- name: LIBRARY_LOG_LEVELS
  value: {{ toJson $config.logging.libraryLevels | quote }}
{{- end }}
{{- end -}}
