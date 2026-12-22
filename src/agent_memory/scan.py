"""Finds passwords and keys, so that none is ever written into memory.

It knows the common forms and can miss others.  What was missed can only be purged later, and has to be replaced.
Not known in a text, for example, are a password of letters only, one of many words, one that looks like a call, as in
Winter(2026), one with only a space or other words before it, one behind a short option of a command, as in -p, or
behind "PASS: ", as tests print it, one whose name is in another language or in the first row of a table, all but the
first in a list of them, one in a web address that starts like a port behind a name with a dot in it, and one in JSON in
the middle of a sentence.  Nor are cookies known, nor the rest of a private key whose lines stand in fields with
different names.
No text takes long, however it is made: a repeat has an upper end, unless nothing that comes after it can fail, or it
ends where the next one could start.  So a secret of any length is left out to its end.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

_NAME = (
    r"(?i:pass(?:word|wd|phrase|code)|pwd|secret|credential|identified by|securestring"
    r"|(?:api|access|account|private|signing|encryption|master)[ _-]?key|(?:access|auth|api)[ _-]?token)"
)
# Where a key or a name can start: at the start of a word, or after an escaped line break or another sign, as in JSON in
# a text.
_START = r"(?:\b|(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4}))"
# Only pass or pw, as in DB_PASS or smtpPass.  In a text, it needs : or = behind it, and tests print "PASS: name1".
_PASS = (
    rf"(?:(?:{_START}|(?<=_))(?:pass|PASS(?!:)|pw|PW)|(?<=[_-])PASS|(?<=[a-z])(?:Pass|Pw))(?![A-Za-z])"
    r"(?=[\"'\\\]*_`]{0,5}(?::|[ \t]{0,40}(?:=|:\s)))"
)
_BLANK = r"\s|\\[nrt]|(?:\x1b|\\u001b|\\x1b|\\033)\[[\d;]{0,20}m"  # or a change of color in a terminal
_GAP = rf"(?:{_BLANK}){{0,40}}+"
_QUOTE = r"\\?[\"']"
_MARK = r"[*_`~]"  # Markdown, as in **Password:** or `password`
# What says between a name and a value that the one belongs to the other.
_SIGNS = [
    rf",?\s{{0,40}}(?:{_QUOTE})?(?i:value)(?:{_QUOTE})?\s{{0,5}}[:=]",  # "name: DB_PASSWORD, value: ..."
    r":\s{0,5}[A-Za-z_][A-Za-z_.]{0,30}(?: \| None)?\s{0,5}=",  # a type before it, as in "password: str = "
    r"=>|[:=\uff1a\u2192]|(?<!\))(?<!\) )[-~]>(?=\s)|[?!](?==)|%3[ADad]",
    r"(?<=[\w*`] )[-\u2013\u2014](?=\s)",  # a dash in a sentence
    r"\|(?=[^|\n]*\||-?\s{0,3}\n|=)|>(?=-?\s{0,3}\n)|(?<=>)-",  # the next cell in a row of a table, or a block in YAML
    r"(?<![-=\s])>(?!=?\s)|</?[A-Za-z]{1,10} ?/?>",  # tags in XML and HTML
    rf"\((?=\s{{0,5}}{_QUOTE})|\"{{3}}|'{{3}}",  # a call, as in set_password("...")
    r"\b(?:(?:is|was)(?: now)?|(?:must|should|to|will) be|(?:changed|set) to)\b",
]
_SIGN = "|".join(_SIGNS)
# There can be more than one, as in ":=" or "is:".  If a value starts with such a sign itself, the second form finds it.
_IS = (
    rf"(?:{_QUOTE})?+\]?+(?:(?=(?:{_BLANK}|{_MARK}){{0,40}}+(?:{_SIGN}|(?<=\s){_QUOTE}|(?<=\s`)))"
    rf"(?:{_BLANK}|{_MARK}|{_SIGN}){{1,60}}+|{_GAP}(?:[:=]|\bis\b){_GAP})"
)
# "password for the test database: ..." and "password (test): ..."
_OF = r"(?: (?:for|of|on|in|to)(?: [\w.-]{1,30}){1,4}| ?\([^()\n]{1,40}\))"


def _likely(sign: str, least: int = 8) -> str:
    """Such a value counts only with a letter and a digit in it, so that "password: required" is not one."""
    return rf"(?=(?:{sign}){{{least}}})(?=(?:{sign}){{0,100}}\d)(?=(?:{sign}){{0,100}}[^\W\d_])"


# What can stand in the place of a password: ${DB_PASSWORD}, $DB_PASSWORD, {{ db.password }}, %(password)s,
# <your-token-1>, or what this module writes.
_INSTEAD = (
    r"\$\{[A-Za-z_]\w*\}|\$[A-Z_][A-Z0-9_]*|\$?\{\{? ?[A-Za-z_.]+ ?\}?\}|%\(\w+\)s"
    r"|<[A-Za-z]+(?:[ _-](?:[A-Za-z]+|\d{1,2}))*>|\[left out: [A-Za-z ]+\]"
)
_ENDS = r"[)\]}*_`~]*(?=[.,;]*(?:\s|\\?[\"'](?!\w)|\\[nrt]|\Z)|</)"
# In code, that can also be a call or an index, such as environ['DB1'] or $(cat password1), and what is taken from its
# result, as in hash(user1).text.  Or JSON goes on there.
_CALL = r"\((?:[^()\n]|\([^()\n]{0,100}\)){0,200}\)"
_INDEX = r"\[[^\[\]\n]{0,200}\]"
_CODE = (
    rf"(?:\${_CALL}|\$?[A-Za-z_](?:[\w.]|->|::){{0,100}}(?:{_CALL}|{_INDEX}))"
    rf"(?:{_CALL}|{_INDEX}|(?:\.|->|::)[A-Za-z_]{{1,40}}(?!\w)){{0,10}}"
)
_MORE_JSON = r"[{\[](?:\s{0,40}[{\[]){0,20}\s*(?:\\?[\"']|[}\]]|\Z)"
_PLAIN_SIGN = r"[^\s\"',;<>${}()\[\]\\]"
_ANY_SIGN = r"(?!\\[bfnrtu\"'])[^\s\"']|\\?[\"'](?=\w)"
# "private key: ed25519" and "password: sha256" only say of which kind it is, and base64.b64encode(...) is a call.
_KIND = (
    rf"{_MARK}{{0,3}}(?:{_QUOTE})?(?i:sha|md|rsa|aes|ed|argon|oauth|base)-?\d+(?:sum)?{_ENDS}"
    rf"|(?=(?:base|sha|md)\d+\.){_CODE}{_ENDS}"
)
# Once a value counts, all of it is one: up to the quote that ends it, or without quotes up to the next space.
_REST = r"(?:[^\s\"'\\]|\\(?![\"'])|\\?[\"'](?=[^\s\"'\\,;:)\]}]))*"


def _whole(least: int) -> str:
    # A name with a digit in it can still be the start of a password, as in Tr0ub4dor(3).
    other = rf"(?!{_MARK}{{0,3}}(?:{_INSTEAD}|{_CODE}){_ENDS}|{_MORE_JSON}){_likely(_ANY_SIGN, least)}"
    value = rf"(?:{_likely(_PLAIN_SIGN)}|{other})"
    forms = [
        rf"\\\"{value}(?:\\{{3}}\"|(?!\\\")[^\n])*",
        rf"\\'{value}(?:\\{{3}}'|(?!\\')[^\n])*",
        rf"\"{value}(?:\\[^\n]|[^\"\\\n])*",
        rf"'{value}(?:\\[^\n]|[^'\\\n])*",
        rf"(?![\"']|\\[bfnrtu\"']){value}{_REST}",
    ]
    return rf"(?!{_KIND})(?:{'|'.join(forms)})"


# What stands beside the word token alone can also be a number of them, or a page, so it has to look like a key.
_TOKEN = rf"(?!{_CODE}{_ENDS})(?=[\w.+/=~-]{{0,200}}\d)(?=[\w.+/=~-]{{0,200}}[A-Za-z])[\w.+/=~-]{{16}}"
# The same but for a hyphen, so that only one can start in a row of such signs, and it needs no upper end.
_ALONE = _START.replace(r"\b", r"(?<![\w-])")
# In an address, what stands behind a host and its port is no password, even if an @ follows, and a quote only inside.
# Only in a web address is a name with a dot in it a host, because it can be a user's name too.
_PORT = r"(?:localhost|(?:(?<=http://)|(?<=https://))[\w-]+(?:\.[\w-]+)+):\d{1,5}[,;<>)\]}|?#]"
_INNER = r"'(?![\s\"'\\,;:)\]}])"
# A plain word behind it counts only in quotes, because a text can say that "Authorization: Bearer tokens" expire.
_LOGIN = r"(?i:basic|bearer|digest|token) (?!\$|\{|<)"
_LOGIN += r"(?:[^\s\"'\\]{6,}(?=\\?[\"'])|(?![A-Za-z]?[a-z]*(?:[^\w+/=~-]|\Z))[^\s\"'\\]{6,})"
_PRIVATE = r"[A-Z ]{0,30}PRIVATE KEY(?: BLOCK)?-----"
_FORMS = {
    "a private key": rf"-----BEGIN {_PRIVATE}.*?(?:-----END {_PRIVATE}|\Z)",
    "a GitHub token": rf"{_START}(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{{30,}}",
    "a GitLab token": rf"{_START}glpat-[A-Za-z0-9_-]{{20,}}",
    "an AWS key": rf"{_START}(?:AKIA|ASIA)[A-Z0-9]{{16}}\b",
    "a Google key": rf"{_START}AIza[A-Za-z0-9_-]{{35}}",
    "a Slack token": rf"{_START}xox[a-z]-[A-Za-z0-9-]{{10,}}",
    "an API key": rf"{_START}[prs]k[-_](?=[A-Za-z0-9_-]{{0,200}}\d)[A-Za-z0-9_-]{{20,}}",
    "a signed token": rf"(?:{_START}eyJ[\w-]{{8,2000}}|{_ALONE}eyJ[\w-]{{8,}})\.eyJ[\w.-]{{8,}}",
    "a password in an address": rf"(?<=://)(?!{_PORT})[^\s/:\"'\\,;<>()\[\]{{}}|?#]*:(?:[^\s/\"'\\]|{_INNER})+(?=@)"
    r"|(?<=://)(?=[A-Za-z_-]*\d)[\w-]{20,}(?=@)",
    "an access token": rf"{_START}(?:(?:npm|hf|shpat|dop_v1)_[A-Za-z0-9]{{30,}}|pypi-[\w-]{{50,}}|ya29\.[\w-]{{20,}})",
    "a login": rf"{_START}(?i:bearer|basic) (?=\S{{0,200}}\d)[A-Za-z0-9+/=._~-]{{16,}}"
    rf"|(?i:authorization){_IS}(?:{_QUOTE})?{_LOGIN}",
    # Right behind the name, 6 signs are enough.  Behind a longer one, as in password_hint, it takes 8.
    # Behind the option of a command, as in --password, a space is enough.
    "a password": rf"{_NAME}(?:s?{_IS}(?:{_whole(6)}|(?:{_QUOTE})?\d{{6}}{_REST})"
    rf"|(?:[\w.\[\]-]{{1,30}}{_OF}?|{_OF}){_IS}{_whole(8)}|s?{_IS}[A-Za-z0-9+/]{{6,}}={{1,2}}(?![\w=]))"
    rf"|(?<=-){_NAME}\s{{1,5}}+(?!-){_whole(6)}|{_PASS}{_IS}{_whole(6)}",
    "a token": rf"(?:(?i:token){_IS}|(?<=-)(?i:token)\s{{1,5}}+|(?i:token)\s{{1,5}}+(?=[\"'`]?[A-Za-z0-9]{{20}}))"
    rf"{_MARK}{{0,3}}(?:{_QUOTE})?{_TOKEN}{_REST}",
    "a webhook": r"hooks\.slack\.com/services/[\w/]{20,}|discord(?:app)?\.com/api/webhooks/\d+/[\w-]{20,}",
}
# In a list of lines, a private key goes on up to the line with its end.  If none has it, lines such as "MIIE..." and
# "Version: 1" belong to it, or an empty one, also behind blanks, quotes or the signs of a diff.
_KEY_LINE = re.compile(rf"-----(BEGIN|END) {_PRIVATE}")
_LINE = r"[^\w\n]{0,40}+(?:[\w-]{1,30}: [^\n]*|[A-Za-z0-9+/=]*+[^\w\n]{0,40}+)"
_MORE_KEY = re.compile(rf"{_LINE}(?:\n{_LINE})*+\Z")
_OPTION = re.compile(r"-[\w-]+")
_ANY = re.compile("|".join(f"({form})" for form in _FORMS.values()), re.DOTALL)
_NAMED = re.compile(_NAME)
_LOGIN_NAME = re.compile(r"(?i:authorization)\Z")
_LOGIN_VALUE = re.compile(r"(?i:basic|bearer|token) (?!\$|\{|<)\S{6,}\s*|(?i:digest) .{6,}", re.DOTALL)
_TOKEN_NAME = re.compile(r"(?i:tokens?)\Z")
_TOKEN_VALUE = re.compile(rf"{_TOKEN}\S*")
# A field with exactly such a name, as in db_password, holds one, unless that is short, one word or such a placeholder.
_CERTAIN = re.compile(rf"{_NAME}s?\Z")
_ANY_VALUE = re.compile(rf"(?!(?:[^\W\d_]+|{_INSTEAD})\Z).{{6,}}", re.DOTALL)
# A field with a name such as pass or db_pass can also say how much passed, so it holds one only if no space is in it.
_PASS_NAME = re.compile(r"(?:(?<![A-Za-z])(?i:pass|pw)|(?<=[a-z])(?:Pass|Pw))\Z")
_PASS_VALUE = re.compile(rf"(?!(?:[^\W\d_]+|{_INSTEAD})\Z)\S{{6,}}")
# A field with such a word in its name, as in password_hint, holds one if that is likely.
_VALUED = re.compile(rf"(?!(?:{_INSTEAD})\Z)" + _likely(r"\S") + ".*", re.DOTALL)


class _Fields(list[tuple[str, Any]]):
    """An object in JSON.  It can have two fields with the same name, and a dict would drop one of them unseen."""

    def items(self) -> list[tuple[str, Any]]:
        return self


def found(text: str) -> list[str]:
    """What the text seems to hold, such as "an AWS key", and never the secret itself."""
    return sorted({_kind(each) for each in _ANY.finditer(text)})


def cleaned(value: Any, name: str = "") -> tuple[Any, int]:
    """JSON data without its secrets, and how many were left out.  The name of its field can tell that it is one.

    So can the name of what it is in, as in {"api_keys": {"example": "..."}}, also if all that is JSON in a text.
    A tuple becomes a list, as in JSON.  Anything else that JSON doesn't have is a TypeError, because nobody looked
    into it.
    """
    if isinstance(value, int | float) and _CERTAIN.search(name) and abs(value) >= 100_000:
        return _left_out("a password"), 1
    if isinstance(value, str):
        for named, valued in ((_CERTAIN, _ANY_VALUE), (_PASS_NAME, _PASS_VALUE), (_NAMED, _VALUED)):
            if named.search(name) and valued.fullmatch(value):
                return _left_out("a password"), 1
        if _LOGIN_NAME.search(name) and _LOGIN_VALUE.fullmatch(value):
            return _left_out("a login"), 1
        if _TOKEN_NAME.search(name) and _TOKEN_VALUE.fullmatch(value):
            return _left_out("a token"), 1
        value, inside = _json_cleaned(value, name)
        clean, count = _ANY.subn(lambda each: _left_out(_kind(each)), value)
        return clean, inside + count
    if isinstance(value, Mapping | _Fields):
        result: dict[str, Any] = {}
        count, number = 0, 1
        told = ""  # {"name": "DB_PASSWORD", "value": "..."}
        for own, inner in value.items():
            if not isinstance(own, str):
                raise TypeError(f"JSON has no name that is {type(own).__name__}")
            if own.lower() in ("name", "key") and isinstance(inner, str):
                told = max(told, inner, key=_telling)
        for own, inner in value.items():
            clean, inside = cleaned(inner, max(own, name, told if own.lower() == "value" else "", key=_telling))
            clean_name, in_name = cleaned(own)
            free = clean_name
            while free in result:  # the names of two fields can become the same, and neither may be lost
                number += 1
                free = f"{clean_name} {number}"
            result[free] = clean
            count += inside + in_name
        return result, count
    if isinstance(value, list | tuple):
        return _list_cleaned(value, name)
    if value is None or isinstance(value, int | float):
        return value, 0
    raise TypeError(f"JSON has no {type(value).__name__}")


def _list_cleaned(value: list[Any] | tuple[Any, ...], name: str) -> tuple[list[Any], int]:
    """A list can be the lines of a text, with a private key in more than one of them, or the words of a command."""
    result: list[Any] = []
    lines = [list(_KEY_LINE.finditer(inner)) if isinstance(inner, str) else [] for inner in value]
    last_end = max((at for at, marks in enumerate(lines) if any(mark[1] == "END" for mark in marks)), default=-1)
    count, in_key, option = 0, False, ""
    for at, inner in enumerate(value):
        is_text = isinstance(inner, str)
        if in_key and is_text and (at <= last_end or _MORE_KEY.match(inner)):
            end = next((mark.end() for mark in lines[at] if mark[1] == "END"), len(inner))
            clean, inside = cleaned(inner[end:], name)
            clean = _left_out("a private key") + clean
        else:
            in_key = in_key and not is_text
            clean, inside = cleaned(
                inner, name if is_text and inner.startswith("-") else max(name, option, key=_telling)
            )
        if lines[at]:
            in_key = lines[at][-1][1] == "BEGIN"
        option = inner if is_text and _OPTION.fullmatch(inner) else ""
        result.append(clean)
        count += inside
    return result, count


def _json_cleaned(text: str, name: str) -> tuple[str, int]:
    """A text that is an object or a list in JSON, as many tools answer, is written anew if it held a secret."""
    if not text.lstrip().startswith(("{", "[")):
        return text, 0
    try:
        clean, count = cleaned(json.loads(text, object_pairs_hook=_Fields), name)
    except (ValueError, RecursionError):
        return text, 0
    escaped = text.isascii() or "\\ud" in text.lower()  # half a character fits in no file unless it stays escaped
    return (json.dumps(clean, ensure_ascii=escaped), count) if count else (text, 0)


def _telling(name: str) -> list[bool]:
    """How surely the name of a field tells that a password is in it, or at least a token."""
    return [bool(known.search(name)) for known in (_CERTAIN, _PASS_NAME, _NAMED, _TOKEN_NAME)]


def _kind(match: re.Match[str]) -> str:
    return list(_FORMS)[(match.lastindex or 1) - 1]


def _left_out(kind: str) -> str:
    return f"[left out: {kind}]"
