"""Words with the same stem are one word for the search, such as "graft" and "grafting".

This is the algorithm that M. F. Porter published in 1980, in the version that SQLite has in its search too, so nothing
has to be installed for it: https://tartarus.org/martin/PorterStemmer/
"""

import functools
import re
from collections.abc import Iterable

_C = "[^aeiou][^aeiouy]*"  # one consonant or more
_V = "[aeiouy][aeiou]*"  # one vowel or more
_HAS_VOWEL = re.compile(f"({_C})?[aeiouy]")
_ONE = re.compile(f"({_C})?{_V}{_C}")  # at least one time a vowel and then a consonant
_JUST_ONE = re.compile(f"({_C})?{_V}{_C}({_V})?")
_TWO = re.compile(f"({_C})?{_V}{_C}{_V}{_C}")
_SHORT = re.compile(f"{_C}[aeiouy][^aeiouwxy]")  # such as "hop", which had an e at its end if it was "hoping"
_FIRST = {
    **{"ational": "ate", "tional": "tion", "enci": "ence", "anci": "ance", "izer": "ize", "bli": "ble", "alli": "al"},
    **{"entli": "ent", "eli": "e", "ousli": "ous", "ization": "ize", "ation": "ate", "ator": "ate", "alism": "al"},
    **{"iveness": "ive", "fulness": "ful", "ousness": "ous", "aliti": "al", "iviti": "ive", "biliti": "ble"},
    "logi": "log",
}
_SECOND = {"icate": "ic", "ative": "", "alize": "al", "iciti": "ic", "ical": "ic", "ful": "", "ness": ""}
_THIRD = (
    *(
        "al",
        "ance",
        "ence",
        "er",
        "ic",
        "able",
        "ible",
        "ant",
        "ement",
        "ment",
        "ent",
        "ou",
        "ism",
        "ate",
        "iti",
        "ous",
    ),
    *("ive", "ize", "sion", "tion"),
)


@functools.lru_cache(maxsize=100_000)
def stem(word: str) -> str:
    """The word without its ending, by the rules for English.  Of a word in another language they take an ending now and
    then, in a question just as in a text, so both still meet.
    """
    if not 2 < len(word) < 65 or not word.isascii():
        return word
    word = word[0].replace("y", "Y") + word[1:]  # there it is a consonant
    if word.endswith(("sses", "ies")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if word.endswith("eed"):
        if _ONE.match(word[:-3]):
            word = word[:-1]
    elif (end := _longest(word, ("ed", "ing"))) and _HAS_VOWEL.match(word[: -len(end)]):
        word = word[: -len(end)]
        if word.endswith(("at", "bl", "iz")) or _SHORT.fullmatch(word):
            word += "e"
        elif re.search(r"([^aeiouylsz])\1$", word):
            word = word[:-1]
    if word.endswith("y") and _HAS_VOWEL.match(word[:-1]):
        word = word[:-1] + "i"
    for ends in (_FIRST, _SECOND):
        if (end := _longest(word, ends)) and _ONE.match(word[: -len(end)]):
            word = word[: -len(end)] + ends[end]
    if end := _longest(word, _THIRD):
        kept = word[: -len(end)] + end[: end.endswith("ion")]  # of "sion" and "tion", the first letter stays
        if _TWO.match(kept):
            word = kept
    if word.endswith("e"):
        kept = word[:-1]
        if _TWO.match(kept) or (_JUST_ONE.fullmatch(kept) and not _SHORT.fullmatch(kept)):
            word = kept
    if word.endswith("ll") and _TWO.match(word):
        word = word[:-1]
    return word.lower()


def _longest(word: str, ends: Iterable[str]) -> str:
    return max((end for end in ends if word.endswith(end)), key=len, default="")
