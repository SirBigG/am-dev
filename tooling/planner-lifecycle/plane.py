"""Authenticated, exact-target Plane operations for AgroMega Planner V1."""
import importlib.util
import re
from pathlib import Path
from urllib.parse import urlencode

WORKSPACE = "42d26ef6-eab1-44a4-af8e-c4c4797641c5"
PROJECT = "ea4a19db-a0e5-433f-91b2-1f6a33d0da56"
ACTOR = "770f6bfb-c146-416f-b859-a77ff2683d4b"
SOURCE = "agromega-planner-v1"
HELPER = Path.home() / "infra/plane-selfhost/workflow/scripts/plane_api.py"
ROOT = f"/api/v1/workspaces/agromega/projects/{PROJECT}/"
CARDS = {
    1: ("c01abae8-671e-4cf6-9490-9aa1c079d87c", "v1", ()),
    2: ("64f7d53f-e217-4dd7-a838-2d0a109c9d80", "design", ()),
    3: ("40cf55d2-1e46-48b6-b2f9-256ef6c5ee4a", "audit", ()),
    4: ("3ca9cc6a-ce00-4b4b-814c-643ab5a1d933", "access", (2, 3)),
    5: ("8965f286-a178-477b-a5b1-66361304d93c", "zones", (2, 4)),
    6: ("dbeb069a-5226-475f-a088-18b9d77abf4d", "placement", (5,)),
    7: ("4732c2f0-27dc-4779-9202-b6bd8882db45", "stock", (2, 3, 4)),
    8: ("29a09beb-3213-4e07-af13-432bfb778b8c", "growing", (2, 6, 7)),
    9: ("0c029884-fd42-422b-bc42-0f69a4acdf3b", "tasks", (2, 8)),
    10: ("1a34de02-3f73-401b-85a6-11015cf1873b", "history", (2, 8, 9)),
    11: ("a212ef2a-ad32-4e5a-b9dd-29ead235c732", "migration", (3, 8, 10)),
    12: ("8a68d5bf-e90a-4b09-ac33-09501fc8af0d", "release", (4, 6, 7, 8, 9, 10, 11)),
}
REVERSE = {row[0]: number for number, row in CARDS.items()}
STATES = {
    "Backlog", "Automation Queue", "Planning", "Todo", "Ready", "In Progress",
    "In Review", "Testing", "Rework", "Blocked", "Done", "Cancelled",
}
ACTIVE = STATES - {"Backlog", "Done", "Cancelled"}


class Conflict(ValueError):
    """The live tracker differs from the controller's authorized snapshot."""


def active(row):
    return not any(row.get(key) for key in ("is_draft", "archived_at", "deleted_at"))


def client_for_core():
    spec = importlib.util.spec_from_file_location("registered_plane_api", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target = module.target("agromega-core")
    if target["keychain_service"] != "plane-local-agromega-codex":
        raise Conflict("Unexpected credential registration")
    if (target["workspace_id"], target["project_id"], target["api_user_id"]) != (
        WORKSPACE, PROJECT, ACTOR
    ):
        raise Conflict("Unexpected target registration")
    return module.Client(target)


class Plane:
    def __init__(self, client=None):
        self.client = client if client is not None else client_for_core()
        if self.client.verify() != {
            "workspace": "agromega", "project": "core", "project_id": PROJECT,
            "api_user_id": ACTOR,
        }:
            raise Conflict("Unexpected Plane identity")
        states = self.client.list_all("states/")
        self.states = {row["name"]: row["id"] for row in states}
        if len(states) != len(STATES) or set(self.states) != STATES:
            raise Conflict("AgroMega Core state configuration changed")
        self.state_names = {value: key for key, value in self.states.items()}
        labels = [r["id"] for r in self.client.list_all("labels/") if r["name"] == "automation:kestra"]
        if len(labels) != 1:
            raise Conflict("Expected exactly one automation label")
        self.label = labels[0]

    def _checked(self, row, number):
        uuid, marker, _ = CARDS[number]
        expected = (uuid, PROJECT, WORKSPACE, number, CARDS[1][0] if number > 1 else None,
                    SOURCE, marker)
        actual = tuple(row[k] for k in ("id", "project", "workspace", "sequence_id", "parent",
                                        "external_source", "external_id"))
        if actual != expected or not active(row):
            raise Conflict(f"CORE-{number} identity or availability changed")
        return row

    def cards(self):
        found = {}
        for row in self.client.list_all("work-items/"):
            number = REVERSE.get(row["id"])
            if number is not None:
                if number in found:
                    raise Conflict("Duplicate Planner card in paginated list")
                found[number] = self._checked(row, number)
            elif row.get("parent") == CARDS[1][0]:
                raise Conflict("An unapproved child appeared under CORE-1")
        if set(found) != set(CARDS):
            raise Conflict("Planner cohort is incomplete")
        return found

    def get(self, number):
        return self._checked(self.client.request("GET", f"{ROOT}work-items/{CARDS[number][0]}/"), number)

    def state(self, row):
        return self.state_names[row["state"]]

    def activities(self, row):
        cursor = None
        seen = set()
        events = []
        while True:
            query = {"per_page": 100}
            if cursor:
                query["cursor"] = cursor
            page = self.client.request("GET", f"{ROOT}work-items/{row['id']}/activities/?{urlencode(query)}")
            for event in page["results"]:
                if event.get("field") != "state" or event.get("deleted_at"):
                    continue
                if (event["workspace"], event["project"], event["issue"], event["verb"]) != (
                    WORKSPACE, PROJECT, row["id"], "updated"
                ):
                    raise Conflict("Unexpected Plane activity identity")
                if type(event["epoch"]) not in (int, float):
                    raise Conflict("Missing Plane activity timestamp")
                events.append(event)
            if not page["next_page_results"]:
                break
            cursor = page["next_cursor"]
            if not cursor or cursor in seen:
                raise Conflict("Plane activity pagination did not advance")
            seen.add(cursor)
        events.sort(key=lambda event: event["epoch"], reverse=True)
        return events

    def latest(self, row):
        events = self.activities(row)
        if not events:
            return None
        if events[0]["new_identifier"] != row["state"]:
            raise Conflict("Plane activity has not caught up with the work item")
        if len(events) > 1 and events[0]["epoch"] == events[1]["epoch"]:
            raise Conflict("Ambiguous latest Plane transition")
        return events[0]

    def prerequisites(self, number, row, cards):
        pinned = set(CARDS[number][2])
        # These links are the current tracker dependency contract. New or removed
        # links require reconciliation, even if a native relation still exists.
        local_links = set(re.findall(
            rf'/agromega/projects/{PROJECT}/issues/([0-9a-f-]{{36}})',
            row["description_html"],
        ))
        if local_links != {CARDS[n][0] for n in pinned}:
            raise Conflict(f"CORE-{number} description prerequisite links changed")
        native = self.client.request("GET", f"{ROOT}work-items/{row['id']}/relations/")
        missing = []
        for kind in ("blocked_by", "start_after", "finish_after"):
            for relation in native[kind]:
                uuid = relation["issue_id"]
                if relation["project_id"] != PROJECT or uuid not in REVERSE:
                    missing.append(f"{kind} {uuid} outside enrolled Planner scope")
                else:
                    pinned.add(REVERSE[uuid])
        missing.extend(f"CORE-{n}" for n in sorted(pinned) if self.state(cards[n]) != "Done")
        return missing

    def patch(self, number, observed, **changes):
        now = self.get(number)
        if any(now[k] != observed[k] for k in ("state", "labels", "updated_at", "description_html")):
            raise Conflict(f"CORE-{number} changed before tracker write")
        self.client.request("PATCH", f"{ROOT}work-items/{now['id']}/", changes)
        after = self.get(number)
        for key, expected in changes.items():
            value = after[key]
            if (set(value) != set(expected) if key == "labels" else value != expected):
                raise Conflict(f"CORE-{number} update could not be verified")
        return after
