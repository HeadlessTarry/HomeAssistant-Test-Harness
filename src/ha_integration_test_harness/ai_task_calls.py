"""Matching and reporting for the ``ai_task.generate_data`` calls the test harness records.

An AI task call is a dict with ``task_name``, ``instructions``, ``entity_id``, ``structure``,
``attachments`` and ``time``. These helpers hold the pure logic behind
``HomeAssistant.assert_ai_task_called()``, so the client only does I/O.
"""

from collections.abc import Sequence
from typing import Any

from .notifications import data_is_subset


def fragments_of(instructions_containing: str | Sequence[str] | None) -> list[str]:
    """Return the fragments to look for: none, one, or each of a sequence."""
    if instructions_containing is None:
        return []
    if isinstance(instructions_containing, str):
        return [instructions_containing]
    return list(instructions_containing)


def matches(
    call: dict[str, Any],
    task_name: str | None = None,
    instructions: str | None = None,
    instructions_containing: str | Sequence[str] | None = None,
    entity_id: str | None = None,
    structure: dict[str, Any] | None = None,
) -> bool:
    """Return whether ``call`` satisfies every param that is given (not None)."""
    if task_name is not None and call["task_name"] != task_name:
        return False
    if instructions is not None and call["instructions"] != instructions:
        return False
    fragments = fragments_of(instructions_containing)
    if fragments and not (isinstance(call["instructions"], str) and all(fragment in call["instructions"] for fragment in fragments)):
        return False
    if entity_id is not None and call["entity_id"] != entity_id:
        return False
    return structure is None or data_is_subset(structure, call["structure"])


def describe_query(
    task_name: str | None,
    instructions: str | None,
    instructions_containing: str | Sequence[str] | None,
    entity_id: str | None,
    structure: dict[str, Any] | None,
) -> str:
    """Describe what an assert looked for, listing only the params it was given."""
    given = [
        f"{name}={value!r}"
        for name, value in (
            ("task_name", task_name),
            ("instructions", instructions),
            ("instructions_containing", None if instructions_containing is None else (instructions_containing if isinstance(instructions_containing, str) else list(instructions_containing))),
            ("entity_id", entity_id),
            ("structure", structure),
        )
        if value is not None
    ]
    return ", ".join(given) if given else "any params"


def describe_recorded(calls: list[dict[str, Any]]) -> str:
    """List every recorded call, one per line, for a failing assert's message."""
    if not calls:
        return "No AI task calls were recorded in this test."
    noun = "AI task call" if len(calls) == 1 else "AI task calls"
    lines = [f"The test recorded {len(calls)} {noun}:"]
    for index, call in enumerate(calls, start=1):
        lines.append(
            f"  {index}. {call['time']:%H:%M:%S} task_name={call['task_name']!r} instructions={call['instructions']!r} entity_id={call['entity_id']!r} "
            f"structure={call['structure']!r} attachments={call['attachments']!r}"
        )
    return "\n".join(lines)
