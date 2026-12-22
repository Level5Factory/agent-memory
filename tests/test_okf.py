"""What is written comes back as it was, and what can't be read is said and not guessed."""

import random
from typing import Any

import pytest

from agent_memory import okf

FIELDS: dict[str, Any] = {
    "type": "Decision",
    "status": "deprecated",
    "generated": {"by": "some-agent/1", "at": "2026-01-02"},
    "verified": [{"by": "human:jo", "at": "2026-01-03T00:00:00Z"}],
    "sources": [{"resource": "/notes/a.md#step-3"}, {"resource": "https://example.com/a"}],
    "superseded_by": "/notes/b.md",
}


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
        text = okf.write(fields, "body\n")
        assert okf.read(text) == (fields, "body\n")
        assert okf.read("\ufeff" + text.replace("\n", "\r\n")) == (fields, "body\n")  # as editors on Windows leave it
        top = text.split("\n---\n")[0]
        assert not set(top) & set("\r\t\x7f\x85\u2028\u2029\ufeff\x00")  # where YAML and JSON don't agree
        assert top.count("\n") == 3


@pytest.mark.parametrize(
    "name", ["", "my key", "a:", "1a", 'x: 1\nverified: [{"by": "human:jo", "at": "2026-01-01"}]\ny']
)
def test_a_name_that_could_not_be_read_again_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="can't be the name of a field"):
        okf.write({"type": "A", name: 1}, "")


def test_what_a_person_would_type() -> None:
    text = "---\ntype: House Style\n\ntitle: Say (e.g.) it-all\nfrom: 2026-01-01\ntags: [1, null]\n---\nText\n---\n"
    fields = {"type": "House Style", "title": "Say (e.g.) it-all", "from": "2026-01-01", "tags": [1, None]}
    assert okf.read(text) == (fields, "Text\n---\n")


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


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"type": " "}, "type is missing"),
        ({"generated": {"at": "2026-01-01"}}, "generated doesn't say by whom"),
        ({"generated": {"by": "a", "at": "2026-01-01T00:00:00"}}, "generated doesn't say when"),
        ({"verified": {"by": "human:jo"}}, "verified doesn't say when"),
        ({"sources": [{"id": "a"}]}, "a source has no resource"),
        ({"sources": 5}, "a source has no resource"),
        ({"stale_after": "2026-02-30"}, "stale_after is no time"),
        ({"status": "retired", "superseded_by": "/notes/b.md"}, "status is none of"),
        ({"status": "stable"}, "superseded_by needs the status deprecated"),
        ({"superseded_by": 5}, "superseded_by is no path"),
    ],
)
def test_what_breaks_the_specification(change: dict[str, Any], said: str) -> None:
    assert okf.problems(FIELDS) == []
    assert said in "; ".join(okf.problems(FIELDS | change))


def test_links_are_checked_against_the_files() -> None:
    assert okf.problems(FIELDS, {"/notes/a.md", "/notes/b.md"}) == []
    assert okf.problems(FIELDS, set()) == [
        "the source /notes/a.md#step-3 is not there",
        "the replacement /notes/b.md is not there",
    ]
    assert okf.problems(FIELDS | {"superseded_by": "https://example.com/b"}, {"/notes/a.md"}) == []


@pytest.mark.parametrize(
    ("change", "tier"),
    [
        ({}, "human-reviewed"),
        ({"verified": [{"by": "process:tests", "at": "2026-01-03"}]}, "machine-confirmed"),
        ({"verified": []}, "unverified"),
        ({"generated": {"by": "some-agent/1", "at": "2026-01-04"}}, "unverified"),  # changed after it was confirmed
        ({"type": ""}, "unverified"),
    ],
)
def test_how_far_other_tools_trust_it(change: dict[str, Any], tier: str) -> None:
    assert okf.tier(FIELDS | change) == tier
