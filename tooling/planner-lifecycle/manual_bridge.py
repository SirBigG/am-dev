"""Loopback bridge for authenticated, triggerless AgroMega pilot executions."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Lock

from manual_fixture import Pilot, SCENE
from manual_kestra import FIXTURE, MANAGER, NAMESPACE, PORT, request
from manual_queue import inspect

ALLOWED = {"/inspect_queue": MANAGER, **{f"/{stage}": FIXTURE for stage in SCENE}}
EXECUTION_ID = re.compile(r"[a-zA-Z0-9_-]{16,50}")


def authenticated(execution, action):
    state = request(f"executions/{execution}")
    return (
        state["id"] == execution and state["namespace"] == NAMESPACE
        and state["flowId"] == ALLOWED[action]
        and state["state"]["current"] == "RUNNING"
        and not state.get("trigger") and not state.get("parentId")
        and any(task["taskId"] == action[1:] and task["state"]["current"] == "RUNNING"
                for task in state.get("taskRunList", []))
    )


class Bridge(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", PORT), Handler)
        self.guard = Lock()
        self.pilot = None

    def advance(self, execution, stage):
        with self.guard:
            if self.pilot is None or self.pilot.execution != execution:
                if stage != SCENE[0]:
                    raise ValueError("Fixture must start at eligibility")
                if self.pilot is not None:
                    self.pilot.close()
                self.pilot = Pilot(execution)
            return self.pilot.advance(stage)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ALLOWED:
            self.send_json(404, {"outcome": "unknown operation"})
            return
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdecimal() or not 1 <= int(length) <= 256:
            self.send_json(400, {"outcome": "invalid request"})
            return
        try:
            data = json.loads(self.rfile.read(int(length)))
            execution = data["execution"]
            if not isinstance(execution, str) or not EXECUTION_ID.fullmatch(execution):
                raise ValueError("Invalid execution ID")
            if not authenticated(execution, self.path):
                raise ValueError("Wrong execution identity or state")
        except (ValueError, KeyError, TypeError, OSError):
            self.send_json(403, {"outcome": "execution authorization failed", "model_calls": 0})
            return
        if self.path == "/inspect_queue":
            self.send_json(200, inspect())
            return
        try:
            value = self.server.advance(execution, self.path[1:])
        except (ValueError, KeyError, OSError):
            self.send_json(409, {"outcome": "simulated fixture failed", "model_calls": 0})
            return
        self.send_json(200, value)


if __name__ == "__main__":
    with Bridge() as bridge:
        bridge.serve_forever()
