"""The agent's execution plan (specs/006-execution-visibility).

The main agent writes its plan with the `write_todos` tool (LangChain's
TodoListMiddleware). The runner does not stream that tool as a step: it turns each
call into a `plan` event (a full snapshot of the items) and stamps every later step
with the id of the item that was in progress, so clients can file steps under items.
"""

from typing import Any

PLAN_TOOL = "write_todos"
STATUSES = ("pending", "in_progress", "completed")
PLAN_MARKS = {"completed": "☑", "in_progress": "◐", "pending": "☐"}


class PlanTracker:
    """Latest plan of one run, with item ids that stay stable across rewrites.

    write_todos items have no ids: an item keeps its id while its text is unchanged,
    and reworded or new items get new ids (steps filed under an old id then show as
    "other steps", which is better than filing them under the wrong item).
    """

    def __init__(self) -> None:
        self.items: list[dict] = []
        self._ids: dict[str, str] = {}
        # Items the latest update moved to completed: the work that update wrapped up.
        self.just_completed: list[str] = []

    def update_from_call(self, args: dict[str, Any]) -> dict | None:
        """Apply one write_todos call's arguments; the plan event, or None if malformed."""
        todos = args.get("todos") if isinstance(args, dict) else None
        if not isinstance(todos, list):
            return None
        items = []
        for todo in todos:
            if not isinstance(todo, dict):
                return None
            content, status = todo.get("content"), todo.get("status")
            if not isinstance(content, str) or not content.strip() or status not in STATUSES:
                return None
            key = content.strip()
            if key not in self._ids:
                self._ids[key] = str(len(self._ids) + 1)
            items.append({"id": self._ids[key], "content": key, "status": status})
        # Models sometimes drop finished items when they rewrite the list; keep them in
        # place, so the steps filed under them stay visible.
        kept = {item["id"] for item in items}
        for index, old in enumerate(self.items):
            if old["status"] == "completed" and old["id"] not in kept:
                items.insert(min(index, len(items)), dict(old))
        before = {item["id"]: item["status"] for item in self.items}
        self.just_completed = [
            item["id"]
            for item in items
            if item["status"] == "completed" and before.get(item["id"]) != "completed"
        ]
        self.items = items
        return {"type": "plan", "items": [dict(item) for item in items]}

    @property
    def active_id(self) -> str | None:
        """The item being worked on: the single in-progress one, else None.

        With several items in progress (parallel work) a step can't be placed
        reliably, so it is left unstamped.
        """
        active = [item["id"] for item in self.items if item["status"] == "in_progress"]
        return active[0] if len(active) == 1 else None

    def step_item_id(self, updated_this_step: bool) -> str | None:
        """The item to file a model step under: the one in progress or, for a step whose
        plan update finished the work (nothing left in progress), the item it completed.
        """
        if active := self.active_id:
            return active
        if updated_this_step and len(self.just_completed) >= 1:
            return self.just_completed[-1]
        return None


def plan_line(items: list[dict]) -> str:
    """One-line text form of a stored plan, replayed to the model on later turns."""
    parts = []
    for item in items:
        mark = PLAN_MARKS.get(item.get("status", ""), "☐")
        suffix = "" if item.get("status") == "completed" else " (not done)"
        parts.append(f"{mark} {item.get('content', '')}{suffix}")
    return "Plan: " + " · ".join(parts)
