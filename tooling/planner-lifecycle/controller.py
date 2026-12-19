"""Serialized Planner admission and stage progression, with durable receipts."""
import fcntl
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from plane import ACTIVE, ACTOR, CARDS, PROJECT, WORKSPACE, Conflict

REPAIR_LIMIT = 3
STAGES = {
    "Planning": ("architect", "architecture-reviewer"),
    "In Progress": ("implementer",),
    "In Review": ("code-reviewer",),
    "Testing": ("tester",),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def specification(row):
    return digest([row["name"], row["description_html"]])


class Ledger:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {"identity": [WORKSPACE, PROJECT, CARDS[1][0]], "cards": {}}

    @contextmanager
    def lock(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True

    def save(self, data):
        fd, pending = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(pending, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(pending).unlink(missing_ok=True)


class Controller:
    def __init__(self, plane, ledger, runtime):
        self.plane = plane
        self.ledger = ledger
        self.runtime = runtime

    def _load(self):
        data = self.ledger.read()
        if data["identity"] != [WORKSPACE, PROJECT, CARDS[1][0]]:
            raise Conflict("Ledger belongs to another goal")
        return data

    def _save(self, data):
        self.ledger.save(data)

    def _record(self, data, number):
        return data["cards"].get(CARDS[number][0])

    def _transition(self, data, record, number, row, target):
        previous = self.plane.latest(row)
        record["intent"] = {
            "before": self.plane.state(row),
            "after": target,
            "previous": previous["id"] if previous else None,
            "since": time.time(),
        }
        self._save(data)
        after = self.plane.patch(number, row, state=self.plane.states[target])
        self._settle(data, record, after)
        return after

    def _settle(self, data, record, row):
        intent = record["intent"]
        event = self.plane.latest(row)
        if self.plane.state(row) != intent["after"] or event is None:
            raise Conflict("Plane state write requires reconciliation")
        if (
            event["id"] == intent["previous"]
            or event["actor"] != ACTOR
            or event["old_identifier"] != self.plane.states[intent["before"]]
            or event["epoch"] < intent["since"] - 2
        ):
            raise Conflict("Plane transition does not corroborate the durable intent")
        record["expected"] = intent["after"]
        record["event"] = event["id"]
        del record["intent"]
        self._save(data)

    def inspect(self):
        """Read-only check. Only metadata and prerequisite IDs leave the host."""
        cards = self.plane.cards()
        self._load()
        return {
            "goal": self.plane.state(cards[1]),
            "queue": [
                {"issue": f"CORE-{number}", "state": self.plane.state(row),
                 "waiting_on": self.plane.prerequisites(number, row, cards)}
                for number, row in sorted(cards.items()) if number > 1
            ],
        }

    def enroll(self):
        """The explicit CORE-2..12 batch authorization, recoverable per card."""
        with self.ledger.lock() as owned:
            if not owned:
                raise Conflict("Planner lifecycle already has an owner")
            data = self._load()
            cards = self.plane.cards()
            if "batch" not in data:
                if any(self.plane.state(cards[n]) != "Backlog" for n in CARDS if n > 1):
                    raise Conflict("Batch requires the verified eleven-card Backlog baseline")
                data["batch"] = {CARDS[n][0]: specification(cards[n]) for n in CARDS if n > 1}
                self._save(data)
            for number in sorted(CARDS.keys() - {1}):
                row = self.plane.get(number)
                uuid = CARDS[number][0]
                if data["batch"][uuid] != specification(row):
                    raise Conflict(f"CORE-{number} changed since batch authorization")
                record = self._record(data, number)
                if record and record.get("intent"):
                    if self.plane.state(row) == "Backlog":
                        self._retry_batch_intent(data, record, number, row)
                    else:
                        self._settle(data, record, row)
                elif record is None:
                    if self.plane.state(row) != "Backlog":
                        raise Conflict(f"CORE-{number} left Backlog before its batch write")
                    record = {"source": "authorized-planner-v1-batch", "spec": specification(row),
                              "receipts": [], "repairs": 0}
                    data["cards"][uuid] = record
                    self._transition(data, record, number, row, "Automation Queue")
                if record["expected"] != "Automation Queue":
                    raise Conflict("Batch is already in progress")
                self._mark(number, self.plane.get(number))
            return self.inspect()

    def _retry_batch_intent(self, data, record, number, row):
        event = self.plane.latest(row)
        if (event["id"] if event else None) != record["intent"]["previous"]:
            raise Conflict("A human intervened after the batch enrollment attempt")
        self._transition(data, record, number, row, "Automation Queue")

    def _mark(self, number, row):
        if self.plane.label not in row["labels"]:
            return self.plane.patch(number, row, labels=[*row["labels"], self.plane.label])
        return row

    def _eligible(self, data, number, row):
        state = self.plane.state(row)
        record = self._record(data, number)
        if state not in ACTIVE:
            return False
        if record:
            if record["spec"] != specification(row):
                return False
            if record.get("intent"):
                self._settle(data, record, row)
            if state != record["expected"]:
                return False
            event = self.plane.latest(row)
            return event is not None and event["id"] == record["event"]
        if state != "Automation Queue":
            return False
        event = self.plane.latest(row)
        return bool(
            event and event["actor"] != ACTOR
            and event["epoch"] >= data.get("activation_epoch", float("inf"))
            and event["actor"] in data.get("human_actors", [])
        )

    def tick(self, execution):
        with self.ledger.lock() as owned:
            if not owned:
                return {"outcome": "active owner"}
            data = self._load()
            cards = self.plane.cards()
            if self.plane.state(cards[1]) in {"Done", "Cancelled"}:
                return {"outcome": "goal closed"}
            if not self.runtime.health():
                return {"outcome": "runtime unavailable"}
            candidates = [
                n for n in sorted(CARDS.keys() - {1})
                if self._eligible(data, n, cards[n])
            ]
            # An admitted in-flight task owns the serial feature checkout even
            # while blocked. Queue entries cannot overtake it.
            current = [n for n in candidates if self.plane.state(cards[n]) != "Automation Queue"]
            if len(current) > 1:
                raise Conflict("Multiple Planner cards claim the serial checkout")
            selected = current or candidates
            for number in selected:
                row = cards[number]
                blockers = self.plane.prerequisites(number, row, cards)
                if blockers:
                    continue
                record = self._record(data, number)
                block = record.get("block") if record else None
                if block and block["resume"] == self.runtime.resume_key(number):
                    continue
                return self._step(data, number, row, execution)
            return {"outcome": "no actionable work"}

    def _step(self, data, number, row, execution):
        uuid = row["id"]
        state = self.plane.state(row)
        record = self._record(data, number)
        if record is None:
            event = self.plane.latest(row)
            record = {"source": "human-queue-transition", "spec": specification(row),
                      "event": event["id"], "expected": state, "receipts": [], "repairs": 0}
            data["cards"][uuid] = record
            self._save(data)
        if state == "Blocked":
            prior = record["block"]["prior"]
            self._transition(data, record, number, row, prior)
            del record["block"]
            self._save(data)
        elif state in {"Automation Queue", "Todo", "Ready", "Rework"}:
            targets = {"Automation Queue": "Planning", "Todo": "Planning",
                       "Ready": "In Progress", "Rework": "In Progress"}
            self._transition(data, record, number, self._mark(number, row), targets[state])
        else:
            self._run_stage(data, record, number, row, execution)
        return {"outcome": record["expected"], "issue": f"CORE-{number}"}

    def _run_stage(self, data, record, number, row, execution):
        state = self.plane.state(row)
        roles = STAGES[state]
        key = digest([record["spec"], state, record["repairs"],
                      self.runtime.resume_key(number)])
        receipts = [r for r in record["receipts"] if r["key"] == key]
        if len(receipts) < len(roles) and (not receipts or receipts[-1]["verdict"] == "pass"):
            role = roles[len(receipts)]
            # Persist stage ownership before provider dispatch. A process loss
            # may leave a provider turn uncertain. Recovery must reconcile it.
            claim = record.get("claim")
            if claim and not self.runtime.reconciled(claim):
                raise Conflict("Previous role execution still requires reconciliation")
            record["claim"] = {"execution": execution, "role": role, "key": key}
            self._save(data)
            result = self.runtime.run(number, role, row, record)
            if result["verdict"] not in {"pass", "findings", "blocked"} or not result["evidence"]:
                raise Conflict("Role did not produce admissible evidence")
            receipt = {**result, "key": key, "role": role, "execution": execution}
            receipts.append(receipt)
            record["receipts"].append(receipt)
            del record["claim"]
            self._save(data)
        result = receipts[-1]
        if result["verdict"] != "pass":
            if result["verdict"] == "findings" and state in {"In Review", "Testing"}:
                if record["repairs"] < REPAIR_LIMIT:
                    record["repairs"] += 1
                    self._transition(data, record, number, row, "Rework")
                    return
            record["block"] = {"prior": state, "resume": self.runtime.resume_key(number),
                               "reason": result["evidence"]}
            self._transition(data, record, number, row, "Blocked")
        elif len(receipts) == len(roles):
            target = {"Planning": "Ready", "In Progress": "In Review", "In Review": "Testing",
                      "Testing": "Done"}[state]
            if state == "Testing" and not self.runtime.accepted(number, record):
                raise Conflict("Exact-candidate acceptance evidence is missing")
            self._transition(data, record, number, row, target)
