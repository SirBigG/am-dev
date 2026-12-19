"""Simulated role and tracker adapters for a disposable controller exercise."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from controller import Controller, Ledger, digest, specification
from manual_queue import classification, inspect
from plane import ACTOR, CARDS, STATES

ROLE_MODELS = {
    "manager": ("gpt-6.2-sol", "medium"),
    "architect": ("gpt-6.2-astra", "high"),
    "architecture-reviewer": ("gpt-6.2-astra", "high"),
    "implementer": ("gpt-6.2-sol", "medium"),
    "code-reviewer": ("gpt-6.2-astra", "high"),
    "tester": ("gpt-6.2-sol", "medium"),
}
SCENE = ("eligibility", "planning", "architecture_review", "implementation",
         "code_review", "rework", "local_testing", "result")


def require(ok, message):
    if not ok:
        raise ValueError(f"Fixture check failed: {message}")


class FakePlane:
    label = "simulated-automation-label"
    states = {name: name for name in STATES}

    def __init__(self):
        self.rows = {
            n: {"id": item[0], "state": "Backlog", "name": f"SIMULATED {n}",
                "description_html": "<p>Disposable fixture</p>", "labels": []}
            for n, item in CARDS.items()
        }
        self.events = {}
        self.transitions = []

    def cards(self):
        return deepcopy(self.rows)

    def state(self, row):
        return row["state"]

    def latest(self, row):
        return self.events.get(row["id"])

    def get(self, n):
        return deepcopy(self.rows[n])

    def patch(self, n, observed, **changes):
        row = self.rows[n]
        require(row == observed, "fixture state changed")
        if "state" in changes:
            self.move(n, changes["state"], ACTOR)
        if "labels" in changes:
            row["labels"] = changes["labels"]
        return self.get(n)

    def move(self, n, state, actor):
        row = self.rows[n]
        old = row["state"]
        row["state"] = state
        self.transitions.append(state)
        self.events[row["id"]] = {
            "id": f"simulated-{len(self.transitions)}", "actor": actor,
            "old_identifier": old, "new_identifier": state, "epoch": time.time(),
        }

    def prerequisites(self, n, row, cards):
        return [f"CORE-{p}" for p in CARDS[n][2] if cards[p]["state"] != "Done"]


class FakeRuntime:
    def __init__(self):
        self.calls = []
        self.ready = True
        self.resume = 0
        self.candidate = None

    def health(self):
        return self.ready

    def resume_key(self, number):
        return str(self.resume)

    def run(self, number, role, row, record):
        revision = record["repairs"]
        self.calls.append(role)
        if role == "implementer":
            self.candidate = digest(["simulated candidate", revision])
        verdict = "pass"
        if role == "code-reviewer" and revision == 0:
            verdict = "findings"
        elif role == "tester" and revision == 1:
            verdict = "findings"
        elif role == "tester" and revision == 2 and not self.resume:
            verdict = "blocked"
        model, effort = ROLE_MODELS[role]
        return {"verdict": verdict, "evidence": f"SIMULATED {role} {verdict}",
                "candidate": self.candidate, "configured_model": model, "effort": effort}

    def accepted(self, number, record):
        review = next(r for r in reversed(record["receipts"]) if r["role"] == "code-reviewer")
        test = record["receipts"][-1]
        return (review["role"], test["role"], review["verdict"], test["verdict"],
                review["candidate"], test["candidate"]) == (
            "code-reviewer", "tester", "pass", "pass", self.candidate, self.candidate
        )


class Pilot:
    def __init__(self, execution):
        self.execution = execution
        self.directory = TemporaryDirectory(prefix="agromega-kestra-fixture-")
        self.ledger = Ledger(Path(self.directory.name) / "ledger.json")
        self.plane = FakePlane()
        self.runtime = FakeRuntime()
        self.controller = Controller(self.plane, self.ledger, self.runtime)
        self.results = {}

    def close(self):
        self.directory.cleanup()

    def tick(self, expected):
        result = self.controller.tick(self.execution)
        require(result["outcome"] == expected, f"expected {expected}, observed {result['outcome']}")

    def eligibility(self):
        self.tick("no actionable work")
        for state in ("Backlog", "Done", "Cancelled"):
            self.plane.move(3, state, "fixture-human")
            require(classification(self.plane, self.plane.get(3), self.ledger.read()) == "excluded",
                    f"{state} excluded")
        for state in ("Planning", "Ready", "In Progress", "In Review", "Testing"):
            self.plane.move(3, state, "fixture-human")
            self.plane.rows[3]["labels"] = [self.plane.label]
            self.tick("no actionable work")
            require(classification(self.plane, self.plane.get(3), self.ledger.read()) == "manual-or-unconfirmed",
                    "label or shared state is insufficient")
        self.plane.move(2, "Automation Queue", "fixture-human")
        self.tick("no actionable work")
        require(classification(self.plane, self.plane.get(2), self.ledger.read()) == "queue-awaiting-admission",
                "queue without durable admission")
        with self.ledger.lock() as held:
            require(held, "fixture ownership")
            self.tick("active owner")
        self.runtime.ready = False
        self.tick("runtime unavailable")
        self.runtime.ready = True

        def unavailable():
            raise OSError("fixture: Plane unavailable")

        result = inspect(plane_factory=unavailable, path=self.ledger.path)
        require(result["outcome"] == "read error" and result["model_calls"] == 0, "API error fail closed")
        require(not self.runtime.calls, "all no-action cases zero simulated roles")
        data = self.ledger.read()
        data["activation_epoch"] = time.time() - 10
        data["human_actors"] = ["fixture-human"]
        self.ledger.save(data)
        self.tick("Planning")
        item = self.plane.get(2)
        require(classification(self.plane, item, self.ledger.read()) == "admitted-inspection-only",
                "trusted transition yielded durable admission")
        return {"checks": ["empty queue", "excluded terminal states", "unadmitted manual work",
                           "label alone", "unadmitted queue", "active owner", "runtime unavailable",
                           "Plane read error", "trusted durable admission"]}

    def planning(self):
        self.tick("Planning")
        return {"last_role": self.runtime.calls[-1]}

    def architecture_review(self):
        self.tick("Ready")
        require(self.runtime.calls[-2:] == ["architect", "architecture-reviewer"], "separate architecture gate")
        return {"last_role": self.runtime.calls[-1], "state": "Ready"}

    def implementation(self):
        self.tick("In Progress")
        self.tick("In Review")
        return {"last_role": self.runtime.calls[-1], "candidate": self.runtime.candidate}

    def code_review(self):
        self.tick("Rework")
        require(self.runtime.calls[-1] == "code-reviewer", "independent review findings")
        return {"last_role": self.runtime.calls[-1], "state": "Rework"}

    def rework(self):
        self.implementation()
        self.tick("Testing")
        self.tick("Rework")
        require(self.runtime.calls[-1] == "tester", "test findings require rework")
        return {"state": "Rework", "failed_gates": ["code-reviewer", "tester"]}

    def local_testing(self):
        self.implementation()
        self.tick("Testing")
        self.tick("Blocked")
        before = len(self.runtime.calls)
        self.tick("no actionable work")
        require(len(self.runtime.calls) == before, "unchanged blocker calls no role")
        self.runtime.resume += 1
        self.tick("Testing")
        self.tick("Done")
        return {"state": "Done", "blocked_then_resumed": True, "candidate": self.runtime.candidate}

    def result(self):
        record = self.ledger.read()["cards"][CARDS[2][0]]
        last = record["receipts"][-1]
        require(record["expected"] == "Done" and record["repairs"] == 2
                and self.runtime.accepted(2, record), "exact-candidate fixture acceptance")
        require(record["spec"] == specification(self.plane.get(2)), "scope stayed pinned")
        return {"state": "Done", "repairs": 2, "transitions": self.plane.transitions,
                "roles": self.runtime.calls, "candidate": last["candidate"],
                "configured_roles": ROLE_MODELS}

    def advance(self, stage):
        if stage in self.results:
            return self.results[stage]
        require(stage == SCENE[len(self.results)], "stage order")
        result = getattr(self, stage)()
        result.update(mode="simulated-fixture", stage=stage, model_calls=0, real_plane_writes=0)
        self.results[stage] = result
        return result


if __name__ == "__main__":
    pilot = Pilot("local-fixture")
    try:
        for stage in SCENE:
            print(pilot.advance(stage))
    finally:
        pilot.close()
