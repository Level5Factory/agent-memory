"""An entry as a file in the Open Knowledge Format, and back.

What OKF has a field for goes there, so that any OKF tool understands it.  The rest goes into keys that start with
x-agent-memory-, which OKF leaves to us and asks other tools to keep.  docs/ARCHITECTURE.md holds the table.
"""

import posixpath
from collections.abc import Mapping
from typing import Any, cast

from agent_memory import okf
from agent_memory.entry import Author, Confirmation, Entry, Rule, Source, Status, problems, weight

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
_THEIRS = {*_PLAIN, "tags", "status", "superseded_by", "generated", "verified", "sources"}
_OURS: dict[str, Any] = dict.fromkeys(
    ("id", "key", "scope", "settled_by", "words", "true_from", "true_until", "learned_at", "dropped_at"), str
) | {"confidence": int | float}


def path(type: str, id: str) -> str:
    """Where an entry is kept, from the top of the record.  An entry and its replacement have the same type."""
    return f"/{FOLDERS.get(type, 'other')}/{id}.md"


def cited(resource: str) -> str | None:
    """The id of the entry that a source leads to, whether it names the entry, its log, or a place in one of them."""
    if not resource.startswith("/"):
        return None
    name = resource.partition("#")[0].rpartition("/")[2]
    return name.removesuffix(".md") if name.endswith(".md") else name.removesuffix(".jsonl")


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


def read(text: str, at: str = "") -> Entry:
    """The entry in a file.  Its path, such as /decisions/d-1.md, completes what other tools wrote."""
    found, body = okf.read(text)
    said = okf.given(found)
    found = {name: value for name, value in found.items() if name in said or name not in _THEIRS}
    if wrong := okf.problems(found):
        raise okf.NotRead("; ".join(wrong))
    try:
        entry = _entry(found, body, at)
        wrong = problems(entry)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise okf.NotRead(f"a field holds something else than it should: {error}") from None
    if wrong:
        raise okf.NotRead("; ".join(wrong))
    return entry


def _entry(found: dict[str, Any], body: str, at: str) -> Entry:
    rest = dict(found)
    values: dict[str, Any] = {ours: _take(rest, name, str) for name, ours in _PLAIN.items() if name in rest}
    values |= {name: _take(rest, _own(name), kind) for name, kind in _OURS.items() if _own(name) in rest}
    values.setdefault("id", cited(at) or "")
    values.setdefault("title", values["id"])
    generated = dict(rest.pop("generated", {}))
    rule = _take(rest, _own("rule"), dict, {})
    for name in ("status", "verified", "sources", "tags", _own("status")):
        rest.pop(name, None)
    return Entry(
        **values,
        body=body,
        status=_status(found),
        author=Author(
            name=generated.pop("by", "unknown"),
            vendor=_take(rest, _own("vendor"), str, ""),
            model=_take(rest, _own("model"), str, ""),
        ),
        written_at=generated.pop("at", None) or "1970-01-01",
        sources=tuple(_read_source(source, at) for source in okf.listed(found, "sources")),
        confirmed=tuple(_confirmation(event) for event in okf.listed(found, "verified")),
        decided_by=_take(rest, _own("decided_by"), str, ""),
        replaces=_words(rest, _own("replaces")),
        replaced_by=_replaced_by(_take(rest, "superseded_by", str, ""), values["type"], at),
        tags=_words({"tags": okf.listed(found, "tags")}, "tags"),
        labels=_take(rest, _own("labels"), dict, {}),
        local_only=_take(rest, _own("local_only"), bool, False),
        rule=_rule(rule) if rule else None,
        other=rest | ({"generated": generated} if generated else {}),
    )


def _rule(found: dict[str, Any]) -> Rule:
    rest = dict(found)
    rule = Rule(answer=rest.pop("answer"), tool=_take(rest, "tool", str), contains=_words(rest, "contains"))
    if rest:  # it may be a condition, and then the rule would match more than it should
        raise ValueError(f"the rule has the unknown field {', '.join(rest)}")
    return rule


def _replacement(entry: Entry) -> str:
    """Where the entry is that replaced this one."""
    if "/" in entry.replaced_by or ":" in entry.replaced_by:  # it is none of ours
        return entry.replaced_by
    return path(entry.type, entry.replaced_by) if entry.replaced_by else ""


def _replaced_by(resource: str, type: str, at: str) -> str:
    """The id of the entry that replaced this one, or the whole path or address if that is none of ours."""
    resource = _from_top(resource, at)
    id = cited(resource) or ""
    if id and resource == path(type, id):
        return id
    if resource.startswith("/") and resource.split("/")[1] in (*FOLDERS.values(), "other"):
        raise ValueError(f"{resource} can't replace it, because it is no entry of the same type")
    return resource


def _status(found: Mapping[str, Any]) -> Status:
    """Our own status, unless somebody changed OKF's fields and left ours: then what those fields say."""
    said, ours = found.get("status", "stable"), found.get(_own("status"))
    if "superseded_by" in found:
        return "superseded"
    if ours != "superseded" and OKF_STATUS.get(cast(Status, ours)) == said:
        return cast(Status, ours)
    if said == "deprecated":
        return "withdrawn"
    sure = any(weight(name) for name in okf.current(found))
    return "confirmed" if said == "stable" and sure else "assumed"


def _take(found: dict[str, Any], name: str, kind: Any, default: Any = None) -> Any:
    value = found.pop(name, default)
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        raise TypeError(f"{name} is {value!r}")
    return value


def _words(found: dict[str, Any], name: str) -> tuple[str, ...]:
    words = _take(found, name, list, [])
    if not all(isinstance(word, str) for word in words):
        raise TypeError(f"{name} is {words!r}")
    return tuple(words)


def _own(name: str) -> str:
    return OWN + name.replace("_", "-")


def _with(fields: Mapping[str, Any], other: Mapping[str, Any]) -> dict[str, Any]:
    """Our fields and those that other tools wrote, which must not say anything about ours."""
    if both := sorted(fields.keys() & other.keys()):
        raise ValueError(f"the entry itself says what {', '.join(both)} is, so other can't say it too")
    return {**fields, **other}


def _from_top(resource: str, at: str) -> str:
    """The path from the top of the record.  In a file it may start at the folder of the file, which OKF allows."""
    if not at or not resource or ":" in resource.partition("/")[0]:
        return resource
    file, mark, place = resource.partition("#")
    path = posixpath.join(posixpath.dirname(at), file or posixpath.basename(at))
    path = posixpath.normpath(path.lstrip("/"))
    if path.split("/")[0] == "..":
        raise ValueError(f"{resource} leads out of the record")
    return f"/{path}{mark}{place}"


def _source(source: Source) -> dict[str, Any]:
    named = {"id": source.id, "resource": source.resource, "title": source.title, _own("kind"): source.kind}
    return {name: value for name, value in _with(named, source.other).items() if value or name in source.other}


def _read_source(found: Mapping[str, Any], at: str) -> Source:
    rest = dict(found)
    return Source(
        resource=_from_top(rest.pop("resource"), at),
        kind=rest.pop(_own("kind"), "outside"),
        id=rest.pop("id", ""),
        title=rest.pop("title", ""),
        other=rest,
    )


def _confirmation(found: Mapping[str, Any]) -> Confirmation:
    rest = dict(found)
    return Confirmation(by=rest.pop("by"), at=rest.pop("at"), other=rest)
