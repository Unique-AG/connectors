{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/*
mcpConfig as container env vars. A redirect allowlist renders even when [], since an empty
variable replaces the app default; null leaves it unset.
*/}}
{{- define "chart.config.mcpEnv" -}}
{{- $auth := .Values.mcpConfig.auth | default dict }}
{{- $authEnv := list
  (list "allowedRedirectHosts" "AUTH_ALLOWED_REDIRECT_HOSTS")
  (list "allowedRedirectSchemes" "AUTH_ALLOWED_REDIRECT_SCHEMES")
}}
{{- range $pair := $authEnv }}
{{- $items := index $auth (first $pair) }}
{{- if not (kindIs "invalid" $items) }}
- name: {{ last $pair }}
  value: {{ join "," $items | quote }}
{{- end }}
{{- end }}
{{- $extraHosts := index $auth "extraRedirectHosts" }}
{{- if $extraHosts }}
- name: AUTH_EXTRA_REDIRECT_HOSTS
  value: {{ join "," $extraHosts | quote }}
{{- end }}
{{- end -}}
