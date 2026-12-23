"""Entries and answers as JSON, for programs that don't use Python, and as text, for models."""

import hashlib
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import fields, is_dataclass
from typing import Any, NoReturn, cast, get_args

from agent_memory.api import (
    Answer,
    Author,
    Entry,
    Explained,
    Found,
    Preflight,
    Recalled,
    Rule,
    RuleAnswer,
    Source,
    SourceKind,
)
from agent_memory.store import UNSEEN, shown

# What a program may say about an entry that it suggests.  Memory itself decides on all the rest.
GIVEN = {
    "type": "Decision, Rule, or another kind of entry in words that start with a capital letter",
    "title": "what it says, in one line",
    "sources": "where it comes from: a resource, which is an address or the id of an entry as /id.md, and a kind",
    "id": "small letters, digits, dots and dashes; made from the title if it is left out",
    "body": "the reasons, and what else has to be known, in Markdown",
    "description": "one sentence for lists",
    "key": "an exact name to find it by, such as deploy.region",
    "replaces": "the ids of the entries that no longer hold once this one is confirmed",
    "decided_by": "who decided it: human: and a name for a person",
    "words": "the exact words of that person",
    "true_from": "the day or moment from which it holds",
    "true_until": "the day or moment until which it holds",
    "check_again": "the day on which it should be looked at again",
    "tags": "words to sort it by",
    "labels": 'what it is for, with a text in each field and commas between several values: {"role": "builder,tester"}',
    "local_only": "true if no hosted model may ever see it",
    "rule": "for a Rule: the answer, and the tool and the texts that it looks for",
}
_SHOWN = {"id", "type", "title", "status", "written_at", "true_from", "true_until", "body", "sources"}
_SHOWN |= {"replaces", "replaced_by"}
_EMPTY: tuple[Any, ...] = (None, "", [], {}, False)
_LISTS = ("replaces", "tags")
_TRUTHS = ("local_only",)


def loads(text: str) -> Any:
    """JSON data.  A ValueError if it is none, also for NaN and the like, which Python would take."""
    try:
        return json.loads(text, parse_constant=_no_number)
    except RecursionError:
        raise ValueError("it has too many brackets within each other") from None


def data(value: Any) -> Any:
    """An answer or an entry as JSON data, without the fields that are empty."""
    if is_dataclass(value) and not isinstance(value, type):
        pairs = ((each.name, data(getattr(value, each.name))) for each in fields(value))
        return {name: inner for name, inner in pairs if inner not in _EMPTY or isinstance(inner, float)}  # not 0.0
    if isinstance(value, Mapping):
        return {name: data(inner) for name, inner in value.items()}
    if isinstance(value, list | tuple):
        return [data(inner) for inner in value]
    return value


def answer(given: Answer) -> dict[str, Any]:
    """An answer as JSON data.  If there is no problem, what was asked for is in it even if nothing was found."""
    asked = fields(given)[1].name  # the first one after `problem`
    found = {} if given.problem else {asked: data(getattr(given, asked))}
    return found | cast(dict[str, Any], data(given))


def compact(given: Any) -> str:
    """JSON data in one line, with no more signs than it needs, because a model may pay for each."""
    return UNSEEN.sub(_escaped, json.dumps(given, ensure_ascii=False, separators=(",", ":")))


def wide(given: Any) -> str:
    """JSON data with a line for each field, for a person at a terminal."""
    return UNSEEN.sub(_escaped, json.dumps(given, ensure_ascii=False, indent=2))


def text(given: Answer) -> str:
    """An answer as a model gets to see it.  The same answer always gives the same text."""
    found: list[str]
    if isinstance(given, Recalled):
        found = [item.text for item in given.items]
    elif isinstance(given, Found):
        found = [shown(entry, ()) for entry in given.entries]
    elif isinstance(given, Preflight):
        found = [given.answer, *(shown(entry, ()) for entry in given.rules)]
    elif isinstance(given, Explained):
        found = [*_explained(given)]
    else:
        return compact(answer(given))
    if given.problem:
        found.append(f"Problem: {given.problem}")
    elif not found:
        found.append("Nothing was found.")
    if isinstance(given, Recalled) and given.left_out:
        found.append(f"{given.left_out} more were left out, because of the budget.")
    if isinstance(given, Recalled) and given.elsewhere:
        found.append(f"{given.elsewhere} more are for another place in the work.")
    if given.partial and found != ["clear"]:
        found.append("Some memories may not be shown here.")
    return "\n\n".join(found)


def line(entry: Entry) -> str:
    """The first line of the text of an entry: its id, its title, its status and its dates."""
    return shown(entry, ()).split("\n", 1)[0]


def _explained(given: Explained) -> Iterator[str]:
    """The entry as always, all that isn't in there, and one line for each that it replaced or that replaced it.

    A person confirms what they see here, so nothing in the entry may be missing.
    """
    if given.removed:
        yield "It was purged."
    if given.entry:
        known = _SHOWN | ({"words", "decided_by"} if given.entry.words else set())
        if any(data(source).keys() - {"resource", "kind"} for source in given.entry.sources):
            known -= {"sources"}  # their titles, and what other tools wrote there, are only here
        more = {name: value for name, value in data(given.entry).items() if name not in known}
        lines = [shown(given.entry, ()), f"More: {compact(more)}"]
        if use := data(given.use):
            lines.append(f"Use: {compact(use)}")
        yield "\n".join(lines)
        others = [each for each in given.history if each.id != given.entry.id]
        if others:
            yield "\n".join(["History:", *map(line, others)])


def suggested(given: Any, author: Author, at: str) -> Entry:
    """The entry that a program suggests.  A ValueError names what is wrong with it."""
    found = _object(given, tuple(GIVEN), "the entry")
    values: dict[str, Any] = {}
    for name, value in found.items():
        if name in _LISTS:
            values[name] = tuple(_text(each, name) for each in _list(value, name))
        elif name in _TRUTHS:
            if not isinstance(value, bool):
                raise ValueError(f"{name} is neither true nor false")
            values[name] = value
        elif name == "sources":
            values[name] = tuple(_source(each) for each in _list(value, name))
        elif name == "labels":
            values[name] = {label: _label(each) for label, each in _object(value, None, name).items()}
        elif name == "rule":
            values[name] = _rule(value)
        else:
            values[name] = _text(value, name)
    for name in ("type", "title"):
        if not values.get(name):
            raise ValueError(f"the entry has no {name}")
    values["id"] = values.get("id") or named(values["title"], repr(sorted(found.items())))
    return Entry(**values, author=author, written_at=at)


def named(title: str, all: str) -> str:
    """An id that says what the entry is about, and that another entry with the same title doesn't get."""
    start = "-".join(re.findall(r"[a-z0-9]+", title.casefold()))[:40].strip("-") or "entry"
    return f"{start}-{hashlib.sha256(all.encode('utf-8', 'backslashreplace')).hexdigest()[:6]}"


def _escaped(sign: re.Match[str]) -> str:
    """As JSON writes it, which takes two of these for a sign with a number above ffff."""
    both = sign[0].encode("utf-16-be").hex()
    return "".join(f"\\u{both[at : at + 4]}" for at in range(0, len(both), 4))


def _no_number(text: str) -> NoReturn:
    raise ValueError(f"{text} is not JSON")


def _source(given: Any) -> Source:
    found = _object(given, ("resource", "kind", "title"), "a source")
    texts = {name: _text(value, f"the {name} of a source") for name, value in found.items()}
    kind = texts.get("kind", "")
    if not texts.get("resource") or kind not in get_args(SourceKind):
        raise ValueError(f"a source needs a resource, and a kind out of {', '.join(get_args(SourceKind))}")
    return Source(resource=texts["resource"], kind=cast(SourceKind, kind), title=texts.get("title", ""))


def _rule(given: Any) -> Rule:
    found = _object(given, ("answer", "tool", "contains"), "the rule")
    answer = found.get("answer")
    if answer not in get_args(RuleAnswer):
        raise ValueError(f"the answer of the rule has to be one of {', '.join(get_args(RuleAnswer))}")
    tool = _text(found.get("tool", ""), "the tool of the rule")
    contains = tuple(_text(each, "contains") for each in _list(found.get("contains", []), "contains"))
    return Rule(answer=cast(RuleAnswer, answer), tool=tool, contains=contains)


def _object(given: Any, names: tuple[str, ...] | None, what: str) -> dict[str, Any]:
    if not isinstance(given, Mapping) or not all(isinstance(name, str) for name in given):
        raise ValueError(f"{what} is no JSON object")
    if names is not None and (more := sorted(set(given) - set(names))):
        raise ValueError(f"{what} has the unknown field {', '.join(more)}")
    return dict(given)


def _list(given: Any, what: str) -> list[Any]:
    if not isinstance(given, list):
        raise ValueError(f"{what} is no list")
    return given


def _label(given: Any) -> str:
    if not isinstance(given, str):
        raise ValueError('a label is no text; several values go into one, such as "2.1,2.2"')
    return given


def _text(given: Any, what: str) -> str:
    if not isinstance(given, str):
        raise ValueError(f"{what} is no text")
    return given
