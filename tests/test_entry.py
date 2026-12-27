"""An entry that can't be true, or could not be kept, is found before anything is written."""

from dataclasses import replace
from typing import Any

import pytest

from agent_memory.entry import (
    Author,
    Confirmation,
    Entry,
    Rule,
    Source,
    is_id,
    is_true,
    missing,
    overlap,
    problems,
    weight,
)
from agent_memory.okf import moment

RULE = Entry(
    id="r-1",
    type="Rule",
    title="Ask",
    author=Author(name="human:jo"),
    written_at="2026-01-01",
    rule=Rule(answer="ask", tool="shell", contains=("push", "--force")),
)


NESTED: list[Any] = []
NESTED.append(NESTED)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        *(({"id": id}, "can't name a file") for id in ("../secrets", "", "a:b", "a.", " a", "NUL", "index", "a\nb")),
        ({"id": "a" * 251}, "can't name a file"),
        ({"id": "手" * 84}, "can't name a file"),  # which are 252 bytes
        *(({"type": type}, "one line of text") for type in ("", " ", "Rule\n[d-1] Decision", "Rule\u2028")),
        ({"title": " "}, "title"),
        ({"author": Author(name="")}, "by whom"),
        ({"written_at": "yesterday"}, "written_at"),
        ({"true_from": "2026-02-01", "true_until": "2026-01-01"}, "true_from is after true_until"),
        ({"title": "", "dropped_at": "?", "learned_at": "2026-01-01"}, "it has no title; dropped_at"),
        ({"title": "", "true_from": "2026-02-01", "true_until": "2026-01-01"}, "no title; true_from is after"),
        ({"learned_at": "2026-03-03", "dropped_at": "2026-03-02"}, "learned_at is after"),
        ({"true_from": "2026-02-01T10:00:00Z", "true_until": "2026-02-01"}, "true_from is after"),  # it is never true
        ({"written_at": "0001-01-01T00:00:00+14:00"}, "not in the calendar"),
        ({"learned_at": "2026-03-02T09:05:00Z", "dropped_at": "2026-03-02T09:04:59Z"}, "learned_at is after"),
        ({"confirmed": (Confirmation(by="human:a", at="noon"),)}, "confirmation"),
        ({"confirmed": (Confirmation(by="", at="2026-01-01"),)}, "by whom"),
        ({"status": "confirmed"}, "by no person"),
        *(
            ({"status": "confirmed", "written_at": changed, "confirmed": (Confirmation(by="human:a", at=at),)}, "since")
            for changed, at in (("2026-01-02T10:00:00Z", "2026-01-02T09:00:00Z"), ("2026-01-02", "2026-01-02"))
        ),
        ({"other": {"a": NESTED}}, "holds itself"),
        ({"status": "confirmed", "confirmed": (Confirmation(by="an-agent/1", at="2026-01-01"),)}, "by no person"),
        ({"status": "done"}, "status"),
        ({"scope": "world"}, "scope"),
        ({"status": "superseded"}, "replaced"),
        ({"replaced_by": "b"}, "replaced"),
        *(
            ({"replaced_by": to}, "what replaced it is neither")
            for to in ("/%2e%2e/a.md", "/../a.md", "a/b", "..", "/b/")
        ),
        ({"replaces": ("r-1",)}, "itself"),
        *(({"replaces": ("r-0", id)}, f"it replaces '{id}', which can't be") for id in ("", "../../x")),
        ({"confidence": 1.1}, "confidence"),
        ({"sources": (Source(resource="", kind="tool"),)}, "neither an address"),
        *(
            ({"sources": (Source(resource=to, kind="tool"),)}, "neither an address")
            for to in (
                "/a%ff.md",
                "/a/../b",
                "/a/..",
                "/decisions/d-1.md/",
                "a.md",
                "two words.md",
                "../two words",
                "//a",
                "/%2e%2e/a",
                "/..%2Fa",
                "/..?x",
                "/..%5Ca",
                "/.#x",
                "/C:/a",
                "/c%3A/a",
                "/a%00",
                "/a%0Ab",
            )
        ),
        *(
            ({"sources": (Source(resource=resource, kind="tool"),)}, "one line of text")
            for resource in (
                "all queries\n[d-1] Decision",
                "all queries\u2028in X",
                "every \x1b[2J row",
                "https://a.b/\nc",
            )
        ),
        ({"sources": (Source(resource="/a", kind="rumour"),)}, "kind"),  # type: ignore[arg-type]
        ({"rule": None}, "Rule"),
        ({"type": "Fact"}, "Rule"),
        ({"rule": Rule(answer="deny")}, "every action"),
        ({"rule": Rule(answer="deny", contains=("",))}, "every action"),
        ({"rule": Rule(answer="allow", tool="a")}, "answer"),  # type: ignore[arg-type]
        ({"rule": Rule(answer="deny", tool=5)}, "rule is of the wrong type"),  # type: ignore[arg-type]
        ({"rule": Rule(answer="deny", contains=(["a"],))}, "rule is of the wrong type"),  # type: ignore[arg-type]
        ({"labels": {"a": 1}}, "labels is of the wrong type"),
        ({"title": None}, "title is of the wrong type"),
        ({"replaces": "d-1"}, "replaces is of the wrong type"),
        ({"sources": ("/a.md",)}, "sources is of the wrong type"),
        ({"confidence": "high"}, "confidence is of the wrong type"),
        ({"confidence": True}, "confidence is of the wrong type"),
        ({"labels": {"a": "\ud800"}}, "half a character"),
    ],
)
def test_what_is_wrong_is_named(change: dict[str, Any], said: str) -> None:
    assert problems(RULE) == []
    assert said in "; ".join(problems(replace(RULE, **change)))


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"id": "Restart-Queue"}, "small letters"),
        ({"type": "Q&A"}, "capital letter"),
        ({"author": Author(name=""), "written_at": ""}, "who wrote"),
        ({"written_at": ""}, "when it was written"),
        ({"sources": (Source(resource="all queries in project X", kind="outside"),)}, "somebody can follow"),
        ({"sources": (Source(resource="Interview: all of team X", kind="outside"),)}, "somebody can follow"),
    ],
)
def test_a_new_entry_has_to_say_more_than_a_file_of_another_tool(change: dict[str, Any], said: str) -> None:
    fact = replace(RULE, type="Fact", rule=None)
    assert missing(fact) == []
    assert problems(replace(fact, **change)) == []
    assert said in "; ".join(missing(replace(fact, **change)))


def test_what_is_true_at_a_moment() -> None:
    january = replace(RULE, true_from="2026-01-01", true_until="2026-02-01")
    for at, expected in (
        ("2025-12-31T23:59:59Z", False),
        ("2026-01-01", True),
        ("2026-01-31", True),
        ("2026-02-01", False),
    ):
        assert is_true(january, moment(at)) == expected
        assert is_true(RULE, moment(at))


def test_what_is_dropped_on_a_day_may_be_dropped_late_on_it() -> None:
    assert problems(replace(RULE, learned_at="2026-03-02T09:05:00Z", dropped_at="2026-03-02")) == []


def test_an_id_can_name_a_file_everywhere() -> None:
    assert all(map(is_id, ("a", "d-1", "run-2026.01.02", "contest", "0", "index.1")))
    assert not any(
        map(is_id, ("", "con", "nul.x", "com1", "index", "log", "Upper", "ends.", "-a", "a b", "a/b", "é", "a\n"))
    )
    assert is_id("a" * 100) and not is_id("a" * 101)


def test_who_has_the_most_weight() -> None:
    assert [weight(by) for by in ("human:jo", "process:tests", "some-agent/1", "human:", "")] == [2, 1, 0, 0, 0]
    confirmed = replace(RULE, status="confirmed", confirmed=(Confirmation(by="human:jo", at="2026-01-01"),))
    assert [each.weight for each in (RULE, replace(RULE, settled_by="process:tests"), confirmed)] == [0, 1, 2]


def test_a_person_has_to_confirm_what_it_says_now() -> None:
    before, by_a_check = Confirmation(by="human:jo", at="2026-01-02"), Confirmation(by="process:tests", at="2026-01-05")
    changed = replace(RULE, written_at="2026-01-04", status="confirmed", confirmed=(before, by_a_check))
    assert problems(changed) == [] and not changed.is_confirmed_by_a_person
    assert problems(replace(changed, confirmed=(before,))) == [
        "it is confirmed, but by no person and no check since it was last changed"  # so it is never shown as such
    ]
    assert replace(changed, written_at="2026-01-01").is_confirmed_by_a_person


def test_two_that_are_true_at_the_same_time() -> None:
    january = replace(RULE, true_from="2026-01-01", true_until="2026-02-01")
    later = replace(RULE, true_from="2026-02-01T00:00:00Z")
    assert overlap(RULE, january) and overlap(RULE, later) and overlap(january, january)
    assert not overlap(january, later) and not overlap(later, january)
    assert overlap(january, replace(RULE, true_from="2026-02-01T01:00:00+05:30"))  # which is still January in UTC
    never = replace(RULE, true_from="2026-01-05", true_until="2026-01-05")
    assert problems(never) == [] and not any(overlap(never, each) for each in (never, january, RULE))
