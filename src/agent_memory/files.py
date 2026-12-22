"""An entry as a file in the Open Knowledge Format, and back.

What OKF has a field for goes there, so that any OKF tool understands it.  The rest goes into keys that start with
x-agent-memory-, which OKF leaves to us and asks other tools to keep.  docs/ARCHITECTURE.md holds the table.
"""

from collections.abc import Mapping
from typing import Any

from agent_memory import okf
from agent_memory.entry import Entry, Source, Status, problems

OWN = "x-agent-memory-"
FOLDERS = {"Decision": "decisions", "Episode": "episodes", "Summary": "summaries", "Fact": "facts", "Rule": "rules"}
OKF_STATUS: dict[Status, str] = {
    "assumed": "draft",
    "disputed": "draft",
    "confirmed": "stable",
    "superseded": "deprecated",
    "withdrawn": "deprecated",
    "archived": "deprecated",
}
# Fields that are the same on both sides, under OKF's names and under ours.
_PLAIN = {"type": "type", "title": "title", "description": "description", "stale_after": "check_again"}
_OURS: dict[str, Any] = dict.fromkeys(
    ("id", "key", "scope", "settled_by", "words", "true_from", "true_until", "learned_at", "dropped_at"), str
) | {"confidence": int | float}


def path(type: str, id: str) -> str:
    """Where an entry is kept, from the top of the record.  An entry and its replacement have the same type."""
    return f"/{FOLDERS.get(type, 'other')}/{id}.md"


def write(entry: Entry) -> str:
    """The text of the entry's file.  An unsound entry is a ValueError, and so is one whose `other` holds a field that
    the entry has itself, because nobody could say which of the two counts.
    """
    if wrong := problems(entry):
        raise ValueError("; ".join(wrong))
    found: dict[str, Any] = {name: getattr(entry, ours) or None for name, ours in _PLAIN.items()}
    found["tags"] = list(entry.tags) or None
    found["status"] = OKF_STATUS[entry.status]
    found["superseded_by"] = _replacement(entry) or None
    other = dict(entry.other)
    found["generated"] = _with({"by": entry.author.name, "at": entry.written_at}, other.pop("generated", {}))
    found["verified"] = [_with({"by": event.by, "at": event.at}, event.other) for event in entry.confirmed] or None
    found["sources"] = [_source(source) for source in entry.sources] or None
    for name in _OURS:
        value = getattr(entry, name)
        found[_own(name)] = None if value == "" else value
    found[_own("status")] = entry.status
    found[_own("decided_by")] = entry.decided_by or None
    found[_own("vendor")] = entry.author.vendor or None
    found[_own("model")] = entry.author.model or None
    found[_own("replaces")] = list(entry.replaces) or None
    found[_own("labels")] = dict(entry.labels) or None
    found[_own("local_only")] = entry.local_only or None
    rule = entry.rule
    found[_own("rule")] = rule and {"answer": rule.answer, "tool": rule.tool, "contains": list(rule.contains)}
    fields = {name: value for name, value in _with(found, other).items() if value is not None or name in other}
    return okf.write(fields, entry.body.replace("\r\n", "\n"))


def _replacement(entry: Entry) -> str:
    """Where the entry is that replaced this one."""
    if "/" in entry.replaced_by or ":" in entry.replaced_by:  # it is none of ours
        return entry.replaced_by
    return path(entry.type, entry.replaced_by) if entry.replaced_by else ""


def _own(name: str) -> str:
    return OWN + name.replace("_", "-")


def _with(fields: Mapping[str, Any], other: Mapping[str, Any]) -> dict[str, Any]:
    """Our fields and those that other tools wrote, which must not say anything about ours."""
    if both := sorted(fields.keys() & other.keys()):
        raise ValueError(f"the entry itself says what {', '.join(both)} is, so other can't say it too")
    return {**fields, **other}


def _source(source: Source) -> dict[str, Any]:
    named = {"id": source.id, "resource": source.resource, "title": source.title, _own("kind"): source.kind}
    return {name: value for name, value in _with(named, source.other).items() if value or name in source.other}
