"""Render and check deployment contracts without a cluster or credentials."""

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "infrastructure/kubernetes/sensorflow"
MONITOR_CRD_DIGEST = "df0799848d7fcb2beb7c58fbb9443f532a472f55ea12935344c5af8737a3ca75"
INGRESS = "ingress.enabled=true,ingress.host=lab.example.org,ingress.tlsSecret=lab-tls"
FEATURES = (
    INGRESS
    + ",autoMigrate=false,caSecret=lab-ca,monitoring.serviceMonitor=true"
    + ",worker.replicas=3,kafka.batchSize=512"
)


type Manifest = dict[str, Any]


def render(settings: str = "", *, reject: str = "") -> list[Manifest]:
    cmd = ["helm", "template", "lab", str(CHART), "--kube-version", "1.35.0"]
    if settings:
        cmd.extend(["--set", settings])
    response = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if reject:
        assert response.returncode and reject in response.stderr, response.stderr
        return []
    response.check_returncode()
    return [doc for doc in yaml.safe_load_all(response.stdout) if doc]


def check_endpoints(spec: Manifest, documents: list[Manifest]) -> None:
    (endpoint,) = spec["endpoints"]
    assert endpoint["path"] == "/metrics" and endpoint["port"] == "http"
    assert endpoint["authorization"] == {
        "type": "Bearer",
        "credentials": {"name": "sensorflow-metrics", "key": "metrics-token"},
    }
    selector = spec["selector"]
    (condition,) = selector["matchExpressions"]
    assert condition["operator"] == "In"
    selected = set()
    for service in (d for d in documents if d["kind"] == "Service"):
        labels = service["metadata"]["labels"]
        if (
            selector["matchLabels"].items() <= labels.items()
            and labels.get(condition["key"]) in condition["values"]
        ):
            assert endpoint["port"] in {p["name"] for p in service["spec"]["ports"]}
            selected.add(labels["app.kubernetes.io/component"])
    assert selected == {"api", "worker"}


def check_pod(
    component: str, spec: Manifest, features: bool, batch_size: int, auto_migrate: bool
) -> None:
    pod = spec["template"]["spec"]
    selector = spec["selector"]
    assert selector["matchLabels"] == spec["template"]["metadata"]["labels"]
    assert selector["matchLabels"]["app.kubernetes.io/instance"] == "lab"
    assert selector["matchLabels"]["app.kubernetes.io/component"] == component
    (spread,) = pod["topologySpreadConstraints"]
    assert spread == {
        "maxSkew": 1,
        "topologyKey": "kubernetes.io/hostname",
        "whenUnsatisfiable": "ScheduleAnyway",
        "labelSelector": selector,
    }
    assert not pod["automountServiceAccountToken"]
    assert pod["securityContext"]["runAsNonRoot"]
    container = pod["containers"][0]
    security = container["securityContext"]
    assert security["readOnlyRootFilesystem"] and not security["allowPrivilegeEscalation"]
    assert security["capabilities"]["drop"] == ["ALL"]
    assert container["readinessProbe"] and container["livenessProbe"]
    assert container["resources"]["limits"]["memory"]
    if component != "dashboard":
        env = {v["name"]: v for v in container["env"]}
        assert env["SENSORFLOW_AUTO_MIGRATE"]["value"] == str(auto_migrate).lower()
        assert env["SENSORFLOW_SIMULATOR_ENABLED"]["value"] == "false"
        assert env["SENSORFLOW_KAFKA_SECURITY"]["value"] == "SASL_SSL"
        assert env["SENSORFLOW_BATCH_SIZE"]["value"] == str(batch_size)
        assert ("SENSORFLOW_KAFKA_CA" in env) == features
        for key in ("KAFKA_PASSWORD", "REDIS_URL", "DATABASE_URL", "METRICS_TOKEN"):
            ref = env["SENSORFLOW_" + key]["valueFrom"]["secretKeyRef"]
            secret = "sensorflow-runtime" if component == "api" else "sensorflow-worker"
            assert ref["name"] == ("sensorflow-metrics" if key == "METRICS_TOKEN" else secret)


def validate(
    documents: list[Manifest],
    *,
    features: bool,
    workers: int = 2,
    batch_size: int = 128,
    auto_migrate: bool = True,
) -> None:
    kinds = [doc["kind"] for doc in documents]
    assert kinds.count("NetworkPolicy") == 3 and kinds.count("Service") == 4
    assert "Secret" not in kinds and "ClusterRole" not in kinds
    assert ("ServiceMonitor" in kinds) == features and ("Ingress" in kinds) == features
    workloads = {}
    budgets = {}
    for doc in documents:
        kind, spec = doc["kind"], doc.get("spec", {})
        if kind == "Service":
            assert spec["type"] == "ClusterIP"
        elif kind == "Ingress":
            assert spec["tls"] == [{"hosts": ["lab.example.org"], "secretName": "lab-tls"}]
        elif kind == "ServiceMonitor":
            check_endpoints(spec, documents)
        elif kind == "PodDisruptionBudget":
            assert doc["apiVersion"] == "policy/v1" and spec["maxUnavailable"] == 1
            component = doc["metadata"]["labels"]["app.kubernetes.io/component"]
            assert component not in budgets
            budgets[component] = spec["selector"]
        elif kind in {"StatefulSet", "Deployment"}:
            component = doc["metadata"]["labels"]["app.kubernetes.io/component"]
            workloads[component] = spec
            check_pod(component, spec, features, batch_size, auto_migrate)
    assert len(workloads) == 3 and workloads["api"]["volumeClaimTemplates"]
    assert workloads["worker"]["replicas"] == workers
    assert budgets == {
        component: spec["selector"] for component, spec in workloads.items() if spec["replicas"] > 1
    }


def check_service_monitor(path: Path, documents: list[Manifest]) -> None:
    """Check a reviewed upstream CRD without a Kubernetes API or a remote schema resolver."""
    from jsonschema import Draft4Validator

    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != MONITOR_CRD_DIGEST:
        raise SystemExit("Expected the upstream Prometheus Operator v0.96.0 ServiceMonitor CRD.")
    definition = yaml.safe_load(content)
    (resource,) = (d for d in documents if d["kind"] == "ServiceMonitor")
    group, version = resource["apiVersion"].split("/")
    spec = definition["spec"]
    assert spec["names"]["kind"] == resource["kind"] and spec["group"] == group
    (selected,) = (v for v in spec["versions"] if v["name"] == version and v["served"])
    schema = selected["schema"]["openAPIV3Schema"]
    validator = Draft4Validator(schema)
    validator.validate(resource)
    assert not validator.is_valid({**resource, "spec": {"endpoints": "wrong type"}})
    print("ServiceMonitor validated against the v0.96.0 CRD's v1 schema.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true", help="Use the pinned schema tool via uvx")
    parser.add_argument(
        "--service-monitor-crd",
        type=Path,
        help="Validate against a local official v0.96.0 ServiceMonitor CRD with jsonschema",
    )
    args = parser.parse_args()
    subprocess.run(["helm", "lint", "--strict", str(CHART)], check=True)
    base, full = render(), render(FEATURES)
    validate(base, features=False)
    validate(full, features=True, workers=3, batch_size=512, auto_migrate=False)
    validate(
        render("api.replicas=1,worker.replicas=1,dashboard.replicas=1"), features=False, workers=1
    )
    validate(render("worker.replicas=1"), features=False, workers=1)
    validate(render("autoMigrate=false"), features=False, auto_migrate=False)
    render("autoMigrate=invalid", reject="autoMigrate must be a boolean")
    render("worker.replicas=7", reject="partition count")
    render("ingress.enabled=true", reject="TLS secret")
    render("ingress.host=bad/path", reject="DNS name")
    render("kafka.batchSize=0", reject="batchSize")
    render("kafka.batchSize=513", reject="batchSize")
    if args.service_monitor_crd:
        check_service_monitor(args.service_monitor_crd, full)
    if args.schema:
        with tempfile.TemporaryDirectory() as folder:
            # ServiceMonitor is an operator CRD outside the built-in Kubernetes schema set.
            path = Path(folder) / "sensorflow.yaml"
            path.write_text(yaml.safe_dump_all(d for d in full if d["kind"] != "ServiceMonitor"))
            subprocess.run(
                [
                    "uvx",
                    "--from",
                    "kubernetes-validate==1.37.0",
                    "kubernetes-validate",
                    "--strict",
                    "-k",
                    "1.35.0",
                    str(path),
                ],
                check=True,
            )
    print(
        f"Validated {len(base)} default and {len(full)} configured resources plus negative cases."
    )


if __name__ == "__main__":
    main()
