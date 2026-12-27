"""What one memory holds, and what makes it a sound one."""

import functools
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime, timedelta
from types import UnionType
from typing import Any, Literal, cast, get_args, get_origin, get_type_hints

from agent_memory.okf import file_of, is_address, is_after, is_scope, moment

Status = Literal["assumed", "confirmed", "disputed", "superseded", "withdrawn", "archived"]
SourceKind = Literal["check", "person", "tool", "model", "outside"]
Scope = Literal["session", "project", "organization"]
RuleAnswer = Literal["warn", "ask", "deny"]

PERSON = "human:"
CHECK = "process:"
_ID = re.compile(r"[a-z0-9]([a-z0-9._-]{0,98}[a-z0-9])?", re.ASCII)
_RESERVED = re.compile(r"index|log|(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.ASCII)  # by OKF, and by Windows
_NOWHERE = ("", ".", "..")  # as a part of a path
_UNSAFE = re.compile(r'[<>:"/\\|?*]|^[. ]|[. ]$')
_BREAKS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")  # what ends a line, or controls a terminal
_HALF = re.compile("[\ud800-\udfff]")  # of a character, which Python allows and no file can hold
_TYPE = re.compile(r"[A-Z][A-Za-z]*( [A-Za-z]+)*", re.ASCII)


@dataclass(frozen=True, kw_only=True)
class Author:
    """Who writes: `name/version` for an agent, or `human:` and a name for a person."""

    name: str
    vendor: str = ""  # of the model that the agent runs on
    model: str = ""


@dataclass(frozen=True, kw_only=True)
class Source:
    resource: str  # the path of another entry, such as /episodes/a1.md, or an address; other tools also use words
    kind: SourceKind
    id: str = ""
    title: str = ""
    other: Mapping[str, Any] = field(default_factory=dict)  # fields that other tools wrote, kept as they are


@dataclass(frozen=True, kw_only=True)
class Confirmation:
    by: str
    at: str
    other: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Rule:
    """When an entry of the type Rule speaks up: for this tool, if the action holds all of these texts."""

    answer: RuleAnswer
    tool: str = ""  # any tool, if it is empty
    contains: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Entry:
    """One memory.  Times are a date, or a date and time with its offset."""

    id: str
    type: str  # Decision, Episode, Summary, Fact, Rule, or a type of the project's own
    title: str
    author: Author
    written_at: str  # empty if a file from another tool doesn't say it, and then its author may have no name
    body: str = ""
    description: str = ""
    key: str = ""  # an exact name to look it up by; at most one confirmed entry answers to it at a time
    status: Status = "assumed"
    scope: Scope = "project"
    sources: tuple[Source, ...] = ()
    confirmed: tuple[Confirmation, ...] = ()
    settled_by: str = ""  # who gave it the status that it has
    decided_by: str = ""  # an agent's own decision is a suggestion until a person confirms it
    words: str = ""  # exactly what the person said
    true_from: str | None = None
    true_until: str | None = None  # the first moment at which it is no longer true, so a date is not part of it
    learned_at: str | None = None
    dropped_at: str | None = None
    confidence: float | None = None
    replaces: tuple[str, ...] = ()
    replaced_by: str = ""  # an id, or else a path or address: of another type, or a file with the same id elsewhere
    check_again: str | None = None
    tags: tuple[str, ...] = ()
    labels: Mapping[str, str] = field(default_factory=dict)
    local_only: bool = False
    rule: Rule | None = None
    other: Mapping[str, Any] = field(default_factory=dict)

    @property
    def weight(self) -> int:
        """The most weight that anyone who settled it has.  Whoever has less can't change it."""
        return max(weight(by) for by in (self.settled_by, *(event.by for event in self.confirmed)))

    @property
    def is_confirmed_by_a_person(self) -> bool:
        """What it says now.  If it is confirmed, but not by a person, then a check did it."""
        return any(weight(event.by) == 2 and _is_current(self, event) for event in self.confirmed)


def is_id(text: str) -> bool:
    """It can name a new entry and its file, also on Windows, where big and small letters are the same."""
    return bool(_ID.fullmatch(text)) and _is_name(text)


def _is_name(text: str) -> bool:
    """It can name a file on every system.  The files of other tools have names of any kind."""
    if not text.isprintable() or _UNSAFE.search(text) or _RESERVED.fullmatch(text.casefold()):
        return False
    return 0 < len(text.encode()) <= 250  # with the ending, most systems allow 255


def _is_link(text: str, *, folder: bool = True) -> bool:
    """It is an address, or a path from the top of the record that can't lead out of it, on Windows too.

    With a / at the end, it is the path of a folder, and so no entry can be meant.  Only a source may be one.
    """
    if is_address(text):
        return True
    try:
        top, *parts = file_of(text).split("/")
    except ValueError:
        return False
    if parts == [""]:  # the folder at the top
        return folder and not top
    if len(parts) > 1 and not parts[-1]:
        parts.pop()
        if not folder or parts[-1].endswith((".md", ".jsonl")):
            return False
    safe = all(part.isprintable() and part not in _NOWHERE and not set(part) & {"\\", ":"} for part in parts)
    return not top and bool(parts) and safe


def weight(by: str) -> int:
    """2 for a person, 1 for a check that passed, and 0 for an agent."""
    return next((n for start, n in ((PERSON, 2), (CHECK, 1)) if by.startswith(start) and by[len(start) :].strip()), 0)


def problems(entry: Entry) -> list[str]:
    """All reasons why the entry can't be kept as it is.  If a value is of the wrong type, only that can be checked."""
    found = [f"{name} is of the wrong type" for name, kind in _types(Entry) if not _fits(getattr(entry, name), kind)]
    if found:
        return found
    if not _is_name(entry.id):
        found.append(f"the id {entry.id!r} can't name a file on every system")
    if not entry.type.strip() or entry.type.splitlines() != [entry.type]:
        found.append(f"the type {entry.type!r} has to be one line of text")
    if not entry.title.strip():
        found.append("it has no title")
    if entry.written_at and not entry.author.name.strip():
        found.append("it says when it was written, but not by whom")
    found += _time("written_at", entry.written_at or None)
    for name in ("true_from", "true_until", "learned_at", "dropped_at", "check_again"):
        found += _time(name, getattr(entry, name))
    for event in entry.confirmed:
        found += [] if event.by.strip() else ["a confirmation doesn't say by whom"]
        found += _time("a confirmation", event.at)
    found += [
        f"{first} is after {last}" for first, last, late in _SPANS if _is_after(entry, first, last, late_on_a_day=late)
    ]
    for name, value, allowed in (
        ("status", entry.status, get_args(Status)),
        ("scope", entry.scope, get_args(Scope)),
        *(("kind of a source", source.kind, get_args(SourceKind)) for source in entry.sources),
        *([("answer of the rule", entry.rule.answer, get_args(RuleAnswer))] if entry.rule else []),
    ):
        if value not in allowed:
            found.append(f"the {name} is {value!r}, and not one of {', '.join(allowed)}")
    if not all(_is_link(source.resource) or is_scope(source.resource) for source in entry.sources):
        found.append("a source is neither an address nor a path from the top of the record")
    if any(_BREAKS.search(source.resource) for source in entry.sources):
        found.append("a source has to be one line of text")
    found += [f"it replaces {id!r}, which can't be the id of an entry" for id in entry.replaces if not _is_name(id)]
    if entry.replaced_by and not _is_name(entry.replaced_by) and not _is_link(entry.replaced_by, folder=False):
        found.append("what replaced it is neither an id, nor an address or a path from the top of the record")
    if entry.status == "confirmed" and not any(
        weight(event.by) and _is_current(entry, event) for event in entry.confirmed
    ):
        found.append("it is confirmed, but by no person and no check since it was last changed")
    if (entry.status == "superseded") != bool(entry.replaced_by):
        found.append("the status superseded and the entry that replaced it go together")
    if entry.id in (*entry.replaces, entry.replaced_by):
        found.append("it replaces itself")
    if entry.confidence is not None and not 0 <= entry.confidence <= 1:
        found.append("the confidence is not between 0 and 1")
    if (entry.type == "Rule") != (entry.rule is not None):
        found.append("the type Rule and what the rule looks for go together")
    if entry.rule and not entry.rule.tool and not any(entry.rule.contains):
        found.append("the rule would match every action")
    try:
        if any(_HALF.search(text) for text in texts(entry)):
            found.append("it holds half a character, which can't be written to a file")
    except RecursionError:
        found.append("a value in it holds itself, or nests too deep")
    return found


def missing(entry: Entry) -> list[str]:
    """What a new entry has to say as well.  A file that another tool wrote is kept without it."""
    found = []
    if not is_id(entry.id):
        found.append(f"the id {entry.id!r} has to be small letters, digits, dots and dashes, and safe as a file name")
    if not _TYPE.fullmatch(entry.type):
        found.append(f"the type {entry.type!r} has to be words that start with a capital letter")
    if not entry.author.name.strip():
        found.append("it doesn't say who wrote it")
    if not entry.written_at:
        found.append("it doesn't say when it was written")
    if any(is_scope(source.resource) for source in entry.sources):
        found.append("a source is only described, and has to be an address or a path that somebody can follow")
    return found


def overlap(one: Entry, two: Entry) -> bool:
    """Both are true at some moment.  The end is not part of the time, so what ends as it starts is never true."""
    starts = [moment(each.true_from) for each in (one, two) if each.true_from]
    ends = [moment(each.true_until) for each in (one, two) if each.true_until]
    return not starts or not ends or max(starts) < min(ends)


def is_true(entry: Entry, at: datetime) -> bool:
    """What it says is true at this moment, as far as the entry gives a time."""
    started = not entry.true_from or moment(entry.true_from) <= at
    return started and (not entry.true_until or at < moment(entry.true_until))


def fits(labels: Mapping[str, str], context: Mapping[str, str]) -> bool:
    """An entry with these labels is for this place in the work, such as {"stage": "2.3", "role": "reviewer"}.

    A name that only one of the two has says nothing, and neither does one without a value.  Of a name that both have, a
    value stands for everything below it, so what is for stage 2.3 fits 2.3.1, and what is for 2.1 doesn't fit 2.10.
    Commas stand between several values, of which one is enough.  The names and values are those of the project.  Upper
    and lower case are the same in both, so `role` and `Role` are one name with the values of both.
    """
    wanted, given = _values(labels), _values(context)
    return all(
        any(f"{value}.".startswith(f"{each}.") for each in wanted[name] for value in given[name])
        for name in wanted.keys() & given.keys()
    )


def _values(labels: Mapping[str, str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for name, values in labels.items():
        for value in values.split(","):
            if bare := value.strip().casefold():
                found.setdefault(name.strip().casefold(), []).append(bare)
    return found


@functools.cache
def _types(kind: type) -> tuple[tuple[str, Any], ...]:
    return tuple(get_type_hints(kind).items())


def _fits(value: Any, kind: Any) -> bool:
    """The value is what the definition says.  One entry with something else in it could break every search."""
    of, inner = get_origin(kind), get_args(kind)
    if of is UnionType:
        return any(_fits(value, each) for each in inner)
    if of is tuple:
        return isinstance(value, tuple) and all(_fits(each, inner[0]) for each in value)
    if of is Mapping:
        return isinstance(value, Mapping) and all(
            _fits(name, inner[0]) and _fits(each, inner[1]) for name, each in value.items()
        )
    if is_dataclass(kind):
        return isinstance(value, cast(type, kind)) and all(
            _fits(getattr(value, name), each) for name, each in _types(cast(type, kind))
        )
    if kind is float:
        return isinstance(value, int | float) and not isinstance(value, bool)
    return kind is Any or isinstance(value, str if of is Literal else kind)


_SPANS = (("true_from", "true_until", False), ("learned_at", "dropped_at", True))


def _is_current(entry: Entry, event: Confirmation) -> bool:
    """It was made after the last change, by the rule for OKF files: what has no author and no time never changed."""
    try:
        return is_after(event.at, entry.written_at) if entry.written_at else not entry.author.name
    except ValueError:  # which is named already
        return True


def _is_after(entry: Entry, first: str, last: str, *, late_on_a_day: bool) -> bool:
    """The start certainly comes after the end.  An end that is a date may stand for any time of that day."""
    start, end = getattr(entry, first), getattr(entry, last)
    try:
        if not start or not end:
            return False
        rest = timedelta(days=1) if late_on_a_day and "T" not in end else timedelta.resolution
        return moment(start) - moment(end) >= rest
    except ValueError:  # which is named already
        return False


def _time(name: str, value: str | None) -> list[str]:
    if value is None:
        return []
    try:
        moment(value)
    except ValueError as error:
        return [f"{name}: {error}"]
    return []


def texts(value: Any) -> Iterator[str]:
    """Every text in it, also the names of the fields that other tools wrote."""
    if isinstance(value, str):
        yield value
    elif is_dataclass(value):
        for each in fields(value):
            yield from texts(getattr(value, each.name))
    elif isinstance(value, Mapping):
        for name, inner in value.items():
            yield from texts(name)
            yield from texts(inner)
    elif isinstance(value, tuple | list):
        for inner in value:
            yield from texts(inner)
