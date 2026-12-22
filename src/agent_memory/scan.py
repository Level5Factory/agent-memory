"""Finds passwords and keys, so that none is ever written into memory.

It knows the common forms and can miss others.  What was missed can only be purged later, and has to be replaced.
No text takes long, however it is made: a repeat has an upper end, unless nothing that comes after it can fail.  So a
secret of any length is left out to its end.
"""

import re
from collections.abc import Mapping
from typing import Any

_NAME = r"(?i:pass(?:word|wd|phrase)|pwd|secret|(?:api|access|private)[ _-]?key|(?:access|auth|api)[ _-]?token)"
_IS = r"\\?[\"']?\s{0,5}(?:[:=]|=>|\bis\b)\s{0,5}"


def _likely(sign: str) -> str:
    """Such a value counts only with a letter and a digit in it, so that "password: required" is not one."""
    return rf"(?=(?:{sign}){{8}})(?=(?:{sign}){{0,200}}\d)(?=(?:{sign}){{0,200}}[A-Za-z])"


# What starts like a call, a variable or a placeholder is one, unless there is enough before the first of its signs.
_CODE = r"[$<{(\[]|%\(|[A-Za-z_][\w.]{0,100}[(\[]"
_PLAIN_SIGN = r"[^\s\"',;<>${}()\[\]\\]"
_ANY_SIGN = r"(?!\\[bfnrtu\"'])[^\s\"']|\\?[\"'](?=\w)"
_VALUE = rf"(?:{_likely(_PLAIN_SIGN)}|(?!{_CODE}){_likely(_ANY_SIGN)})"
# Once a value counts, all of it is one: up to the quote that ends it, or without quotes up to the next space.
_REST = r"(?:[^\s\"'\\]|\\(?![\"'])|\\?[\"'](?=[^\s\"'\\,;:)\]}]))*"
_WHOLE = "|".join(
    [
        rf"\\\"{_VALUE}(?:\\{{3}}\"|(?!\\\")[^\n])*",
        rf"\\'{_VALUE}(?:\\{{3}}'|(?!\\')[^\n])*",
        rf"\"{_VALUE}(?:\\[^\n]|[^\"\\\n])*",
        rf"'{_VALUE}(?:\\[^\n]|[^'\\\n])*",
        rf"(?![\"'\\]){_VALUE}{_REST}",
    ]
)
# Where a key can start: at the start of a word, or after an escaped line break or another sign, as in JSON in a text.
_START = r"(?:\b|(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4}))"
_FORMS = {
    "a private key": r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)",
    "a GitHub token": rf"{_START}(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{{30,}}",
    "a GitLab token": rf"{_START}glpat-[A-Za-z0-9_-]{{20,}}",
    "an AWS key": rf"{_START}(?:AKIA|ASIA)[A-Z0-9]{{16}}\b",
    "a Google key": rf"{_START}AIza[A-Za-z0-9_-]{{35}}",
    "a Slack token": rf"{_START}xox[a-z]-[A-Za-z0-9-]{{10,}}",
    "an API key": rf"{_START}[prs]k[-_](?=[A-Za-z0-9_-]{{0,200}}\d)[A-Za-z0-9_-]{{20,}}",
    "a signed token": rf"{_START}eyJ[A-Za-z0-9_-]{{8,2000}}\.eyJ[A-Za-z0-9_-]{{8,8000}}\.[A-Za-z0-9_-]*",
    "a password in an address": r"(?<=://)[^\s/:@]{0,200}:[^\s/]{1,500}(?=@)",
    "a login": rf"{_START}(?i:bearer|basic) (?=\S{{0,200}}\d)[A-Za-z0-9+/=._~-]{{16,}}",
    "a password": rf"{_NAME}(?:[\w-]{{0,30}}{_IS}(?:{_WHOLE})|{_IS}\\?[\"']?\d{{6}}{_REST})",
}
_ANY = re.compile("|".join(f"({form})" for form in _FORMS.values()), re.DOTALL)
_NAMED = re.compile(_NAME)
_VALUED = re.compile(f"{_VALUE}.*", re.DOTALL)
# A field with exactly such a name, as in db_password, holds one, unless that is short, one word or a placeholder.
_CERTAIN = re.compile(rf"{_NAME}s?\Z")
_ANY_VALUE = re.compile(r"(?![^\W\d_]+\Z|\$\w+\Z|\$?\{.*\}\Z|<.*>\Z|\[left out: .*\]\Z).{6,}", re.DOTALL)


def found(text: str) -> list[str]:
    """What the text seems to hold, such as "an AWS key", and never the secret itself."""
    return sorted({_kind(each) for each in _ANY.finditer(text)})


def cleaned(value: Any, name: str = "") -> tuple[Any, int]:
    """JSON data without its secrets, and how many were left out.  The name of its field can tell that it is one.

    A tuple becomes a list, as in JSON.  Anything else that JSON doesn't have is a TypeError, because nobody looked into
    it.
    """
    if isinstance(value, int) and _CERTAIN.search(name) and _ANY_VALUE.fullmatch(str(value)):
        return _left_out("a password"), 1
    if isinstance(value, str):
        if (_CERTAIN.search(name) and _ANY_VALUE.fullmatch(value)) or (
            _NAMED.search(name) and _VALUED.fullmatch(value)
        ):
            return _left_out("a password"), 1
        return _ANY.subn(lambda each: _left_out(_kind(each)), value)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        count = 0
        for name, inner in value.items():
            clean, inside = cleaned(inner, name)
            clean_name, in_name = cleaned(name)
            result[clean_name if clean_name not in result else f"{clean_name} {len(result) + 1}"] = clean
            count += inside + in_name
        return result, count
    if isinstance(value, list | tuple):
        pairs = [cleaned(inner, name) for inner in value]
        return [clean for clean, _ in pairs], sum(inside for _, inside in pairs)
    if value is None or isinstance(value, int | float):
        return value, 0
    raise TypeError(f"JSON has no {type(value).__name__}")


def _kind(match: re.Match[str]) -> str:
    return list(_FORMS)[(match.lastindex or 1) - 1]


def _left_out(kind: str) -> str:
    return f"[left out: {kind}]"
