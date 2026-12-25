{{- define "sf.name" -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 44 | trimSuffix "-" -}}
{{- end -}}

{{- define "sf.labels" -}}
app.kubernetes.io/name: sensorflow
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}

{{- define "sf.pod" -}}
automountServiceAccountToken: false
enableServiceLinks: false
terminationGracePeriodSeconds: 60
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  fsGroupChangePolicy: OnRootMismatch
  seccompProfile: {type: RuntimeDefault}
{{- with .Values.imagePullSecrets }}
imagePullSecrets: {{ . | toJson }}
{{- end }}
{{- end -}}

{{- define "sf.secure" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: ["ALL"]}
{{- end -}}

{{- define "sf.env" -}}
{{- $secret := ternary .Values.runtimeSecret .Values.workerSecret (eq .component "api") -}}
- name: SENSORFLOW_AUTO_MIGRATE
  value: {{ .Values.autoMigrate | quote }}
- name: SENSORFLOW_SIMULATOR_ENABLED
  value: "false"
- name: SENSORFLOW_EXTERNAL_NOTIFICATIONS
  value: "false"
- name: SENSORFLOW_KAFKA_SECURITY
  value: SASL_SSL
- name: SENSORFLOW_KAFKA_TOPIC
  value: {{ .Values.kafka.topic | quote }}
- name: SENSORFLOW_KAFKA_GROUP
  value: {{ .Values.kafka.group | quote }}
- name: SENSORFLOW_KAFKA_ORG
  value: {{ .Values.kafka.organization | quote }}
- name: SENSORFLOW_BATCH_SIZE
  value: {{ .Values.kafka.batchSize | quote }}
- name: SENSORFLOW_REDIS_NAMESPACE
  value: {{ include "sf.name" . | quote }}
{{- if .Values.caSecret }}
- name: SENSORFLOW_KAFKA_CA
  value: /etc/sensorflow/trust/ca.crt
- name: SSL_CERT_FILE
  value: /etc/sensorflow/trust/ca.crt
{{- end }}
{{- range $name := list "database-url" "redis-url" "kafka-servers" "kafka-username" "kafka-password" "metrics-token" }}
- name: SENSORFLOW_{{ $name | upper | replace "-" "_" }}
  valueFrom:
    secretKeyRef:
      name: {{ required "supply application and monitoring secret names" (ternary $.Values.metricsSecret $secret (eq $name "metrics-token")) | quote }}
      key: {{ $name }}
{{- end }}
{{- end -}}

{{- define "sf.spread" -}}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: ScheduleAnyway
    labelSelector:
      matchLabels:
        {{- include "sf.labels" .root | nindent 8 }}
        app.kubernetes.io/component: {{ .component }}
{{- end -}}
