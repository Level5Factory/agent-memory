"""Finds passwords and keys, so that none is ever written into memory.

It knows the common forms and can miss others.  What was missed can only be purged later, and has to be replaced.
Not known in a text, for example, are a password of letters only, one of many words, one that looks like a call, a
variable or another setting, as in Winter(2026), $password1 or ;a=b2c3d4, one with only a space, other words or the
name of a call before it, as in getenv("X", "..."), one behind a short option of a command, as in -p, or behind
"PASS: ", as tests print it, one whose name is in another language, in the first row of a table or only the item
before it in a list, all but the first in a list of them, one in a web address that starts like a port behind a name
with a dot in it, one with a slash or a quote as it is in any address, and one in JSON behind other words.  Nor are
cookies known, nor the rest of a private key whose lines stand in fields with different names.
No text takes long, however it is made: a repeat has an upper end, unless nothing that comes after it can fail, or it
ends where the next one could start.  So a secret of any length is left out to its end.
"""

import functools
import json
import re
from collections.abc import Mapping
from typing import Any

# PWD in a shell is no password, but the folder that it is in.
_NAME = (
    r"(?i:pass(?:word|wd|phrase|code)|(?!(?-i:(?<![A-Za-z_])PWD|(?<=\bOLD)PWD)[\"']?[=:] ?[\"']?[/~])pwd"
    r"|secret|credential|identified by|securestring"
    r"|(?:api|access|account|private|signing|encryption|master)[ _-]?key|(?:access|auth|api)[ _-]?token)"
)
# Where a key or a name can start: at the start of a word, or after an escaped line break or another sign, as in JSON in
# a text.
_START = r"(?:\b|(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4}))"
# Only pass or pw, as in DB_PASS or smtpPass.  In a text, it needs : or = behind it, and tests print "PASS: name1".
_PASS = (
    rf"(?:(?:{_START}|(?<=_))(?:[Pp]ass|PASS(?!:)|[Pp]w|PW)|(?<=[_-])PASS|(?<=[a-z])(?:Pass|Pw))(?![A-Za-z])"
    r"(?=[\"'\\\]*_`]{0,5}(?::|[ \t]{0,40}(?:=|:\s)))"
)
_BLANK = r"\s|\\[nrt]|(?:\x1b|\\u001b|\\x1b|\\033)\[[\d;]{0,20}m"  # or a change of color in a terminal
_GAP = rf"(?:{_BLANK}){{0,40}}+"
_QUOTE = r"\\?[\"']"
_MARK = r"[*_`~]"  # Markdown, as in **Password:** or `password`
# Where a tag ends, but not one such as </password>.
_TAG_END = ">" + "".join(rf"(?<!</[\w.:-]{{{size}}}>)" for size in range(3, 40))
# What says between a name and a value that the one belongs to the other.
_SIGNS = [
    rf",?\s{{0,40}}(?:{_QUOTE})?(?i:value)(?:{_QUOTE})?\s{{0,5}}[:=]",  # "name: DB_PASSWORD, value: ..."
    r":[ \t]{0,5}[A-Za-z_][A-Za-z_.]{0,30}(?: \| None)?\s{0,5}=",  # a type before it, as in "password: str = "
    r"=>|[:=\uff1a\u2192]|(?<!\))(?<!\) )[-~]>(?=\s)|[?!](?==)|%3[ADad]",
    r"(?<=[\w*`] )[-\u2013\u2014](?=\s)",  # a dash in a sentence
    r"\|(?=[ \t]{0,40}+[^|\s][^|\n]*\||-?\s{0,3}\n|=)",  # the next cell in a row of a table, or a block in YAML
    rf"{_TAG_END}(?=-?\s{{0,3}}\n)|(?<=>)-",
    rf"(?<![-=\s]){_TAG_END}(?!=?\s)|<(?:[A-Za-z]{{1,10}} ?/?|/(?!{_NAME})[A-Za-z]{{1,10}})>",  # tags in XML and HTML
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


# A word in a name has digits in one place at most, as in sha256 or b64encode, so Tr0ub4dor is none.
_WORD = r"(?:[A-Za-z]++(?:\d++[A-Za-z]*+)?|\d++[A-Za-z]*+)(?![A-Za-z\d])"
_CALLED = rf"\$?+(?=[A-Za-z_])(?:{_WORD}|_|\.|->|::){{1,60}}+"
# What can stand in the place of a password: ${DB_PASSWORD}, $DB_PASSWORD, $password1, {{ db.password }}, %(password)s,
# <your-token-1>, or what this module writes.
_INSTEAD = (
    r"\$\{[A-Za-z_]\w*(?::?-|:?\?[A-Za-z ]*)?\}|\$[A-Z_][A-Z0-9_]*"
    r"|\$[a-z_]{0,40}?(?i:pass|secret|token|key|pwd)[a-z_]{0,40}\d{0,2}(?!\w)"
    rf"|[$#]?\{{\{{? ?{_CALLED} ?\}}?\}}|%\(\w+\)s"
    r"|<[A-Za-z]+(?:[ _-](?:[A-Za-z]+|\d{1,2}))*>|\[left out: [A-Za-z ]+\]"
)
# Without quotes, that can also be code: a call or an index, such as environ['DB1'] or $(cat password1), what is taken
# from its result, as in hash(user1).text, or a name such as env.DB1.
_CALL = r"\((?:[^()\n]|\((?:[^()\n]|\([^()\n]{0,100}+\)){0,100}+\)){0,200}+\)"
_CALL += r"|[(\[](?:[^\n]{0,200}[,(\[{])?[ \t]{0,20}+(?=\n|\\n|\Z)"  # or one that goes on in the next line
_INDEX = r"\[[^\[\]\n]{0,200}+\]"
_CODE = (
    rf"[-!&@+(\[{{]{{0,3}}+(?:\$(?:{_CALL})|{_CALLED}(?:{_CALL}|{_INDEX})"
    r"|(?:[A-Za-z_]\w{0,40}\.){0,5}(?:env|secrets|vars|settings|config|self|this|args|options)\.[A-Za-z_]\w{0,60}+)"
    rf"(?:{_CALL}|{_INDEX}|[)\]}}]|(?:\.|->|::){_CALLED}|[-+*/%|&<>=!?:,;#]{{1,3}}+(?:{_CALLED}|\d{{1,3}}+(?!\w)|(?=[\s\"']))){{0,20}}+"
)
# Both end where the value ends, or where another name begins, as in "password=$DB_PASS&user=bob".  What goes on in any
# other way is a password.
_ENDS = (
    rf"(?:[)\]}}*_`~]|[-:/@.]?(?:{_INSTEAD})){{0,8}}+"
    r"(?=[.,;:]*(?:\s|\\?[\"'](?!\w)|\\[nrt]|\Z)|</|[,;&|][A-Za-z_]\w{0,40}[=:])"
)
_CODE_ENDS = rf"(?:{_ENDS}|(?<=[-+*/%|&<>=!?:,;#])(?=[\"']))"  # or where a text follows, as in get(1)+"..."
# Or the value is empty, and the next setting follows, on the same line or on another one, or a [section].
_NEW_LINE = "|".join(rf"(?<={end}{' ' * blanks})" for end in (r"\n", r"\\n") for blanks in range(9))
_NEXT = (
    rf"(?:[,;&|] ?|{_NEW_LINE}|(?<=\n\t))"
    rf"(?:(?:{_WORD}|[_.-]){{1,60}}+ ?(?:=(?![=\s])|:[ \t])|\[(?:{_WORD}|[ _.-]){{1,60}}+\](?:\s|\Z))"
)
_MORE_JSON = r"[{\[](?:\s{0,40}[{\[]){0,20}\s*(?:\\?[\"']|[}\]]|\Z)"
_ANY_SIGN = r"(?!\\[bfnrtu\"']|</[A-Za-z])[^\s\"']|\\?[\"'](?=\w)"
# "private key: ed25519", "password: sha256" and "password: Uint8Array" only say of which kind it is, and a time when.
_TIME = r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,9})?)?(?:Z|[+-]\d\d:?\d\d)?)?"
_KIND = (
    rf"{_MARK}{{0,3}}(?:{_QUOTE})?(?:(?i:sha|md|rsa|aes|ed|argon|oauth|base)-?\d+(?:sum)?"
    rf"|(?:[Uu]?[Ii]nt|[Ff]loat)\d{{1,3}}(?:Array)?|(?:ed25519\.)?Ed25519[A-Z][A-Za-z]{{1,20}}|{_TIME}){_ENDS}"
)
# Once a value counts, all of it is one: up to the quote that ends it, or without quotes up to the next space or tag.
_REST = r"(?:[^\s\"'\\<]|<(?!/[A-Za-z])|\\(?![\"'])|\\?[\"'](?=[^\s\"'\\,;:)\]}]))*+"


def _whole(least: int) -> str:
    start = rf"(?!{_MARK}{{0,3}}(?:(?:{_INSTEAD}){_ENDS}|{_CODE}{_CODE_ENDS})|{_MORE_JSON})"
    likely = _likely(_ANY_SIGN, least)
    value = rf"(?!(?:{_INSTEAD}|\$(?:{_CALL})){_ENDS}|{_MORE_JSON}){likely}"  # what is in quotes is no code
    forms = [  # in quotes, a quote can stand twice for one, as in SQL
        rf"\\\"{value}(?:\\{{3}}\"|\\\"\\\"|(?!\\\")[^\n])*+",
        rf"\\'{value}(?:\\{{3}}'|\\'\\'|(?!\\')[^\n])*+",
        rf"\"{value}(?:\\[^\n]|\"\"|[^\"\\\n])*+",
        rf"'{value}(?:\\[^\n]|''|[^'\\\n])*+",
        rf"(?![\"']|\\[bfnrtu\"']|{_NEXT}){start}{likely}{_REST}",
    ]
    return rf"(?!{_KIND})(?:{'|'.join(forms)})"


# What stands beside the word token alone can also be a number of them, or a page, so it has to look like a key.
_TOKEN = rf"(?!{_CODE}{_CODE_ENDS})(?=[\w.+/=~-]{{0,200}}\d)(?=[\w.+/=~-]{{0,200}}[A-Za-z])[\w.+/=~-]{{16}}"
# The same but for a hyphen, so that only one can start in a row of such signs, and it needs no upper end.
_ALONE = _START.replace(r"\b", r"(?<![\w-])")
# In an address, what stands behind a host and its port is no password, even if an @ follows, and a quote only inside.
# Only in a web address is a name with a dot in it a host, because it can be a user's name too.
_PORT = r"(?:localhost|(?:(?<=http://)|(?<=https://))[\w-]+(?:\.[\w-]+)+):\d{1,5}[,;<>)\]}|?#]"
_HOLE = rf"(?:{_INSTEAD}|%s|(?i:pass|password|secret|token)|[*.xX]+)"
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
    "a password in an address": rf"(?<=://)(?!{_PORT})[^\s/:\"'\\,;<>()\[\]{{}}|?#]*:(?!{_HOLE}@)(?:[^\s/\"'\\]|{_INNER})+(?=@)"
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
# "Version: 1" belong to it, or an empty one, also behind blanks, quotes, the signs of a diff or the line's number.
_KEY_LINE = re.compile(rf"-----(BEGIN|END) {_PRIVATE}")
_LINE = r"[^\w\n]{0,40}+(?:\d{1,9}[^\w\n]{1,40}+)?+(?:[\w-]{1,30}: [^\n]*|[A-Za-z0-9+/=]*+[^\w\n]{0,40}+)"
_MORE_KEY = re.compile(rf"{_LINE}(?:\n{_LINE})*+\Z")
# What tells something about the next item in a list: an option of a command, or the name of a header.
_TELLS_NEXT = re.compile(r"-[\w-]+|(?i:(?:proxy-)?authorization)")
_OPTION = re.compile(r"--?[A-Za-z]+(?:[-_.][A-Za-z]+)*+(?:=.*)?", re.DOTALL)
_JSON = re.compile(r"\s*+(?=[{\[])")
_TOO_LARGE = "JSON that is too large to look into"
_KINDS = list(_FORMS)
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
_VALUED = re.compile(rf"(?!(?:{_INSTEAD}|{_TIME})\Z)" + _likely(r"\S") + ".*", re.DOTALL)
# What the name of a field tells, what the field then holds, and what that is.  Under the first, a number counts too.
_FIELDS = [
    (_CERTAIN, _ANY_VALUE, "a password"),
    (_PASS_NAME, _PASS_VALUE, "a password"),
    (_NAMED, _VALUED, "a password"),
    (_LOGIN_NAME, _LOGIN_VALUE, "a login"),
    (_TOKEN_NAME, _TOKEN_VALUE, "a token"),
]


class _Fields(list[tuple[str, Any]]):
    """An object in JSON.  It can have two fields with the same name, and a dict would drop one of them unseen."""

    def items(self) -> list[tuple[str, Any]]:
        return self


_READS = json.JSONDecoder(object_pairs_hook=_Fields)


@functools.cache
def _any() -> re.Pattern[str]:
    """All forms at once.  Python needs longer for this than for all else at the start of a call, and most calls only
    read, so it is made when the first text is looked into.
    """
    return re.compile("|".join(f"({form})" for form in _FORMS.values()), re.DOTALL)


def found(text: str) -> list[str]:
    """What the text seems to hold, such as "an AWS key", and never the secret itself."""
    kinds: list[str] = []
    _cleaned(text, frozenset(), kinds)
    return sorted(set(kinds))


def cleaned(value: Any) -> tuple[Any, int]:
    """JSON data without its secrets, and how many were left out.  The name of a field can tell that one is in it.

    So can the name of what it is in, as in {"api_keys": {"example": "..."}}, also if all that is JSON in a text.  Such
    a text is left out as a whole if it is nested too deep to look into.
    A tuple becomes a list, as in JSON.  Anything else that JSON doesn't have is a TypeError, because nobody looked
    into it.
    """
    kinds: list[str] = []
    return _cleaned(value, frozenset(), kinds), len(kinds)


def _cleaned(value: Any, told: frozenset[int], kinds: list[str]) -> Any:
    """The value without its secrets.  `told` is what the names around it tell, and `kinds` gets what was left out."""

    def left_out(kind: str) -> str:
        kinds.append(kind)
        return f"[left out: {kind}]"

    if isinstance(value, int | float) and 0 in told and abs(value) >= 100_000:
        return left_out(_FIELDS[0][2])
    if isinstance(value, str):
        for _, valued, kind in (_FIELDS[at] for at in sorted(told)):
            if valued.fullmatch(value):
                return left_out(kind)
        looked_into = _json_cleaned(value, told, kinds)
        return _any().sub(lambda each: left_out(_KINDS[(each.lastindex or 1) - 1]), looked_into)
    if isinstance(value, Mapping | _Fields):
        result: dict[str, Any] = {}
        number = 1
        named = frozenset[int]()  # {"name": "DB_PASSWORD", "value": "..."}
        for own, inner in value.items():
            if not isinstance(own, str):
                raise TypeError(f"JSON has no name that is {type(own).__name__}")
            if own.lower() in ("name", "key", "header", "field", "variable") and isinstance(inner, str):
                named |= _tells(inner)
        for own, inner in value.items():
            is_folder = own in ("PWD", "OLDPWD") and isinstance(inner, str) and inner.startswith(("/", "~"))
            tells = frozenset[int]() if is_folder else _tells(own) | (named if own.lower() == "value" else frozenset())
            clean = _cleaned(inner, told | tells, kinds)
            free = clean_name = _cleaned(own, frozenset(), kinds)
            while free in result:  # the names of two fields can become the same, and neither may be lost
                number += 1
                free = f"{clean_name} {number}"
            result[free] = clean
        return result
    if isinstance(value, list | tuple):
        return _list_cleaned(value, told, kinds)
    if value is None or isinstance(value, int | float):
        return value
    raise TypeError(f"JSON has no {type(value).__name__}")


def _list_cleaned(value: list[Any] | tuple[Any, ...], told: frozenset[int], kinds: list[str]) -> list[Any]:
    """A list can be the lines of a text, with a private key in more than one of them, or the words of a command, or a
    header and its value."""
    result: list[Any] = []
    lines = [list(_KEY_LINE.finditer(inner)) if isinstance(inner, str) else [] for inner in value]
    last_end = max((at for at, marks in enumerate(lines) if any(mark[1] == "END" for mark in marks)), default=-1)
    in_key, before = False, frozenset[int]()  # before is what the last item tells about this one
    for at, inner in enumerate(value):
        is_text = isinstance(inner, str)
        if in_key and is_text and (at <= last_end or _MORE_KEY.match(inner)):
            end = next((mark.end() for mark in lines[at] if mark[1] == "END"), len(inner))
            clean = "[left out: a private key]" + _cleaned(inner[end:], told, kinds)
        else:
            in_key = in_key and not is_text
            clean = _cleaned(inner, told if is_text and _OPTION.fullmatch(inner) else told | before, kinds)
        if lines[at]:
            in_key = lines[at][-1][1] == "BEGIN"
        before = _tells(inner) if is_text and _TELLS_NEXT.fullmatch(inner) else frozenset()
        result.append(clean)
    return result


def _json_cleaned(text: str, told: frozenset[int], kinds: list[str]) -> str:
    """A text that starts with JSON, as many tools answer, or with more than one, as in a log.  Only what held a secret
    is written anew."""
    parts: list[str] = []
    at = 0
    escaped = True
    while start := _JSON.match(text, at):
        if not at:  # half a character fits in no file unless it stays escaped
            escaped = text.isascii() or "\\ud" in text.lower()
        before = len(kinds)
        try:
            read, end = _READS.raw_decode(text, start.end())
            clean = _cleaned(read, told, kinds)
            anew = json.dumps(clean, ensure_ascii=escaped) if len(kinds) > before else text[start.end() : end]
        except json.JSONDecodeError:
            break
        except (ValueError, RecursionError):  # nested too deep, or with a number that is too long for Python
            kinds[before:] = [_TOO_LARGE]
            return "".join([*parts, start.group(), f"[left out: {_TOO_LARGE}]"])
        parts += [start.group(), anew]
        at = end
    return "".join([*parts, text[at:]])


def _tells(name: str) -> frozenset[int]:
    """Which of `_FIELDS` a name is, so that what it holds has to be looked at as such."""
    return frozenset(at for at, (known, _, _) in enumerate(_FIELDS) if known.search(name))
