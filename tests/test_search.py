"""What the search takes for the same word."""

import itertools
import re
import sqlite3
from pathlib import Path

import pytest

from agent_memory.search import asked, terms, words
from agent_memory.stems import stem

DOCS = Path(__file__).parent.parent / "docs"
STARTS = ("graft", "relat", "hop", "fall", "agre", "cr", "controll", "y", "sky", "trouble", "box", "hiss", "oper", "bl")
ENDS = ("", "e", "s", "es", "ies", "sses", "ed", "eed", "ing", "y", "ll", "l", "ss", "bling", "izing", "ating", "ement")
MORE = """
ational tional enci anci izer bli alli entli eli ousli ization ation ator alism iveness fulness ousness aliti iviti
biliti logi icate ative alize iciti ical ful ness al ance ence er ic able ible ant ment ent sion tion ion ou ism ate iti
ous ive ize
"""


def test_a_stem_is_the_one_that_sqlite_finds() -> None:
    """It has the same algorithm, written by somebody else."""
    texts = " ".join(path.read_text("utf-8") for path in DOCS.glob("*.md")).lower()
    some = {*re.findall("[a-z0-9]+", texts)}
    some |= {"".join(parts) for parts in itertools.product(STARTS, ("", *MORE.split()), ENDS)}
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE text USING fts5 (word, tokenize='porter ascii')")
    db.execute("CREATE VIRTUAL TABLE term USING fts5vocab (text, instance)")
    every = sorted(word for word in some if len(word) < 65)
    db.executemany("INSERT INTO text (rowid, word) VALUES (?, ?)", enumerate(every))
    theirs = {every[place]: found for found, place in db.execute("SELECT term, doc FROM term")}
    db.close()
    assert len(theirs) > 10_000
    assert {word: (stem(word), found) for word, found in theirs.items() if stem(word) != found} == {}


@pytest.mark.parametrize("word", ["Gärten", "сады", "木", "x" * 100 + "ing", "is", ""])
def test_a_word_that_is_not_english_stays_as_it_is(word: str) -> None:
    assert stem(word) == word


def test_a_question_needs_more_than_small_words() -> None:
    assert asked("Which of them are grafting?") == (["are", "graft", "of", "them", "which"], ["graft"])
    assert asked("Haven't they?") == (["haven", "t", "they"], ["haven", "t", "they"])  # there is nothing else in it
    assert asked("Is it in Haven?")[1] == ["haven"]


def test_a_name_is_never_taken_for_a_small_word() -> None:
    """Their stems are those of "we", "does", "do", "are" and "has"."""
    assert terms(["wes", "we", "doe", "does", "dos", "do", "ar", "are", "ha", "has"]) == sorted(
        ["wes", "we", "doe", "does", "dos", "do", "ar", "are", "ha", "has"]
    )
    assert asked("Who is Wes?")[1] == ["wes"]


def test_a_word_counts_once_and_the_length_each_time() -> None:
    said = words("Graft, grafting and GRAFTED: a graft.")
    assert len(said) == 6
    assert terms(said) == ["a", "and", "graft"]
