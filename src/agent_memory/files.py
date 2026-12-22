"""An entry as a file in the Open Knowledge Format, and back.

What OKF has a field for goes there, so that any OKF tool understands it.  The rest goes into keys that start with
x-agent-memory-, which OKF leaves to us and asks other tools to keep.  docs/ARCHITECTURE.md holds the table.
"""

import difflib
import functools
import posixpath
import re
from collections.abc import Iterable, Mapping
from dataclasses import fields, replace
from typing import Any, cast, get_args
from urllib.parse import quote

from agent_memory import okf
from agent_memory.entry import Author, Confirmation, Entry, Rule, Source, Status, problems, weight

OWN = "x-agent-memory-"
FOLDERS = {"Decision": "decisions", "Episode": "episodes", "Summary": "summaries", "Fact": "facts", "Rule": "rules"}
OTHER = "other"  # the folder for all other types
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

_LISTED = ("status", "decided_by", "vendor", "model", "replaces", "labels", "local_only", "rule")


def path(type: str, id: str) -> str:
    """Where an entry is kept, from the top of the record.  An entry and its replacement have the same type."""
    return f"/{FOLDERS.get(type, OTHER)}/{id}.md"


def id_at(path: str) -> str:
    """The id of the entry that a file belongs to.  It is an entry, or the log of one."""
    name = path.rpartition("/")[2]
    return name.removesuffix(".md") if name.endswith(".md") else name.removesuffix(".jsonl")


def cited(resource: str) -> str | None:
    """The id of the entry that a link leads to, whether it names the entry, its log, or a place in one of them.

    Of a link to a folder it is the path, which is never the id of an entry.  Of an address it is None.
    """
    if not resource.startswith("/"):
        return None
    path = okf.file_of(resource)
    return id_at(path) or path


def successor(entry: Entry) -> str:
    """The id of the entry that replaced this one, also if that has another type.  It is empty if there is none."""
    by = entry.replaced_by
    id = (cited(by) or "") if "/" in by or ":" in by else by
    return id if id != entry.id else ""  # that is a file outside of the memory, where each id is there only once


def write(entry: Entry, at: str = "") -> str:
    """The text of the entry's file, which will be at this path, or else where `path` puts an entry.

    An unsound entry is a ValueError, and so is one whose `other` holds a field that the entry has itself, because
    nobody could say which of the two counts.  So is any that would not come back from there as it is, but for the ends
    of the lines in its body, which are written as Linux does.
    """
    if wrong := problems(entry):
        raise ValueError("; ".join(wrong))
    entry = replace(entry, body=entry.body.replace("\r\n", "\n"))
    text = okf.write(_fields(entry), entry.body)
    back = read(text, at or path(entry.type, entry.id))
    if changed := [each.name for each in fields(Entry) if getattr(back, each.name) != getattr(entry, each.name)]:
        raise ValueError(f"this would come back changed: {', '.join(changed)}")
    return text


def _fields(entry: Entry) -> dict[str, Any]:
    found: dict[str, Any] = {name: getattr(entry, ours) for name, ours in _PLAIN.items()}
    found["tags"] = list(entry.tags) or None
    found["status"] = OKF_STATUS[entry.status]
    found["superseded_by"] = _replacement(entry)
    other = dict(entry.other)
    found["generated"] = _with({"by": entry.author.name, "at": entry.written_at}, other.pop("generated", {})) or None
    found["verified"] = [_with({"by": event.by, "at": event.at}, event.other) for event in entry.confirmed] or None
    found["sources"] = [_source(source) for source in entry.sources] or None
    found |= {_own(name): getattr(entry, name) for name in _OURS}
    found[_own("status")] = entry.status
    found[_own("decided_by")] = entry.decided_by
    found[_own("vendor")] = entry.author.vendor
    found[_own("model")] = entry.author.model
    found[_own("replaces")] = list(entry.replaces) or None
    found[_own("labels")] = dict(entry.labels) or None
    found[_own("local_only")] = entry.local_only or None
    rule = entry.rule
    found[_own("rule")] = rule and {"answer": rule.answer, "tool": rule.tool, "contains": list(rule.contains)}
    return _with(found, other)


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
    values.setdefault("id", id_at(at))
    values.setdefault("title", values["id"])
    generated = dict(rest.pop("generated", {}))
    rule = _rule(_take(rest, _own("rule"), dict)) if _own("rule") in rest else None
    for name in ("status", "verified", "sources", "tags", _own("status")):
        rest.pop(name, None)
    entry = Entry(
        **values,
        body=body,
        status=_status(found),
        author=Author(
            name=generated.pop("by", ""),
            vendor=_take(rest, _own("vendor"), str, ""),
            model=_take(rest, _own("model"), str, ""),
        ),
        written_at=generated.pop("at", None) or "",
        sources=tuple(_read_source(source, at) for source in okf.listed(found, "sources")),
        confirmed=tuple(_confirmation(event) for event in okf.listed(found, "verified")),
        decided_by=_take(rest, _own("decided_by"), str, ""),
        replaces=_words(rest, _own("replaces")),
        replaced_by=_replaced_by(_take(rest, "superseded_by", str, ""), values["type"], values["id"], at),
        tags=_words({"tags": okf.listed(found, "tags")}, "tags"),
        labels=_take(rest, _own("labels"), dict, {}),
        local_only=_take(rest, _own("local_only"), bool, False),
        rule=rule,
        other=rest | ({"generated": generated} if generated else {}),
    )
    _check_spelling(rest, (*_OURS, *_LISTED))  # of what nobody has taken
    return entry


def _rule(found: dict[str, Any]) -> Rule:
    """A condition that is left out or not understood is an error, or the rule would match more than it should."""
    names = [each.name for each in fields(Rule)]
    if lacking := [name for name in names if name not in found]:
        raise ValueError(f"the rule doesn't say its {', '.join(lacking)}")
    if unknown := found.keys() - names:
        raise ValueError(f"the rule has the unknown field {', '.join(sorted(unknown))}")
    return Rule(answer=found["answer"], tool=_take(dict(found), "tool", str), contains=_words(dict(found), "contains"))


def _replacement(entry: Entry) -> str:
    """Where the entry is that replaced this one."""
    if "/" in entry.replaced_by or ":" in entry.replaced_by:  # it is none of ours
        return entry.replaced_by
    return quote(path(entry.type, entry.replaced_by)) if entry.replaced_by else ""


def _replaced_by(resource: str, type: str, own: str, at: str) -> str:
    """The id of the entry that replaced this one.  It is the whole link if that leads to no entry of the same type, or
    to one with the same id as this one, which stands in another folder.
    """
    resource = _from_top(resource, at)
    if not resource or okf.is_address(resource):
        return resource
    file = okf.file_of(resource)
    if file == (at or path(type, own)):
        raise ValueError("it replaces itself")
    id = id_at(file)
    is_entry = file == path(type, id) and id != own and not set(resource) & {"?", "#"}
    return id if is_entry else resource


def _status(found: Mapping[str, Any]) -> Status:
    """Our own status, unless somebody changed OKF's fields and left ours: then what those fields say."""
    said, ours = found.get("status", "stable"), found.get(_own("status"))
    if _own("status") in found and ours not in get_args(Status):
        raise ValueError(f"{_own('status')} is {ours!r}, and not one of {', '.join(get_args(Status))}")
    if "superseded_by" in found:
        return "superseded"
    if ours not in (None, "superseded", "confirmed") and OKF_STATUS[cast(Status, ours)] == said:
        return cast(Status, ours)
    if said == "deprecated":
        return "withdrawn"
    sure = any(weight(name) for name in okf.current(found))  # and so a change after the confirmation counts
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


def _check_spelling(rest: Mapping[str, Any], names: Iterable[str]) -> None:
    """If local_only were passed over because of one wrong letter, a hosted model could see the entry."""
    known = tuple(names)
    for name in rest:
        if meant := _meant(name, known):
            raise ValueError(f"{name} has to be written {_own(meant)}")


def speaks_of_a_rule(text: str) -> bool:
    """A file that can't be read may hold a rule if this is so, also if our field for it has a wrong letter."""
    names = set(re.findall(r'^[ \t]*+"?+([\w-]{15,25}+)"?+[ \t]*+:', text, re.MULTILINE))
    return "rule" in text.casefold() or len(names) > 1000 or any(_meant(name, ("rule",)) for name in names)


@functools.lru_cache(maxsize=1000)
def _meant(name: str, names: tuple[str, ...]) -> str:
    """Which of our fields this seems to be, or nothing.  Only the letters count."""
    said, ours = _letters(name), {_letters(each): each for each in names}
    if "local_only" in names:
        ours["local"] = "local_only"
    before, end = said[:-9], said[-9:]
    is_close = difflib.get_close_matches(end, ["localonly"], cutoff=0.8)
    if "local" in ours and is_close and difflib.get_close_matches(end[-4:], ["only"], cutoff=0.75):  # not "locally"
        words = re.findall("[a-z]+", name.casefold())
        if before in ("", "x") or any(
            difflib.get_close_matches(each, words, cutoff=0.7) for each in ("agent", "memory")
        ):
            return "local_only"
    start = _letters(OWN)
    likely = [said[:end] for end in range(len(start) - 4, len(start) + 5)]
    if not (like := difflib.get_close_matches(start, likely, n=1, cutoff=0.8)):
        return ""
    found = difflib.get_close_matches(said[len(like[0]) :], ours, n=1, cutoff=0.8)
    return ours[found[0]] if found else ""


def _letters(name: str) -> str:
    return re.sub("[^a-z]", "", name.casefold())


def _with(ours: Mapping[str, Any], other: Any) -> dict[str, Any]:
    """Those of our fields that are not empty, and all that other tools wrote, which can't say anything about ours."""
    if not isinstance(other, Mapping):
        raise ValueError(f"other holds {other!r} where the entry has fields of its own")
    if both := sorted(ours.keys() & other.keys()):
        raise ValueError(f"the entry itself says what {', '.join(both)} is, so other can't say it too")
    return {name: value for name, value in ours.items() if value not in (None, "")} | dict(other)


def _from_top(resource: str, at: str) -> str:
    """The link from the top of the record.  In a file it may start at the folder of the file, which OKF allows."""
    if not at or not resource or okf.is_address(resource) or resource.startswith("//"):  # which leads to a server
        return resource
    file = re.split("[?#]", resource, maxsplit=1)[0]
    path = posixpath.join(quote(posixpath.dirname(at)), file or quote(posixpath.basename(at)))
    path = posixpath.normpath(path.lstrip("/"))
    if path.split("/")[0] == "..":
        raise ValueError(f"{resource} leads out of the record")
    if path == ".":  # the folder at the top
        return f"/{resource[len(file) :]}"
    is_folder = file.endswith("/") or file.rpartition("/")[2] in (".", "..")
    return f"/{path}{'/' if is_folder else ''}{resource[len(file) :]}"


def _source(source: Source) -> dict[str, Any]:
    named = {"id": source.id, "resource": source.resource, "title": source.title, _own("kind"): source.kind}
    return _with(named, source.other)


def _read_source(found: Mapping[str, Any], at: str) -> Source:
    rest = {name: value for name, value in found.items() if value is not None or name not in ("id", "title")}
    resource, kind = rest.pop("resource"), rest.pop(_own("kind"), "outside")
    _check_spelling(rest, ("kind",))
    return Source(
        resource=resource if okf.is_scope(resource) else _from_top(resource, at),
        kind=kind,
        id=rest.pop("id", ""),
        title=rest.pop("title", ""),
        other=rest,
    )


def _confirmation(found: Mapping[str, Any]) -> Confirmation:
    rest = dict(found)
    return Confirmation(by=rest.pop("by"), at=rest.pop("at"), other=rest)
