{{/*
Names and labels. Every object is called by the release's full name ("opendmt3" for a release called opendmt3,
"dmt3-opendmt3" for one called dmt3).
*/}}

{{/* The chart's name, or nameOverride. */}}
{{- define "opendmt3.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* The objects' name: fullnameOverride, else the release's name with the chart's unless it holds it already. */}}
{{- define "opendmt3.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* The labels the pod is selected by: never changed after install, which a Deployment refuses. */}}
{{- define "opendmt3.selectorLabels" -}}
app.kubernetes.io/name: {{ include "opendmt3.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Every label of the chart's objects. */}}
{{- define "opendmt3.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "opendmt3.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/* "repository:tag", the tag defaulting to the chart's appVersion (the server the chart was released with). */}}
{{- define "opendmt3.image" -}}
{{- printf "%s:%s" .Values.image.repository (toString (.Values.image.tag | default .Chart.AppVersion)) -}}
{{- end -}}

{{/* The Secret holding the first account's password: the owner's own, or the chart's. */}}
{{- define "opendmt3.adminSecret" -}}
{{- .Values.admin.existingSecret | default (printf "%s-admin" (include "opendmt3.fullname" .)) -}}
{{- end -}}

{{/* The Secret holding the metrics' token: the owner's own, or the chart's (none: no token asked for). */}}
{{- define "opendmt3.metricsSecret" -}}
{{- if .Values.metrics.existingSecret -}}
{{ .Values.metrics.existingSecret }}
{{- else if .Values.metrics.token -}}
{{ printf "%s-metrics" (include "opendmt3.fullname" .) }}
{{- end -}}
{{- end -}}

{{/* The Secret holding the trusted authorities: the owner's own, or the chart's (none: only the system's). */}}
{{- define "opendmt3.trustSecret" -}}
{{- if .Values.trust.existingSecret -}}
{{ .Values.trust.existingSecret }}
{{- else if .Values.trust.ca -}}
{{ printf "%s-trust" (include "opendmt3.fullname" .) }}
{{- end -}}
{{- end -}}

{{/* The Secret holding the sign-in providers' secrets: the owner's own, or the chart's (none: none given). */}}
{{- define "opendmt3.signInSecret" -}}
{{- if .Values.signIn.existingSecret -}}
{{ .Values.signIn.existingSecret }}
{{- else if .Values.signIn.secrets -}}
{{ printf "%s-sign-in" (include "opendmt3.fullname" .) }}
{{- end -}}
{{- end -}}

{{/* The sign-in providers' secrets as files, <provider key>.<field> each, one a line (none: no provider names one).
Refused at install: a provider without a key, a secret among a provider's plain fields (it would sit in the pod's spec),
a provider's secrets with no Secret to read them from, and one the chart's own Secret does not hold. */}}
{{- define "opendmt3.signInFiles" -}}
{{- range $p := .Values.signIn.providers }}
{{- if not $p.key }}
{{- fail "signIn.providers: each provider has a key" }}
{{- end }}
{{- range $field := list "client_secret" "bind_password" "tls_key" }}
{{- if hasKey $p $field }}
{{- fail (printf "signIn.providers: %s's %s is a secret: name it in its secrets, its value in %s as %s.%s"
          $p.key $field "signIn.existingSecret or signIn.secrets" $p.key $field) }}
{{- end }}
{{- end }}
{{- range $field := ($p.secrets | default list) }}
{{- $name := printf "%s.%s" $p.key $field }}
{{- if not (or $.Values.signIn.existingSecret $.Values.signIn.secrets) }}
{{- fail (printf "signIn.providers: %s names its %s: give signIn.existingSecret or signIn.secrets" $p.key $field) }}
{{- end }}
{{- if and (not $.Values.signIn.existingSecret) (not (hasKey $.Values.signIn.secrets $name)) }}
{{- fail (printf "signIn.secrets has no %s" $name) }}
{{- end }}
{{ $name }}
{{- end }}
{{- end }}
{{- end -}}

{{/* The sign-in providers' keys in their order, as OPENDMT3_SIGNIN_PROVIDERS lists them. */}}
{{- define "opendmt3.signInKeys" -}}
{{- $keys := list -}}
{{- range .Values.signIn.providers -}}
{{- $keys = append $keys (toString .key) -}}
{{- end -}}
{{- join "," $keys -}}
{{- end -}}

{{/* A sign-in provider's field as its variable takes it: a list of addresses as one line, any other list (groups) as
JSON, the rest as written. Called with (list field value). */}}
{{- define "opendmt3.signInValue" -}}
{{- $field := index . 0 -}}
{{- $value := index . 1 -}}
{{- if kindIs "slice" $value -}}
{{- if eq $field "urls" -}}
{{ join " " $value }}
{{- else -}}
{{ toJson $value }}
{{- end -}}
{{- else -}}
{{ $value }}
{{- end -}}
{{- end -}}

{{/* The cache the server is told of (docs/server.md "A cache"), none by default: a cache of the owner's (cache.url) or
the chart's own Valkey (cache.valkey.enabled). Refused at install: both at once, and a Secret with no cache to sign in
to. */}}
{{- define "opendmt3.cacheChecked" -}}
{{- if and .Values.cache.url .Values.cache.valkey.enabled }}
{{- fail "cache.url names a cache of yours and cache.valkey.enabled makes the chart's own: set one of them" }}
{{- end }}
{{- if and .Values.cache.existingSecret (not .Values.cache.url) (not .Values.cache.valkey.enabled) }}
{{- fail "cache.existingSecret holds a cache's password: name that cache in cache.url, or set cache.valkey.enabled" }}
{{- end }}
{{- end -}}

{{/* The chart's Valkey's name: its Service, Deployment and Secret. */}}
{{- define "opendmt3.cacheName" -}}
{{- printf "%s-cache" (include "opendmt3.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* The chart's Valkey's pod labels: never the server's (app.kubernetes.io/name differs), so no Service of the
server's ever selects it. */}}
{{- define "opendmt3.cacheSelectorLabels" -}}
app.kubernetes.io/name: valkey
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: cache
{{- end -}}

{{/* Every label of the chart's Valkey's objects: Valkey's own name and version, part of this release's server. */}}
{{- define "opendmt3.cacheLabels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "opendmt3.cacheSelectorLabels" . }}
app.kubernetes.io/part-of: {{ include "opendmt3.name" . }}
app.kubernetes.io/version: {{ .Values.cache.valkey.image.tag | toString | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/* The Secret the cache's password is read from: the owner's own, the chart's Valkey's, or none. */}}
{{- define "opendmt3.cacheSecret" -}}
{{- if .Values.cache.existingSecret -}}
{{ .Values.cache.existingSecret }}
{{- else if .Values.cache.valkey.enabled -}}
{{ include "opendmt3.cacheName" . }}
{{- end -}}
{{- end -}}

{{/* The cache as the server reads it: its address (the chart's Valkey's Service, or the owner's), the password as a
file. The server's container alone: the first account's init container never asks the cache. */}}
{{- define "opendmt3.cacheEnv" -}}
{{- include "opendmt3.cacheChecked" . }}
{{- if .Values.cache.valkey.enabled }}
# The chart's Valkey, by its Service's name in this namespace.
- name: OPENDMT3_CACHE
  value: {{ printf "redis://%s:6379/0" (include "opendmt3.cacheName" .) | quote }}
{{- else if .Values.cache.url }}
# The owner's cache, its address without a password.
- name: OPENDMT3_CACHE
  value: {{ .Values.cache.url | quote }}
{{- end }}
{{- if include "opendmt3.cacheSecret" . }}
- name: OPENDMT3_CACHE_PASSWORD_FILE
  value: /etc/opendmt3/cache/password
{{- end }}
{{- end -}}

{{/* The volume's claim: the owner's own, or the chart's. */}}
{{- define "opendmt3.claim" -}}
{{- .Values.persistence.existingClaim | default (printf "%s-data" (include "opendmt3.fullname" .)) -}}
{{- end -}}

{{/*
The game's port as the cabinets reach it, which the server also listens on, so the site tells launchers the right one:
the node's port with type NodePort when one is named, else the Service's port.
*/}}
{{- define "opendmt3.gamePort" -}}
{{- if and (eq .Values.game.service.type "NodePort") .Values.game.service.nodePort -}}
{{ .Values.game.service.nodePort }}
{{- else -}}
{{ .Values.game.service.port }}
{{- end -}}
{{- end }}

{{/* The services of this layout, a Deployment each (docs/server.md "The services apart"): all of them in one pod, or
game, site and admin apart (layout: split), as JSON for fromJsonArray. */}}
{{- define "opendmt3.roles" -}}
{{- if eq .Values.layout "split" -}}["game","site","admin"]{{- else -}}["all"]{{- end -}}
{{- end -}}

{{/* The Deployment the server's own commands are run in (an account made, a song list read): the one pod's, or the
admin service's, which has the data folder and the database as the others have. */}}
{{- define "opendmt3.commandDeployment" -}}
{{ include "opendmt3.fullname" . }}{{ if eq .Values.layout "split" }}-admin{{ end }}
{{- end -}}

{{/* The pods' affinity for a service (called with (list $ service)): the owner's, and for a split on a ReadWriteOnce
claim, which mounts on one node alone, the three kept on the same node (a ReadWriteMany class lets them spread). The
owner's own rules stay beside it. */}}
{{- define "opendmt3.affinity" -}}
{{- $root := index . 0 -}}
{{- $affinity := deepCopy ($root.Values.affinity | default dict) -}}
{{- if and (ne (index . 1) "all") (eq $root.Values.persistence.accessMode "ReadWriteOnce") -}}
{{- $rule := "requiredDuringSchedulingIgnoredDuringExecution" -}}
{{- $together := dict "topologyKey" "kubernetes.io/hostname" "labelSelector"
      (dict "matchLabels" (include "opendmt3.selectorLabels" $root | fromYaml)) -}}
{{- $pods := get $affinity "podAffinity" | default dict -}}
{{- $_ := set $pods $rule (append (get $pods $rule | default list) $together) -}}
{{- $_ := set $affinity "podAffinity" $pods -}}
{{- end -}}
{{- if $affinity -}}
{{ toYaml $affinity }}
{{- end -}}
{{- end -}}

{{/* The database server and the trusted authorities as the server reads them: the authorities' file, the server's
address without a password, the password and the client pair as files. The server's container and the first account's
init container take the same, so the first account is made in the database the server serves from. */}}
{{- define "opendmt3.databaseEnv" -}}
{{- if include "opendmt3.trustSecret" . }}
# The trusted authorities, from their Secret's file (the deployment's: fixed on the Server tab).
- name: OPENDMT3_TRUST_CA_FILE
  value: /etc/opendmt3/trust/ca.crt
{{- end }}
{{- with .Values.database.url }}
# The database server, its address without a password; the password and the client pair from files.
- name: OPENDMT3_DATABASE
  value: {{ . | quote }}
{{- end }}
{{- if .Values.database.existingSecret }}
- name: OPENDMT3_DB_PASSWORD_FILE
  value: /etc/opendmt3/database/password
{{- end }}
{{- if .Values.database.clientSecret }}
- name: OPENDMT3_DB_TLS_CERT_FILE
  value: /etc/opendmt3/database-client/tls.crt
- name: OPENDMT3_DB_TLS_KEY_FILE
  value: /etc/opendmt3/database-client/tls.key
{{- end }}
{{- end -}}

{{/* Where opendmt3.databaseEnv's files are: each Secret's volume, read only. */}}
{{- define "opendmt3.databaseMounts" -}}
{{- if include "opendmt3.trustSecret" . }}
- name: trust
  mountPath: /etc/opendmt3/trust
  readOnly: true
{{- end }}
{{- if .Values.database.existingSecret }}
- name: database-password
  mountPath: /etc/opendmt3/database
  readOnly: true
{{- end }}
{{- if .Values.database.clientSecret }}
- name: database-client
  mountPath: /etc/opendmt3/database-client
  readOnly: true
{{- end }}
{{- end -}}
