"""How a question finds what answers it: which words count as the same, and what comes first."""

import math
import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from agent_memory.stems import stem

# Nearly every question has some of these, so a text that shares no other word with it is no answer.  They still count
# for the order, because a sentence that is built like the question is more often the answer.
_SMALL = {
    *("a", "about", "an", "and", "any", "are", "as", "at", "be", "been", "being", "but", "by", "can", "could", "did"),
    *("do", "does", "doing", "for", "from", "had", "has", "have", "having", "how", "i", "if", "in", "into", "is", "it"),
    *("its", "me", "my", "no", "not", "of", "on", "or", "our", "s", "should", "so", "t", "than", "that", "the"),
    *("their", "them", "then", "there", "these", "they", "this", "those", "to", "was", "we", "were", "what", "when"),
    *("where", "which", "who", "why", "with", "would", "you", "your"),
}
# The same for "haven't" and the end of "we'll".  Their parts are not in the list, because Haven can be a name.
_SHORT = re.compile("\\b[a-z]+n['\u2019]t\\b|['\u2019](d|ll|m|re|ve)\\b", re.IGNORECASE)
_LEFT_OUT = re.compile("[\u0300-\u036f\ufe00-\ufe0f\U000e0100-\U000e01ef]")  # accents, and which form a sign has

# How much the length of a text counts.  These are the usual numbers of https://en.wikipedia.org/wiki/Okapi_BM25.
_LENGTH, _SHARE = 1.2, 0.75


@dataclass(frozen=True)
class Hit:
    """A piece that a search found: an event of an episode, or any other entry as a whole."""

    id: str
    type: str  # of its entry
    place: int  # among the pieces of its entry: WHOLE, or 1 and more for an event
    text: str
    terms: frozenset[str]  # those of the question that it holds
    length: int  # in words
    rank: int  # of the status of its entry: the smaller, the better
    age: int  # of its entry: the larger, the older


def asked(question: str) -> tuple[Collection[str], Collection[str]]:
    """The terms of a question, and those of them of which a text has to hold one."""
    every = terms(words(question))
    return every, [term for term in terms(words(_SHORT.sub(" ", question))) if term not in _SMALL] or every


def in_order(found: Iterable[Hit], having: Mapping[str, int], pieces: int, length: int) -> list[Hit]:
    """First comes what holds the terms of the question that are rare together, in few words.  Of all that hold the same
    terms, what is confirmed comes first, and then the newest: they speak of the same, so the newest is the one that
    still holds, however long it is.

    How often a text says a term doesn't count, because what is said twice is no better an answer.  `having` says how
    many of all these `pieces` hold a term, and `length` is how many words those have together.
    """
    worth = {term: rarity(count, pieces) for term, count in having.items()}
    shortest: dict[frozenset[str], int] = {}
    hits = list(found)
    for hit in hits:
        shortest[hit.terms] = min(hit.length, shortest.get(hit.terms, hit.length))
    score = {
        held: sum(worth[term] for term in held) / (1 + _LENGTH * (1 - _SHARE + _SHARE * words * pieces / length))
        for held, words in shortest.items()
    }
    return sorted(hits, key=lambda hit: (-score[hit.terms], hit.rank, hit.age, hit.id, -hit.place))


def rarity(having: int, total: int) -> int:
    """What a term of a question is worth if so many of all pieces have it: the fewer, the more.

    It is a whole number, so that a sum of them is the same in any order.
    """
    return round(1000 * math.log(1 + (total - having + 0.5) / (having + 0.5)))


def terms(words: Iterable[str]) -> list[str]:
    """What a search compares.  Words with the same stem are one, such as "graft" and "grafting"."""
    return sorted(set(map(_term, words)))


def _term(word: str) -> str:
    """The stem of a word, but no word is ever taken for a small one: Wes is not "we", and DOS is not "do"."""
    found = word if word in _SMALL else stem(word)
    return word if found in _SMALL else found


def words(text: str) -> list[str]:
    """The words of a question, or of a text that is searched.  Big letters don't count, and neither do the accents of
    Latin, Greek and Cyrillic letters.  The marks of other scripts do, because without them it is another word.  But a
    mark is no word by itself, such as the one that many emoji end with.
    """
    if text.isascii():
        return re.findall("[a-z0-9]+", text.lower())
    signs = _LEFT_OUT.sub("", unicodedata.normalize("NFKD", text))
    parts = [sign if sign.isalnum() or unicodedata.category(sign) in ("Mn", "Mc") else " " for sign in signs]
    found = "".join(parts).casefold().split()
    return [part[start:] for part in found if (start := _first_letter(part)) is not None]


def _first_letter(part: str) -> int | None:
    return next((place for place, sign in enumerate(part) if sign.isalnum()), None)
