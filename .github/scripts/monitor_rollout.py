"""Monitor an Argo Rollout and Prometheus analysis/alerts until completion."""

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.request


def run_kubectl(args: list[str], check: bool = True) -> str:
    """Execute kubectl and return stdout."""
    result = subprocess.run(
        ["kubectl", *args],
        check=check,
        text=True,
        capture_output=True,
    )
    return result.stdout


def get_json(args: list[str]) -> dict:
    """Run kubectl get -o json and parse the response."""
    return json.loads(run_kubectl([*args, "-o", "json"]))


def get_rs_image(namespace: str, pod_hash: str) -> str:
    """Return the container image for the ReplicaSet matching pod_hash."""
    if not pod_hash:
        return ""
    rs_list = get_json(["get", "replicasets", "-n", namespace]).get("items", [])
    for rs in rs_list:
        labels = rs.get("metadata", {}).get("labels", {})
        if labels.get("rollouts-pod-template-hash") == pod_hash:
            containers = rs["spec"]["template"]["spec"]["containers"]
            return containers[0].get("image", "")
    return ""


def get_latest_analysis_run(
    namespace: str,
    rollout_name: str,
    revision: str,
) -> dict | None:
    """Return the most recent AnalysisRun for the rollout and revision."""
    runs = get_json(["get", "analysisruns", "-n", namespace]).get("items", [])
    matching = []
    for run in runs:
        meta = run.get("metadata", {})
        annotations = meta.get("annotations", {})
        owners = meta.get("ownerReferences", [])
        owned = any(owner.get("name") == rollout_name for owner in owners)
        same_rev = annotations.get("rollout.argoproj.io/revision") == revision
        if owned and (not revision or same_rev):
            matching.append(run)
    if not matching:
        return None
    matching.sort(key=lambda item: item["metadata"].get("creationTimestamp", ""))
    return matching[-1]


def query_firing_alerts(
    prom_namespace: str,
    prom_service: str,
    target_namespace: str,
) -> list[dict]:
    """Query Prometheus /api/v1/alerts via port-forward for firing criticals."""
    local_port = 19099
    proc = subprocess.Popen(
        [
            "kubectl",
            "port-forward",
            "-n",
            prom_namespace,
            f"service/{prom_service}",
            f"{local_port}:80",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(10):
            try:
                url = f"http://127.0.0.1:{local_port}/api/v1/alerts"
                with urllib.request.urlopen(url, timeout=3) as resp:
                    payload = json.load(resp)
                alerts = payload.get("data", {}).get("alerts", [])
                return [
                    alert
                    for alert in alerts
                    if alert.get("state") == "firing"
                    and alert.get("labels", {}).get("severity") == "critical"
                    and (
                        alert.get("labels", {}).get("namespace") == target_namespace
                        or alert.get("labels", {}).get("alertname")
                        == "ArgoRolloutAbortedOrError"
                    )
                ]
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(1)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return []


def print_diagnostics(namespace: str, rollout_name: str) -> None:
    """Print Rollout, AnalysisRun, and recent events for debugging."""
    for cmd in (
        ["describe", "rollout", rollout_name, "-n", namespace],
        ["get", "analysisruns", "-n", namespace, "-o", "wide"],
        ["get", "pods", "-n", namespace, "-o", "wide"],
        ["get", "events", "-n", namespace, "--sort-by=.lastTimestamp"],
    ):
        print(f"=== kubectl {' '.join(cmd)} ===")
        print(run_kubectl(cmd, check=False))


def format_analysis_summary(analysis_run: dict | None) -> tuple[str, str]:
    """Return (phase, concise metric summary) for an AnalysisRun."""
    if not analysis_run:
        return ("None", "no AnalysisRun yet")
    name = analysis_run["metadata"]["name"]
    status = analysis_run.get("status", {})
    phase = status.get("phase", "Unknown")
    metrics = []
    for metric in status.get("metricResults", []):
        measurements = metric.get("measurements", [])
        latest_val = measurements[-1].get("value", "") if measurements else ""
        metrics.append(f"{metric['name']}={metric.get('phase')}{latest_val}")
    summary = f"{name}({phase}): " + (", ".join(metrics) if metrics else "pending")
    return (phase, summary)


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default="sample-app-production")
    parser.add_argument("--rollout", default="sample-app-production-sample-app")
    parser.add_argument("--expected-tag", required=True)
    parser.add_argument("--prometheus-namespace", default="monitoring")
    parser.add_argument("--prometheus-service", default="prometheus-server")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--poll-interval", type=int, default=15)
    return parser.parse_args()


def main() -> None:
    """Poll Rollout, AnalysisRun, and Prometheus alerts until healthy or failed."""
    args = parse_args()
    deadline = time.monotonic() + args.timeout_seconds

    while time.monotonic() < deadline:
        rollout = get_json(["get", "rollout", args.rollout, "-n", args.namespace])
        spec_image = rollout["spec"]["template"]["spec"]["containers"][0]["image"]
        if not spec_image.endswith(f":{args.expected_tag}"):
            print(f"Waiting for Rollout spec image :{args.expected_tag} (got {spec_image})")
            time.sleep(args.poll_interval)
            continue

        meta = rollout.get("metadata", {})
        revision = meta.get("annotations", {}).get("rollout.argoproj.io/revision", "")
        status = rollout.get("status", {})
        phase = status.get("phase", "Unknown")
        abort = status.get("abort", False)
        step_index = status.get("currentStepIndex")
        stable_rs = status.get("stableRS", "")
        current_hash = status.get("currentPodHash", "")
        replicas = status.get("replicas", 0)
        updated = status.get("updatedReplicas", 0)
        available = status.get("availableReplicas", 0)
        stable_image = get_rs_image(args.namespace, stable_rs)

        analysis_run = get_latest_analysis_run(args.namespace, args.rollout, revision)
        analysis_phase, analysis_summary = format_analysis_summary(analysis_run)
        alerts = query_firing_alerts(
            args.prometheus_namespace,
            args.prometheus_service,
            args.namespace,
        )

        print(
            f"Rollout rev={revision} phase={phase} abort={abort} step={step_index} "
            f"replicas={available}/{updated}/{replicas} stable_image={stable_image} "
            f"| {analysis_summary} | firing_critical_alerts={len(alerts)}"
        )

        if abort or phase == "Degraded" or analysis_phase in ("Failed", "Error"):
            print("Rollout failed or aborted by automated analysis.", flush=True)
            print_diagnostics(args.namespace, args.rollout)
            raise SystemExit(1)

        if alerts:
            print(f"Critical Prometheus alerts firing: {json.dumps(alerts)}")
            print_diagnostics(args.namespace, args.rollout)
            raise SystemExit(1)

        if (
            phase == "Healthy"
            and replicas > 0
            and updated == replicas
            and available == replicas
            and stable_rs == current_hash
            and stable_image.endswith(f":{args.expected_tag}")
            and analysis_phase in ("None", "Successful")
        ):
            print(f"Rollout succeeded and verified for :{args.expected_tag}")
            return

        time.sleep(args.poll_interval)

    print(f"Timed out monitoring rollout :{args.expected_tag}", flush=True)
    print_diagnostics(args.namespace, args.rollout)
    raise SystemExit(1)


if __name__ == "__main__":
    main()
