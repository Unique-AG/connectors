{{/*
Chart-specific helpers. Generic identity/label helpers are provided by the base library (base.fullname, base.labels.common, etc.).
*/}}

{{/*
All mcpConfig environment variables, shared by deployment and hook job containers.
*/}}
{{- define "chart.config.mcpEnv" -}}
- name: SELF_URL
  value: {{ tpl .Values.mcpConfig.app.selfUrl . | quote }}
- name: MICROSOFT_CLIENT_ID
  value: {{ tpl .Values.mcpConfig.microsoft.clientId . | quote }}
{{- if .Values.mcpConfig.microsoft.signInTenantId }}
- name: MICROSOFT_SIGN_IN_TENANT_ID
  value: {{ .Values.mcpConfig.microsoft.signInTenantId | quote }}
{{- end }}
{{- if .Values.mcpConfig.microsoft.adminConsentRedirectUri }}
- name: MICROSOFT_ADMIN_CONSENT_REDIRECT_URI
  value: {{ .Values.mcpConfig.microsoft.adminConsentRedirectUri | quote }}
{{- end }}
{{- with .Values.mcpConfig.microsoft.allowedTenantIds }}
- name: MICROSOFT_ALLOWED_TENANT_IDS
  value: {{ join "," . | quote }}
{{- end }}
- name: AUTH_ACCESS_TOKEN_EXPIRES_IN_SECONDS
  value: {{ .Values.mcpConfig.auth.accessTokenExpiresInSeconds | quote }}
- name: AUTH_REFRESH_TOKEN_EXPIRES_IN_SECONDS
  value: {{ .Values.mcpConfig.auth.refreshTokenExpiresInSeconds | quote }}
- name: AUTH_DISABLE_RATE_LIMITING
  value: {{ .Values.mcpConfig.auth.disableRateLimiting | default false | quote }}
{{- end -}}
