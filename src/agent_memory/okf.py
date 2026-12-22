"""Files in the Open Knowledge Format (OKF) 0.3: Markdown with a few fields at the top.

The fields are YAML.  Every value is written as JSON, which is valid YAML, so any YAML parser reads these files.
What is read here is that, and the plain words and dates that a person would type.  Any other line is an error that
names it, because guessing what it means would put a wrong memory in the place of a right one.
"""

import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any

VERSION = "0.3"

_FENCE = "---\n"
_NAME = re.compile(r"[A-Za-z_][\w.-]*")
_LINE = re.compile(rf"({_NAME.pattern}): +(\S.*)")
_PLAIN = re.compile(r"[A-Za-z/]([\w /.()-]*[\w/.()-])?", re.ASCII)
_NOT_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}  # YAML versions disagree about these
_MOMENT = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d))?", re.ASCII)
# JSON allows these in a string as they are, but YAML takes some for the end of a line and forbids the others.
_ESCAPED = re.compile("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")
# Python writes 1e-05, but for older versions of YAML a number like that needs a dot.  Text in quotes stays as it is.
_FLOAT = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|\d+\.\d+|(\d+)(?=e)')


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
    """The text of an entry.  What would not come back from `read` just as it was is a ValueError."""
    try:
        text = "".join([_FENCE, *(f"{name}: {_json(value)}\n" for name, value in fields.items()), _FENCE, "\n", body])
        text.encode()  # half a character, which Python allows, fits in no file
        same = read(text) == (fields, body)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"this can't be written: {error}") from error
    if not same:
        raise ValueError("this would come back changed: a name that is no text, a tuple, or a line end of Windows")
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


def _json(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    text = _ESCAPED.sub(lambda found: f"\\u{ord(found[0]):04x}", text)
    return _FLOAT.sub(lambda found: found[0] + ".0" * bool(found[1]), text)


def _value(text: str, number: int) -> Any:
    if _MOMENT.fullmatch(text) or (_PLAIN.fullmatch(text) and text.lower() not in _NOT_WORDS):
        return text
    try:
        value = json.loads(text, object_pairs_hook=_once)
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()  # it can be written again
        return value
    except (ValueError, RecursionError):
        raise NotRead(f"line {number}: put this value in double quotes, or write it as JSON") from None


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({name for name, _ in pairs}) < len(pairs):
        raise ValueError("a name is there twice")
    return dict(pairs)
