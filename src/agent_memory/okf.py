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
_LONGEST = 1000  # signs in a name: YAML allows 1024, with the quotes
_NAME = re.compile(rf"[A-Za-z_][\w.-]{{0,{_LONGEST - 1}}}")
_LINE = re.compile(rf"({_NAME.pattern}): +(\S.*)")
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
