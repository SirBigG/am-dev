"""Read-only inventory of the real Planner cohort for the manual Kestra pilot."""
from pathlib import Path

from controller import Ledger, specification
from plane import ACTOR, CARDS, PROJECT, SOURCE, WORKSPACE, Conflict, Plane, active

SUPPLEMENTS = {
    18: ("0be88230-33a1-4fce-b74f-61ce87659e97", "quick-start"),
    19: ("33ddfc56-fb61-465f-b012-b6c2fcc9df97", "template-plans"),
    20: ("ec691ef1-3be9-40bc-a468-b2a4a4f86f2a", "task-recurrence"),
    21: ("0340165b-0a7a-4888-bde7-30660311ca6a", "task-reminders"),
    22: ("e157b74f-53d8-4ef9-907a-b48fd65a4ada", "group-care"),
}
COHORT = {**{n: card[:2] for n, card in CARDS.items()}, **SUPPLEMENTS}
BY_ID = {card[0]: n for n, card in COHORT.items()}
EXCLUDED = {"Backlog", "Done", "Cancelled"}
ADMISSION_PATH = Path(__file__).resolve().parents[2] / "configs/planner-lifecycle/admissions.json"


def classification(plane, row, ledger):
    state = plane.state(row)
    if state in EXCLUDED:
        return "excluded"
    record = ledger["cards"].get(row["id"])
    if not record or record["spec"] != specification(row) or record.get("intent"):
        return "queue-awaiting-admission" if state == "Automation Queue" else "manual-or-unconfirmed"
    event = plane.latest(row)
    if not event or event["id"] != record.get("event") or state != record.get("expected"):
        return "manual-or-unconfirmed"
    if record["source"] == "authorized-planner-v1-batch":
        if ledger.get("batch", {}).get(row["id"]) != record["spec"] or event["actor"] != ACTOR:
            return "manual-or-unconfirmed"
    elif record["source"] == "human-queue-transition":
        if state == "Automation Queue" and (
            event["actor"] == ACTOR or event["actor"] not in ledger.get("human_actors", [])
            or event["epoch"] < ledger.get("activation_epoch", float("inf"))
        ):
            return "queue-awaiting-admission"
    else:
        return "manual-or-unconfirmed"
    return "admitted-blocked" if state == "Blocked" else "admitted-inspection-only"


def inspect(plane_factory=Plane, path=ADMISSION_PATH):
    try:
        plane = plane_factory()
        ledger = Ledger(path).read()
        if ledger["identity"] != [WORKSPACE, PROJECT, CARDS[1][0]]:
            raise Conflict("Unexpected admission ledger identity")
        found = {}
        for row in plane.client.list_all("work-items/"):
            number = BY_ID.get(row["id"])
            if number is None:
                if row.get("parent") == CARDS[1][0]:
                    raise Conflict("Unknown child in registered goal")
                continue
            _, marker = COHORT[number]
            expected = (WORKSPACE, PROJECT, number, CARDS[1][0] if number > 1 else None, SOURCE, marker)
            observed = tuple(row[field] for field in ("workspace", "project", "sequence_id", "parent",
                                                      "external_source", "external_id"))
            if observed != expected or number in found or not active(row):
                raise Conflict("Unexpected Planner work item identity")
            found[number] = row
        if set(found) != set(COHORT):
            raise Conflict("Planner cohort incomplete")
        goal = plane.state(found[1])
        rows = [
            {"issue": f"CORE-{n}", "state": plane.state(row),
             "classification": "goal-closed" if goal in {"Done", "Cancelled"}
             else classification(plane, row, ledger)}
            for n, row in sorted(found.items()) if n > 1
        ]
        admitted = sum(card["classification"] == "admitted-inspection-only" for card in rows)
        return {"mode": "live-read-only", "outcome": "inspection-only" if admitted else "no eligible queue entries",
                "target": "agromega / CORE", "goal": f"CORE-1 {goal}", "children": rows,
                "admitted_inspection_only": admitted, "plane_writes": 0, "model_calls": 0}
    except (ValueError, KeyError, TypeError, OSError):
        # The call site logs only this fixed summary. Plane content and
        # credential-bearing exception objects never reach the bridge client.
        return {"mode": "live-read-only", "outcome": "read error", "plane_writes": 0, "model_calls": 0}
