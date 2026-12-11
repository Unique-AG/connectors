{{/* mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T10:07:08+00:00 */}}
{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/* mcpConfig as environment variables; unset values are skipped. Secrets stay out of it. */}}
{{- define "chart.config.mcpEnv" -}}
{{- $c := .Values.mcpConfig }}
{{- $env := dict
  "MCP_BASE_URL" (tpl ($c.app.publicBaseUrl | default "") .)
  "ZITADEL_BASE_URL" (tpl ($c.zitadel.baseUrl | default "") .)
  "ZITADEL_CLIENT_ID" ($c.zitadel.clientId | default "")
  "ZITADEL_ORG_ID" ($c.zitadel.orgId | default "")
  "MCP_RATE_LIMIT_TOOL_CALLS_PER_WINDOW" ($c.rateLimit.toolCallsPerWindow | default "")
  "MCP_RATE_LIMIT_WINDOW_SECONDS" ($c.rateLimit.windowSeconds | default "")
}}
{{- range $name, $value := $env }}
{{- if $value }}
- name: {{ $name }}
  value: {{ $value | quote }}
{{- end }}
{{- end }}
{{- end -}}

{{/* The Zitadel host the pods call over https, as a JSON list. The Zefix and SHAB hosts are in values. */}}
{{- define "chart.egressHosts" -}}
{{- list (tpl .Values.mcpConfig.zitadel.baseUrl . | urlParse).hostname | toJson }}
{{- end -}}
