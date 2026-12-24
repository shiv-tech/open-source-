"""Render and check deployment contracts without a cluster or credentials."""

import argparse
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "infrastructure/kubernetes/sensorflow"
INGRESS = "ingress.enabled=true,ingress.host=lab.example.org,ingress.tlsSecret=lab-tls"
FEATURES = INGRESS + ",caSecret=lab-ca,monitoring.serviceMonitor=true,worker.replicas=3"


def render(settings: str = "", *, reject: str = "") -> list[dict]:
    cmd = ["helm", "template", "lab", str(CHART), "--kube-version", "1.35.0"]
    if settings:
        cmd.extend(["--set", settings])
    response = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if reject:
        assert response.returncode and reject in response.stderr, response.stderr
        return []
    response.check_returncode()
    return [doc for doc in yaml.safe_load_all(response.stdout) if doc]


def validate(documents: list[dict], *, features: bool) -> None:
    kinds = [doc["kind"] for doc in documents]
    assert kinds.count("NetworkPolicy") == 3 and kinds.count("Service") == 4
    assert "Secret" not in kinds and "ClusterRole" not in kinds
    assert ("ServiceMonitor" in kinds) == features and ("Ingress" in kinds) == features
    workloads = {}
    for doc in documents:
        kind, spec = doc["kind"], doc.get("spec", {})
        if kind == "Service":
            assert spec["type"] == "ClusterIP"
        elif kind == "Ingress":
            assert spec["tls"] == [{"hosts": ["lab.example.org"], "secretName": "lab-tls"}]
        elif kind == "ServiceMonitor":
            assert spec["endpoints"][0]["authorization"]["credentials"]["key"] == "metrics-token"
        elif kind in {"StatefulSet", "Deployment"}:
            component = doc["metadata"]["labels"]["app.kubernetes.io/component"]
            workloads[component] = spec
            pod = spec["template"]["spec"]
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
                assert env["SENSORFLOW_SIMULATOR_ENABLED"]["value"] == "false"
                assert env["SENSORFLOW_KAFKA_SECURITY"]["value"] == "SASL_SSL"
                assert ("SENSORFLOW_KAFKA_CA" in env) == features
                for key in ("KAFKA_PASSWORD", "REDIS_URL", "DATABASE_URL", "METRICS_TOKEN"):
                    ref = env["SENSORFLOW_" + key]["valueFrom"]["secretKeyRef"]
                    secret = "sensorflow-runtime" if component == "api" else "sensorflow-worker"
                    assert ref["name"] == (
                        "sensorflow-metrics" if key == "METRICS_TOKEN" else secret
                    )
    assert len(workloads) == 3 and workloads["api"]["volumeClaimTemplates"]
    assert workloads["worker"]["replicas"] == (3 if features else 2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", action="store_true", help="Use the pinned schema tool via uvx")
    args = parser.parse_args()
    subprocess.run(["helm", "lint", "--strict", str(CHART)], check=True)
    base, full = render(), render(FEATURES)
    validate(base, features=False)
    validate(full, features=True)
    render("worker.replicas=7", reject="partition count")
    render("ingress.enabled=true", reject="TLS secret")
    render("ingress.host=bad/path", reject="DNS name")
    render("kafka.batchSize=513", reject="batchSize")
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
