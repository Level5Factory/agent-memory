"""Files in the Open Knowledge Format (OKF) 0.3: Markdown with a few fields at the top.

The fields are YAML.  Every value is written as JSON, which is valid YAML, so any YAML parser reads these files.
What is read here is that, and the plain words and dates that a person would type.  Any other line is an error that
names it, because guessing what it means would put a wrong memory in the place of a right one.
"""

import json
import re
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import unquote

VERSION = "0.3"
STATUSES = ("draft", "stable", "deprecated")

_FENCE = "---\n"
_LONGEST = 1000  # signs in a name: YAML allows 1024, with the quotes
_NAME = re.compile(rf"[A-Za-z_][\w.-]{{0,{_LONGEST - 1}}}")
_LINE = re.compile(rf"({_NAME.pattern}): +(\S.*)")
_PLAIN = re.compile(r"[A-Za-z/]([\w /.()-]*[\w/.()-])?", re.ASCII)
_NOT_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}  # YAML versions disagree about these
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:(?=\S)")  # "Interview: all of team X" is none
_MOMENT = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d))?", re.ASCII)
# JSON allows these in a string as they are, but YAML takes some for the end of a line and forbids the others.
_ESCAPED = re.compile("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")


class NotRead(ValueError):
    """The text is no OKF entry that can be read here."""


def moment(text: str) -> datetime:
    """The time in UTC that a date, or a date and time with its offset, stands for.  A date is the start of that day."""
    if not _MOMENT.fullmatch(text):
        raise ValueError(f"{text!r} is neither a date nor a date and time with an offset")
    if "T" in text:
        try:
            return datetime.fromisoformat(text).astimezone(UTC)
        except OverflowError:
            raise ValueError(f"{text!r} is not in the calendar in UTC") from None
    day = date.fromisoformat(text)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def write(fields: Mapping[str, Any], body: str) -> str:
    """The text of an entry.  What would not come back from `read` just as it was is a ValueError."""
    try:
        text = "".join([_FENCE, *(f"{name}: {_json(value)}\n" for name, value in fields.items()), _FENCE, "\n", body])
        text.encode()  # half a character, which Python allows, fits in no file
        same = read(text) == (fields, body)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"this can't be written: {error}") from error
    if not same:
        raise ValueError("this would come back changed: it holds a tuple, a line end of Windows, or a name with one")
    return text


def read(text: str) -> tuple[dict[str, Any], str]:
    """The fields and the body of an entry, with the ends of the lines as on Linux."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")  # what editors and Git on Windows may add
    if not text.startswith(_FENCE):
        raise NotRead("line 1: the fields have to start with ---")
    top, end, body = text[len(_FENCE) :].partition("\n" + _FENCE)
    if not end and top.endswith("\n---"):  # editors may leave out the end of the last line
        top, end = top.removesuffix("\n---"), _FENCE
    if not end:
        raise NotRead("the line --- that ends the fields is missing")
    fields: dict[str, Any] = {}
    for number, line in enumerate(top.split("\n"), 2):
        if not line.strip():
            continue
        found = _LINE.fullmatch(line.rstrip(" "))
        if not found:
            raise NotRead(f"line {number}: this is not a name, a colon and a value")
        name, value = found.groups()
        if name.lower() in _NOT_WORDS:
            raise NotRead(f"line {number}: {name} is no name to every YAML parser")
        if name in fields:
            raise NotRead(f"line {number}: {name} is there twice")
        fields[name] = _value(value, number)
    if not fields:
        raise NotRead("there are no fields between the lines ---")
    return fields, body.removeprefix("\n")


def problems(fields: Mapping[str, Any], files: Collection[str] | None = None) -> list[str]:
    """What breaks a rule of the specification.

    With the paths of all files of a folder from its top, such as /notes/a.md, it also looks for the files to which
    `sources` and `superseded_by` lead, as `file_of` reads these links.  It looks neither for a place in a file, after
    the sign #, nor for links in the text.
    """
    fields = given(fields)
    found = []
    if not _says(fields.get("type")):
        found.append("type is missing")
    if "generated" in fields:
        found += _signed("generated", fields["generated"], needs_time=False)
    for event in listed(fields, "verified"):
        found += _signed("verified", event, needs_time=True)
    for source in listed(fields, "sources"):
        if not isinstance(source, dict) or not _says(source.get("resource")):
            found.append("a source has no resource")
        elif files is not None and not is_scope(source["resource"]):
            found += _link("source", source["resource"], files)
    if "stale_after" in fields and not _is_moment(fields["stale_after"]):
        found.append("stale_after is no time")
    if fields.get("status", "stable") not in STATUSES:
        found.append(f"status is none of {', '.join(STATUSES)}")
    if "superseded_by" in fields:
        if fields.get("status") != "deprecated":
            found.append("superseded_by needs the status deprecated")
        if not isinstance(fields["superseded_by"], str):
            found.append("superseded_by is no path")
        elif files is not None:
            found += _link("replacement", fields["superseded_by"], files)
    return found


def given(fields: Mapping[str, Any]) -> dict[str, Any]:
    """The fields that say something.  To the specification, one that is null or empty is the same as none."""
    return {name: value for name, value in fields.items() if value not in (None, "", [])}


def listed(fields: Mapping[str, Any], name: str) -> list[Any]:
    """What a field lists.  To the specification, a single item is the same as a list of one."""
    value = given(fields).get(name, [])
    return value if isinstance(value, list) else [value]


def current(fields: Mapping[str, Any]) -> list[str]:
    """Who confirmed the entry as it stands.  A confirmation counts only if it certainly came after the last change.

    The specification takes a date for the start of its day, and so it would count one from the morning for a change
    that was made in the afternoon.  Here such a change lasts until the day is over.
    """
    if problems(fields):
        return []
    events = listed(fields, "verified")
    if "generated" in given(fields):
        changed = fields["generated"].get("at")
        events = [event for event in events if changed and is_after(event["at"], changed)]
    return [event["by"] for event in events]


def is_after(confirmed: str, changed: str) -> bool:
    """A confirmation certainly came after a change, or at the same moment."""
    return moment(confirmed) - moment(changed) >= timedelta(days=0 if "T" in changed else 1)


def tier(fields: Mapping[str, Any]) -> str:
    """How far the entry can be trusted, in the words of the specification."""
    by = current(fields)
    if any(name.startswith("human:") and name.removeprefix("human:").strip() for name in by):
        return "human-reviewed"
    return "machine-confirmed" if by else "unverified"


def is_address(link: str) -> bool:
    """It leads out of the folder, such as https://example.com."""
    return bool(_ADDRESS.match(link))


def is_scope(source: str) -> bool:
    """It is no link, but says in words where something comes from, such as "all queries in project X".

    The specification doesn't say how to tell.  A link can't hold a space, which has to be written %20, so words do.
    But what looks like the path of a file or a folder is one, or nobody would see that it leads to an entry.
    """
    path = re.split("[?#]", source, maxsplit=1)[0]
    is_path = not path or source.startswith(("/", "./", "../")) or path.endswith((".md", ".jsonl", "/"))
    return not is_path and not is_address(source) and len(source.split()) > 1


def file_of(link: str) -> str:
    """The path of the file that a link leads to: what stands before a ? or #, with a space for %20 and so on.

    It is a ValueError if that is no text in UTF-8, such as %ff, because nobody can say which file is meant.
    """
    try:
        return unquote(re.split("[?#]", link, maxsplit=1)[0], errors="strict")
    except UnicodeDecodeError:
        raise ValueError(f"the link {link} is not in UTF-8") from None


def _link(what: str, link: str, files: Collection[str]) -> list[str]:
    """What is wrong with a link: that its file is not there, or was not looked for.  An address is always right."""
    if is_address(link):
        return []
    if not link.startswith("/"):
        return [f"the {what} {link} was not looked for, because it doesn't start at the top with /"]
    try:
        path = file_of(link)
    except ValueError as error:
        return [str(error)]
    if what == "source" and path.endswith("/"):  # what replaced an entry is a file, never a folder
        is_there = any(file.startswith(path) for file in files)
    else:
        is_there = path in files
    return [] if is_there else [f"the {what} {link} is not there"]


def _json(value: Any, depth: int = 0) -> str:
    """The value as JSON that every version of YAML can read."""
    if depth > 100:
        raise ValueError("a value nests more than 100 deep, which is too much for some YAML parsers")
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_key(name)}: {_json(each, depth + 1)}" for name, each in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_json(each, depth + 1) for each in value) + "]"
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if isinstance(value, float) and "." not in text:  # Python writes 1e-05, which older versions take for a text
        text = text.replace("e", ".0e")
    return _ESCAPED.sub(lambda found: f"\\u{ord(found[0]):04x}", text)


def _key(name: Any) -> str:
    text = _json(name)
    if not isinstance(name, str) or len(text) > _LONGEST:
        raise ValueError(f"a name is no text, or takes more than {_LONGEST} signs, which YAML doesn't allow")
    return text


def _value(text: str, number: int) -> Any:
    if _MOMENT.fullmatch(text) or (_PLAIN.fullmatch(text) and text.lower() not in _NOT_WORDS):
        return text
    try:
        value = json.loads(text, object_pairs_hook=_once)
        _json(value).encode()  # it can be written again
        return value
    except (ValueError, RecursionError):
        raise NotRead(f"line {number}: put this value in double quotes, or write it as JSON") from None


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({name for name, _ in pairs}) < len(pairs):
        raise ValueError("a name is there twice")
    return dict(pairs)


def _says(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_moment(value: object) -> bool:
    try:
        return isinstance(value, str) and bool(moment(value))
    except ValueError:
        return False


def _signed(name: str, event: object, *, needs_time: bool) -> list[str]:
    if not isinstance(event, dict) or not _says(event.get("by")):
        return [f"{name} doesn't say by whom"]
    if ("at" in given(event) or needs_time) and not _is_moment(event.get("at")):
        return [f"{name} doesn't say when"]
    return []
