"""What is written comes back as it was, and what can't be read is said and not guessed."""

import importlib
import random
import time
from datetime import date
from typing import Any

import pytest

from agent_memory import okf


def test_any_text_comes_back() -> None:
    dice = random.Random(1)
    signs = "ab:#\"'\\\n\r\t-—é😀\x85\u2028\u2029\ufeff\x7f\x00{}[],&*!|>%@` "

    def value(depth: int = 0) -> Any:
        kind = dice.randrange(6 if depth < 3 else 3)
        if kind < 3:
            return "".join(dice.choices(signs, k=dice.randrange(12)))
        if kind == 3:
            return dice.choice([None, True, False, 0, -3, 1.5, "no", "1e3", "2026-01-01", "~", "null"])
        if kind == 4:
            return [value(depth + 1) for _ in range(dice.randrange(3))]
        return {f"k{n}": value(depth + 1) for n in range(dice.randrange(3))}

    try:
        yaml = importlib.import_module("yaml")  # no part of the package needs it, but if it is there, it has to agree
    except ImportError:
        yaml = None

    for _ in range(3000):
        fields = {"type": "A", "a": value(), "b": value()}
        body = "\n".join(dice.choices(["", "a", "---", "b: 1"], k=dice.randrange(5))) + dice.choice(["", "\r", "é😀"])
        text = okf.write(fields, body)
        assert okf.read(text) == (fields, body)
        assert okf.read("\ufeff" + text.replace("\n", "\r\n")) == (fields, body)  # as editors on Windows leave it
        top = text.split("\n---\n")[0]
        assert not set(top) & set("\r\t\x7f\x85\u2028\u2029\ufeff\x00")  # where YAML and JSON don't agree
        assert top.count("\n") == 3
        assert yaml is None or yaml.safe_load(top[4:]) == fields


@pytest.mark.parametrize(
    ("fields", "body"),
    [
        ({}, ""),
        *(({name: 1}, "") for name in ("", "my key", "a:", "1a", "Null", "on", 5, "k" * 1001)),
        ({'x: 1\nverified: [{"by": "human:jo", "at": "2026-01-01"}]\ny': 1}, ""),
        *(({"a": value}, "") for value in ("\ud800", float("inf"), (1, 2), {1: 2}, {1: 2, "1": 3}, {1, 2}, date.min)),
        ({"a": 1}, "one\r\ntwo"),
        ({"a": 1}, "\ud800"),
    ],
)
def test_what_would_not_come_back_is_refused(fields: Any, body: str) -> None:
    with pytest.raises(ValueError, match=r"^this (can't be written|would come back changed): "):
        okf.write(fields, body)


def test_a_value_has_no_more_than_yaml_can_take() -> None:
    names = {"k" * 998: 1, "\x00" * 166: 1}
    deep: list[Any] = []
    for _ in range(99):
        deep = [deep]
    assert okf.read(okf.write({"k" * 1000: 1, "a": names, "b": deep}, "")) == (
        {"k" * 1000: 1, "a": names, "b": deep},
        "",
    )
    for much in ({"k" * 999: 1}, {"\x00" * 167: 1}, [[deep]]):
        with pytest.raises(ValueError, match=r"takes more than 1000 signs|more than 100 deep"):
            okf.write({"a": much}, "")


def test_every_number_has_a_dot_where_yaml_needs_one() -> None:
    fields = {"a": [1e-05, 1e16, -1.5e-07, 1, 0.1, "1e5", '\\"1e5'], "b": "1e5"}
    text = okf.write(fields, "")
    assert text.startswith('---\na: [1.0e-05, 1.0e+16, -1.5e-07, 1, 0.1, "1e5", ')
    assert okf.read(text) == (fields, "")


def test_what_a_person_would_type() -> None:
    text = "---\ntype: House Style\n\ntitle: Say (e.g.) it-all\nfrom: 2026-01-01\ntags: [1, null]\n---\nText\n---\n"
    fields = {"type": "House Style", "title": "Say (e.g.) it-all", "from": "2026-01-01", "tags": [1, None]}
    assert okf.read(text) == (fields, "Text\n---\n")
    assert okf.read("---\ntype: A  \n---") == ({"type": "A"}, "")


def test_a_long_line_takes_no_time() -> None:
    start = time.perf_counter()
    with pytest.raises(okf.NotRead):
        okf.read(f"---\ntype:{' ' * 100_000}\n---\n")
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize("text", ["2026-02-30", "2026-01-01T00:00:00", "2026-01-01 00:00:00Z", "20260101", "now"])
def test_a_time_says_from_where_it_counts(text: str) -> None:
    assert okf.moment("2026-01-02") == okf.moment("2026-01-02T05:30:00+05:30")
    with pytest.raises(ValueError):
        okf.moment(text)


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("tags:\n  - a", "line 3"),
        ("tags: [a, b]", "line 3"),
        ("title: It is: this", "line 3"),
        ("title: yes", "line 3"),
        ("No: 1", "line 3"),
        ("title: One # two", "line 3"),
        ("title: 'one'", "line 3"),
        ("title: &a b", "line 3"),
        ("title: one\ntitle: two", "line 4: title is there twice"),
        ('sources: [{"resource": "/a", "resource": "/b"}]', "line 3"),
        ("x-other: [NaN]", "line 3"),
        ("x-other: 1e999", "line 3"),
        ('title: "\\ud800"', "line 3"),
        ("x-other: [[", "line 3"),
    ],
)
def test_a_line_that_is_not_understood_is_named(line: str, said: str) -> None:
    with pytest.raises(okf.NotRead, match=said):
        okf.read(f"---\ntype: Decision\n{line}\n---\n")


def test_a_line_that_nests_too_deep() -> None:
    with pytest.raises(okf.NotRead, match="line 2"):
        okf.read(f"---\ntype: {'[' * 100_000}\n---\n")


@pytest.mark.parametrize("text", ["", "# Only text\n", "---\ntype: A\n", "---\n---\n", "---\n\n---\n"])
def test_what_has_no_fields_is_refused(text: str) -> None:
    with pytest.raises(okf.NotRead):
        okf.read(text)
