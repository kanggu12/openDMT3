{{/*
The values this chart has and an earlier release's had not, with their defaults. `helm upgrade --reuse-values` renders
a chart with the values the release was installed with, the old chart's defaults among them: one added since is not
there, and its template would fail on it. Every template that reads the values includes "opendmt3.added" first, so
each group and each value missing gets its default here; one the owner gave stays. The same as in values.yaml
(tests/server/test_helm.py renders this chart with the values of the releases before it).
*/}}
{{- define "opendmt3.addedValues" -}}
# Since 0.5.0.
trust: {existingSecret: "", ca: ""}
database: {url: "", existingSecret: "", clientSecret: ""}
signIn: {providers: [], existingSecret: "", secrets: {}}
ops: {service: {port: 4729}}
metrics:
  enabled: false
  existingSecret: ""
  token: ""
  serviceMonitor: {enabled: false, interval: 30s, scrapeTimeout: 10s, labels: {}}
# Since 0.6.0.
layout: all
cache:
  url: ""
  existingSecret: ""
  valkey:
    enabled: false
    image: {repository: valkey/valkey, tag: "8.1.12", pullPolicy: IfNotPresent}
    maxmemory: 64mb
    resources:
      requests: {cpu: 50m, memory: 32Mi}
      limits: {memory: 128Mi}
{{- end -}}

{{/* Put each value of the second map the first one lacks into it, the maps in both level by level. */}}
{{- define "opendmt3.fill" -}}
{{- $into := index . 0 -}}
{{- range $key, $value := index . 1 -}}
{{- if not (hasKey $into $key) -}}
{{- $_ := set $into $key $value -}}
{{- else if and (kindIs "map" $value) (kindIs "map" (index $into $key)) -}}
{{- include "opendmt3.fill" (list (index $into $key) $value) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* .Values with what was added since (nothing to do once it is there). */}}
{{- define "opendmt3.added" -}}
{{- include "opendmt3.fill" (list .Values (include "opendmt3.addedValues" . | fromYaml)) -}}
{{- end -}}
