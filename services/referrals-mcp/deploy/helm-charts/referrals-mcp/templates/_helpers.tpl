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
{{- $network := $config.network | default dict }}
{{- $jobs := $config.jobs | default dict }}
{{- $logging := $config.logging | default dict }}
{{- $webSearch := $config.webSearch | default dict }}
{{- $credits := $config.credits | default dict }}
{{- $signIn := dict }}
{{- if ne ($auth.mode | default "client") "none" }}
{{- $signIn = $auth }}
{{- end }}
{{- $strings := list
  (list $server.baseUrl "MCP_BASE_URL")
  (list $auth.mode "MCP_AUTH_MODE")
  (list $unique.apiUrl "UPSTREAM_API_URL")
  (list $unique.companyId "UPSTREAM_COMPANY_ID")
  (list $unique.appId "UPSTREAM_APP_ID")
  (list $network.spaceId "NETWORK_SPACE_ID")
  (list $credits.stripeMode "STRIPE_MODE")
  (list $credits.currency "CREDITS_CURRENCY")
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
  (list $signIn.accessTokenMinutes "MCP_AUTH_ACCESS_TOKEN_MINUTES")
  (list $signIn.refreshTokenDays "MCP_AUTH_REFRESH_TOKEN_DAYS")
  (list $unique.timeoutSeconds "UPSTREAM_TIMEOUT_SECONDS")
  (list $retry.maxAttempts "UPSTREAM_RETRY_MAX_ATTEMPTS")
  (list $retry.maxWaitSeconds "UPSTREAM_RETRY_MAX_WAIT_SECONDS")
  (list $network.maxRunSeconds "NETWORK_MAX_RUN_SECONDS")
  (list $jobs.waitSeconds "JOBS_WAIT_SECONDS")
  (list $jobs.pollIntervalSeconds "JOBS_POLL_INTERVAL_SECONDS")
  (list $jobs.maxJobsPerUser "JOBS_MAX_JOBS_PER_USER")
  (list $jobs.sweepIntervalSeconds "JOBS_SWEEP_INTERVAL_SECONDS")
  (list $jobs.keepResultsBusinessDays "JOBS_KEEP_RESULTS_BUSINESS_DAYS")
  (list $jobs.resultsTimezone "JOBS_RESULTS_TIMEZONE")
  (list $webSearch.enabled "WEB_SEARCH_ENABLED")
  (list $webSearch.maxRunningPerClient "WEB_SEARCH_MAX_RUNNING_PER_CLIENT")
  (list $credits.enabled "CREDITS_ENABLED")
  (list $credits.startingCredits "CREDITS_STARTING_CREDITS")
  (list $credits.signUpCredits "CREDITS_SIGN_UP_CREDITS")
  (list $credits.selfRegistration "CREDITS_SELF_REGISTRATION")
  (list $credits.selfRegisteredMaxRunningJobs "CREDITS_SELF_REGISTERED_MAX_RUNNING_JOBS")
  (list $credits.rechargeBelow "CREDITS_RECHARGE_BELOW")
  (list $credits.maxRechargesPerDay "CREDITS_MAX_RECHARGES_PER_DAY")
}}
{{- range $pair := $values }}
{{- if not (kindIs "invalid" (first $pair)) }}
- name: {{ last $pair }}
  value: {{ first $pair | toString | quote }}
{{- end }}
{{- end }}
{{- /* Not through tpl, so braces stay the prompt's; toJson keeps its line breaks. */}}
{{- if $network.prompt }}
- name: NETWORK_PROMPT
  value: {{ toJson $network.prompt }}
{{- end }}
{{- /* No secret here: each client's is MCP_AUTH_CLIENT_SECRET__<ALIAS>. */}}
{{- if $signIn.clients }}
{{- $clients := list }}
{{- range $entry := $signIn.clients }}
{{- $rendered := dict "id" $entry.id "alias" $entry.alias }}
{{- if not (kindIs "invalid" $entry.maxRunningJobs) }}
{{- $_ := set $rendered "max_running_jobs" $entry.maxRunningJobs }}
{{- end }}
{{- $clients = append $clients $rendered }}
{{- end }}
- name: MCP_AUTH_CLIENTS
  value: {{ toJson $clients | quote }}
{{- end }}
{{- if $unique.userIds }}
- name: UPSTREAM_USER_IDS
  value: {{ toJson $unique.userIds | quote }}
{{- end }}
{{- if $signIn.redirectUris }}
- name: MCP_AUTH_REDIRECT_URIS
  value: {{ toJson $signIn.redirectUris | quote }}
{{- end }}
{{- /* An empty map is a setting too: every tool is free. */}}
{{- if not (kindIs "invalid" $credits.toolCosts) }}
- name: CREDITS_TOOL_COSTS
  value: {{ toJson $credits.toolCosts | quote }}
{{- end }}
{{- if $credits.packs }}
- name: CREDITS_PACKS
  value: {{ toJson $credits.packs | quote }}
{{- end }}
{{- if $logging.libraryLevels }}
- name: LIBRARY_LOG_LEVELS
  value: {{ toJson $logging.libraryLevels | quote }}
{{- end }}
{{- end -}}
