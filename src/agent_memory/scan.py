"""Finds passwords and keys, so that none is ever written into memory.

It knows the common forms and can miss others.  What was missed can only be purged later, and has to be replaced.
Every repeat has an upper end, so that no text, however it is made, takes long.
"""

import re
from collections.abc import Mapping
from typing import Any

_NAME = r"(?i:pass(?:word|wd|phrase)|pwd|secret|(?:api|access|private)[ _-]?key|(?:access|auth|api)[ _-]?token)"
# A value counts only with a letter and a digit in it, so that "password: required" is not one.
_SIGN = r"[^\s\"',;<>${}()\[\]\\]"
_VALUE = rf"(?={_SIGN}{{0,200}}\d)(?={_SIGN}{{0,200}}[A-Za-z]){_SIGN}{{8,500}}"
_FORMS = {
    "a private key": r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)",
    "a GitHub token": r"\b(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{30,300}",
    "a GitLab token": r"\bglpat-[A-Za-z0-9_-]{20,300}",
    "an AWS key": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "a Google key": r"\bAIza[A-Za-z0-9_-]{35}",
    "a Slack token": r"\bxox[a-z]-[A-Za-z0-9-]{10,300}",
    "an API key": r"\b[prs]k[-_](?=[A-Za-z0-9_-]{0,200}\d)[A-Za-z0-9_-]{20,500}",
    "a signed token": r"\beyJ[A-Za-z0-9_-]{8,2000}\.eyJ[A-Za-z0-9_-]{8,8000}\.[A-Za-z0-9_-]{0,2000}",
    "a password in an address": r"(?<=://)[^\s/:@]{1,200}:[^\s/@]{1,500}(?=@)",
    "a login": r"\b(?i:bearer|basic) (?=\S{0,200}\d)[A-Za-z0-9+/=._~-]{16,4000}",
    "a password": rf"{_NAME}[\w-]{{0,30}}\\?[\"']?\s{{0,5}}(?:[:=]|=>|\bis\b)\s{{0,5}}\\?[\"']?{_VALUE}",
}
_ANY = re.compile("|".join(f"({form})" for form in _FORMS.values()), re.DOTALL)
_NAMED = re.compile(_NAME)
_VALUED = re.compile(_VALUE)


def found(text: str) -> list[str]:
    """What the text seems to hold, such as "an AWS key", and never the secret itself."""
    return sorted({_kind(each) for each in _ANY.finditer(text)})


def cleaned(value: Any) -> tuple[Any, int]:
    """JSON data without its secrets, and how many were left out."""
    if isinstance(value, str):
        return _ANY.subn(lambda each: _left_out(_kind(each)), value)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        count = 0
        for name, inner in value.items():
            if isinstance(inner, str) and _NAMED.search(name) and _VALUED.fullmatch(inner):
                clean, inside = _left_out("a password"), 1
            else:
                clean, inside = cleaned(inner)
            clean_name, in_name = cleaned(name)
            result[clean_name] = clean
            count += inside + in_name
        return result, count
    if isinstance(value, list):
        pairs = [cleaned(inner) for inner in value]
        return [clean for clean, _ in pairs], sum(inside for _, inside in pairs)
    return value, 0


def _kind(match: re.Match[str]) -> str:
    return list(_FORMS)[(match.lastindex or 1) - 1]


def _left_out(kind: str) -> str:
    return f"[left out: {kind}]"
