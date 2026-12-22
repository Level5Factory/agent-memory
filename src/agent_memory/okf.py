"""Files in the Open Knowledge Format (OKF) 0.3: Markdown with a few fields at the top.

The fields are YAML.  Every value is written as JSON, which is valid YAML, so any YAML parser reads these files.
What is read here is that, and the plain words and dates that a person would type.  Any other line is an error that
names it, because guessing what it means would put a wrong memory in the place of a right one.
"""

import json
import re
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime
from typing import Any

VERSION = "0.3"
STATUSES = ("draft", "stable", "deprecated")

_FENCE = "---\n"
_NAME = re.compile(r"[A-Za-z_][\w.-]*")
_LINE = re.compile(rf"({_NAME.pattern}): +(.*\S) *")
_PLAIN = re.compile(r"[A-Za-z/]([\w /.()-]*[\w/.()-])?", re.ASCII)
_NOT_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}  # YAML versions disagree about these
_MOMENT = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d))?", re.ASCII)
# JSON allows these in a string as they are, but YAML takes some for the end of a line and forbids the others.
_ESCAPED = re.compile("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")


class NotRead(ValueError):
    """The text is no OKF entry that can be read here."""


def moment(text: str) -> datetime:
    """The time that a date, or a date and time with its offset, stands for.  A date is the start of that day in UTC."""
    if not _MOMENT.fullmatch(text):
        raise ValueError(f"{text!r} is neither a date nor a date and time with an offset")
    if "T" in text:
        return datetime.fromisoformat(text)
    day = date.fromisoformat(text)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def write(fields: Mapping[str, Any], body: str) -> str:
    """The text of an entry.  A name that could not be read again is a ValueError."""
    for name in fields:
        if not _NAME.fullmatch(name):
            raise ValueError(f"{name!r} can't be the name of a field")
    lines = [f"{name}: {_json(value)}\n" for name, value in fields.items()]
    return _FENCE + "".join(lines) + _FENCE + "\n" + body


def read(text: str) -> tuple[dict[str, Any], str]:
    """The fields and the body of an entry."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")  # what editors and Git on Windows may add
    if not text.startswith(_FENCE):
        raise NotRead("line 1: the fields have to start with ---")
    top, end, body = text[len(_FENCE) :].partition("\n" + _FENCE)
    if not end:
        raise NotRead("the line --- that ends the fields is missing")
    fields: dict[str, Any] = {}
    for number, line in enumerate(top.split("\n"), 2):
        if not line.strip():
            continue
        found = _LINE.fullmatch(line)
        if not found:
            raise NotRead(f"line {number}: this is not a name, a colon and a value")
        name, value = found.groups()
        if name in fields:
            raise NotRead(f"line {number}: {name} is there twice")
        fields[name] = _value(value, number)
    return fields, body.removeprefix("\n")


def problems(fields: Mapping[str, Any], files: Collection[str] | None = None) -> list[str]:
    """What breaks a rule of the specification.  With the paths of a folder's files, its links are checked too."""
    found = []
    if not isinstance(fields.get("type"), str) or not fields["type"].strip():
        found.append("type is missing")
    if "generated" in fields:
        found += _signed("generated", fields["generated"], needs_time=False)
    for event in confirmations(fields):
        found += _signed("verified", event, needs_time=True)
    sources = fields.get("sources", [])
    for source in sources if isinstance(sources, list) else [sources]:
        if not isinstance(source, dict) or not isinstance(source.get("resource"), str) or not source["resource"]:
            found.append("a source has no resource")
        elif files is not None and _is_away(source["resource"], files):
            found.append(f"the source {source['resource']} is not there")
    if "stale_after" in fields and not _is_moment(fields["stale_after"]):
        found.append("stale_after is no time")
    if fields.get("status", "stable") not in STATUSES:
        found.append(f"status is none of {', '.join(STATUSES)}")
    if "superseded_by" in fields:
        if fields.get("status") != "deprecated":
            found.append("superseded_by needs the status deprecated")
        if not isinstance(fields["superseded_by"], str):
            found.append("superseded_by is no path")
        elif files is not None and _is_away(fields["superseded_by"], files):
            found.append(f"the replacement {fields['superseded_by']} is not there")
    return found


def confirmations(fields: Mapping[str, Any]) -> list[Any]:
    """The events under verified, which may also hold a single one."""
    events = fields.get("verified", [])
    return events if isinstance(events, list) else [events]


def current(fields: Mapping[str, Any]) -> list[str]:
    """Who confirmed the entry as it stands.  A confirmation counts only if nothing was changed after it."""
    if problems(fields):
        return []
    changed = fields.get("generated", {}).get("at")
    return [event["by"] for event in confirmations(fields) if not changed or moment(event["at"]) >= moment(changed)]


def tier(fields: Mapping[str, Any]) -> str:
    """How far other tools will trust the entry."""
    by = current(fields)
    if any(name.startswith("human:") for name in by):
        return "human-reviewed"
    return "machine-confirmed" if by else "unverified"


def _is_away(link: str, files: Collection[str]) -> bool:
    """It leads to a file of the folder, or to a place in one, and that file is not there."""
    return link.startswith("/") and link.partition("#")[0] not in files


def _json(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    return _ESCAPED.sub(lambda found: f"\\u{ord(found[0]):04x}", text)


def _value(text: str, number: int) -> Any:
    if _MOMENT.fullmatch(text) or (_PLAIN.fullmatch(text) and text.lower() not in _NOT_WORDS):
        return text
    try:
        return json.loads(text, object_pairs_hook=_once, parse_constant=_no_number)
    except (ValueError, RecursionError):
        raise NotRead(f"line {number}: put this value in double quotes, or write it as JSON") from None


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({name for name, _ in pairs}) < len(pairs):
        raise ValueError("a name is there twice")
    return dict(pairs)


def _no_number(text: str) -> Any:
    raise ValueError(f"{text} is not JSON")


def _is_moment(value: object) -> bool:
    try:
        return isinstance(value, str) and bool(moment(value))
    except ValueError:
        return False


def _signed(name: str, event: object, *, needs_time: bool) -> list[str]:
    if not isinstance(event, dict) or not isinstance(event.get("by"), str) or not event["by"]:
        return [f"{name} doesn't say by whom"]
    if ("at" in event or needs_time) and not _is_moment(event.get("at")):
        return [f"{name} doesn't say when"]
    return []
