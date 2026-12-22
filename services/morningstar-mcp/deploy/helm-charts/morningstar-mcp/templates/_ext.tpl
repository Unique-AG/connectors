{{- define "base.deployment.container.app.env.ext" -}}
{{- include "chart.config.mcpEnv" . }}
{{- end -}}
