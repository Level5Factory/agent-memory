"""An entry comes back from its file as it was, and what can't be read is said and not guessed."""

from dataclasses import replace
from typing import Any

import pytest

from agent_memory import files, okf
from agent_memory.entry import Author, Confirmation, Entry, Rule, Source, problems

KIND = "x-agent-memory-kind"
PERSON = Confirmation(by="human:jo.example", at="2026-03-02T09:05:00Z")
FULL = Entry(
    id="d-7",
    type="Decision",
    title='Retry uploads: "three" times',
    author=Author(name="example-agent/2.1", vendor="Example Labs", model="example-1"),
    written_at="2026-03-02T09:00:00Z",
    body="Three tries.\n\n---\nThen a person is told.\n",
    description="yes",
    key="uploads.retry",
    status="superseded",
    scope="organization",
    sources=(
        Source(resource="/episodes/a1.md", kind="person", id="s1", title="Run a1"),
        Source(resource="https://example.com", kind="outside", other={"author": "human:sam", "usage_count": 3}),
    ),
    confirmed=(replace(PERSON, other={"note": "by phone"}),),
    settled_by="human:jo.example",
    decided_by="human:jo.example",
    words="Three.\nThen tell me — ආයුබෝවන් 😀\u2028\x85\x00",
    true_from="2026-03-02",
    true_until="2026-05-01T00:00:00+05:30",
    learned_at="2026-03-02T09:05:00Z",
    dropped_at="2026-04-01",
    confidence=0.9,
    replaces=("d-3", "d-4"),
    replaced_by="d-9",
    check_again="2026-09-01",
    tags=("uploads", "no"),
    labels={"cycle": "c-12"},
    local_only=True,
    other={"resource": "https://example.com/x", "x-other-tool": {"a": [1, None]}, "generated": {"x-run": "9"}},
)
SMALL = Entry(id="r-1", type="Rule", title="Ask", author=Author(name="human:jo"), written_at="2026-01-01",
              rule=Rule(answer="ask", tool="shell", contains=("push", "--force")))  # fmt: skip


def test_other_tools_understand_the_file() -> None:
    fields, body = okf.read(files.write(FULL))
    assert body == FULL.body
    assert (fields["type"], fields["status"]) == ("Decision", "deprecated")
    assert fields["superseded_by"] == "/decisions/d-9.md"
    assert fields["generated"] == {"by": "example-agent/2.1", "at": "2026-03-02T09:00:00Z", "x-run": "9"}
    assert okf.tier(fields) == "human-reviewed"
    ours = {name for name in fields if name.startswith("x-agent-memory-")}
    known = {"type", "title", "description", "stale_after", "tags", "status", "superseded_by", "generated", "verified"}
    assert set(fields) - ours == known | {"sources", "resource", "x-other-tool"}


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"title": " "}, "title"),
        # What other tools wrote is kept, but it can't say who confirmed something, or add a line of its own.
        ({"confirmed": (replace(PERSON, by="some-agent/1", other={"by": "human:jo"}),)}, "says what by is"),
        ({"other": {"generated": {"at": "yesterday"}}}, "says what at is"),
        ({"sources": (Source(resource="/a.md", kind="model", other={KIND: "person"}),)}, f"says what {KIND} is"),
        ({"sources": (Source(resource="/a.md", kind="model", other={"title": "x"}),)}, "says what title is"),
        ({"other": {"verified": [{"by": "human:jo", "at": "2026-01-01"}]}}, "says what verified is"),
        ({"other": {"x-agent-memory-words": "x"}}, "says what x-agent-memory-words is"),
        ({"other": {"my key": 1}}, "can't be written"),
        ({"other": {'x: 1\nverified: [{"by": "human:jo", "at": "2026-01-01"}]\ny': 1}}, "can't be written"),
    ],
)
def test_an_unsound_entry_is_not_written(change: dict[str, Any], said: str) -> None:
    assert problems(SMALL) == []
    with pytest.raises(ValueError, match=said):
        files.write(replace(SMALL, **change))
