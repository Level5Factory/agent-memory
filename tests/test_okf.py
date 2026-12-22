"""What is written comes back as it was, and what can't be read is said and not guessed."""

import random
import time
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

    for _ in range(3000):
        fields = {"type": "A", "a": value(), "b": value()}
        body = "\n".join(dice.choices(["", "a", "---", "b: 1"], k=dice.randrange(5)))
        text = okf.write(fields, body)
        assert okf.read(text) == (fields, body)
        assert okf.read("\ufeff" + text.replace("\n", "\r\n")) == (fields, body)  # as editors on Windows leave it
        top = text.split("\n---\n")[0]
        assert not set(top) & set("\r\t\x7f\x85\u2028\u2029\ufeff\x00")  # where YAML and JSON don't agree
        assert top.count("\n") == 3


@pytest.mark.parametrize(
    "name", ["", "my key", "a:", "1a", 'x: 1\nverified: [{"by": "human:jo", "at": "2026-01-01"}]\ny']
)
def test_a_name_that_could_not_be_read_again_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="can't be the name of a field"):
        okf.write({"type": "A", name: 1}, "")


@pytest.mark.parametrize("value", ["\ud800", {"a": ["\udfff"]}, float("inf")])
def test_a_value_that_could_not_be_read_again_is_refused(value: Any) -> None:
    with pytest.raises(ValueError, match=r"surrogates not allowed|not JSON compliant"):
        okf.write({"type": "A", "a": value}, "")


def test_an_entry_without_fields_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one field"):
        okf.write({}, "text")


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


@pytest.mark.parametrize("text", ["", "# Only text\n", "---\ntype: A\n", "---\n---\n"])
def test_what_has_no_fields_is_refused(text: str) -> None:
    with pytest.raises(okf.NotRead):
        okf.read(text)
