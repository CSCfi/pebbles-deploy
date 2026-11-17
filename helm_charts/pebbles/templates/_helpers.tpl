{{/* Validated bouncerDomains, a map of domain -> {tlsCert, tlsKey}. */}}
{{- define "pebbles.bouncerDomains" -}}
{{- $domains := .Values.bouncerDomains -}}
{{- if not $domains -}}
{{- fail "bouncerEnabled needs bouncerDomains" -}}
{{- end -}}
{{- range $domain, $_ := $domains -}}
{{- if not (regexMatch "^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$" $domain) -}}
{{- fail (printf "bouncer domain %q is not a lowercase host name" $domain) -}}
{{- end -}}
{{- end -}}
{{/* toJson, not toYaml: toYaml drops the final newline of the last PEM value */}}
{{- toJson $domains -}}
{{- end -}}
