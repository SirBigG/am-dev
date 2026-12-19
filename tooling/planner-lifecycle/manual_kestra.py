"""Install and inspect the two manual flows in the existing local Kestra."""
import argparse
import base64
import json
from pathlib import Path
import urllib.error
import urllib.request

from manual_fixture import SCENE

NAMESPACE = "agromega.core"
MANAGER = "planner-manual-manager"
FIXTURE = "planner-lifecycle-fixture"
PORT = 8194
API = "http://127.0.0.1:8186/api/v1/main/"
# Existing shared-instance administrator source. It is read at runtime only.
INSTANCE_ENV = Path.home() / "Projects/roar/roar-back-end/var/kestra-pilot/.env"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(path, method="GET", body=None, content_type="application/json"):
    password = next(
        line.partition("=")[2] for line in INSTANCE_ENV.read_text().splitlines()
        if line.startswith("PILOT_UI_PASSWORD=")
    )
    auth = base64.b64encode(f"pilot@roar.local:{password}".encode()).decode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(API + path, data=body, method=method, headers={
        "Authorization": f"Basic {auth}", "Content-Type": content_type,
    })
    with opener.open(req, timeout=12) as result:
        response = result.read()
    return json.loads(response) if response else None


def task(task_id):
    return {
        "id": task_id, "type": "io.kestra.plugin.core.http.Request", "method": "POST",
        "uri": f"http://host.docker.internal:{PORT}/{task_id}",
        "contentType": "application/json", "timeout": "PT30S",
        "body": '{{ {"execution": execution.id} | toJson }}',
    }


def definitions():
    return (
        {
            "id": MANAGER, "namespace": NAMESPACE,
            "description": "Manual only. Inspect the real AgroMega Plane Planner queue. Reads only, zero agent calls.",
            "concurrency": {"limit": 1, "behavior": "CANCEL"},
            "tasks": [
                task("inspect_queue"),
                {
                    "id": "queue_summary", "type": "io.kestra.plugin.core.log.Log",
                    "message": "{{ outputs.inspect_queue.body }}",
                },
                {
                    "id": "require_successful_read", "type": "io.kestra.plugin.core.execution.Fail",
                    "condition": "{{ (outputs.inspect_queue.body | jq('.outcome') | first) == 'read error' }}",
                    "errorMessage": "AgroMega Plane read failed. Zero role dispatches.",
                },
            ],
        },
        {
            "id": FIXTURE, "namespace": NAMESPACE,
            "description": "Manual only. SIMULATED lifecycle and candidate. No real work items, tests or models.",
            "concurrency": {"limit": 1, "behavior": "CANCEL"},
            "tasks": [
                *(task(stage) for stage in SCENE),
                {
                    "id": "simulated_summary", "type": "io.kestra.plugin.core.log.Log",
                    "message": "{{ outputs.result.body }}",
                },
            ],
        },
    )


def install():
    for definition in definitions():
        body = json.dumps(definition).encode()
        findings = request("flows/validate", "POST", body, "application/x-yaml")
        if not isinstance(findings, list):
            raise ValueError("Unexpected Kestra validation response")
        for finding in findings:
            if finding.get("invalids") or finding.get("errors") or finding.get("warnings"):
                raise ValueError(f"{definition['id']}: {findings!r}")
            if finding.get("constraints"):
                raise ValueError(f"{definition['id']}: {findings!r}")
        print(definition["id"], "validation", findings, flush=True)
        path = f"flows/{NAMESPACE}/{definition['id']}"
        try:
            current = request(path)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            current = None
        if current is None:
            request("flows", "POST", body, "application/x-yaml")
        elif current.get("description") != definition["description"]:
            raise ValueError("Refusing to overwrite an unrelated flow")
        elif current.get("triggers") or [item["id"] for item in current["tasks"]] != [
            item["id"] for item in definition["tasks"]
        ]:
            raise ValueError("Existing manual flow definition differs")
        readback = request(path)
        if readback.get("triggers") or readback.get("disabled"):
            raise ValueError("Flow is not available for triggerless manual execution")
        print(NAMESPACE, readback["id"], readback["revision"], "manual only", flush=True)


def execute(flow):
    route = f"executions/{NAMESPACE}/{flow}"
    result = request(route, "POST", b"--planner-manual--\r\n",
                     "multipart/form-data; boundary=planner-manual")
    print(flow, result["id"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", MANAGER, FIXTURE))
    args = parser.parse_args()
    try:
        if args.action == "install":
            install()
        else:
            execute(args.action)
    except urllib.error.HTTPError as error:
        # Installation diagnostics only. Never print request headers or secrets.
        raise SystemExit(f"Kestra HTTP {error.code}: {error.read().decode()[:900]}") from None
