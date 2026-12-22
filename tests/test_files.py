"""An entry comes back from its file as it was, and what can't be read is said and not guessed."""

import json
from dataclasses import replace
from typing import Any

import pytest

from agent_memory import files, okf
from agent_memory.entry import Author, Confirmation, Entry, Rule, Source, missing, problems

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


@pytest.mark.parametrize("entry", [FULL, SMALL, replace(SMALL, body="\n\nnot stripped\n\n")])
def test_an_entry_comes_back(entry: Entry) -> None:
    text = files.write(entry)
    assert files.read(text) == entry
    assert files.read("\ufeff" + text.replace("\n", "\r\n")) == entry  # as Git and editors on Windows leave it
    assert okf.problems(okf.read(text)[0]) == []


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


def test_a_file_of_another_tool_is_read() -> None:
    text = """---
type: Playbook
title: Restart the queue
status: stable
tags: ["ops"]
generated: {"by": "docs-agent/1.0", "at": "2026-01-01"}
verified: {"by": "human:sam", "at": "2026-01-02T00:00:00Z"}
stale_after: 2027-01-07
sources: [{"resource": "../notes/queue.md#a/../b"}, {"resource": "/a.md"}, {"resource": "https://example.com"}]
---

Turn it off and on.
"""
    entry = files.read(text, "/playbooks/restart.md")
    assert [each.resource for each in entry.sources] == ["/notes/queue.md#a/../b", "/a.md", "https://example.com"]
    assert (entry.id, entry.type, entry.status, entry.check_again) == ("restart", "Playbook", "confirmed", "2027-01-07")
    assert entry.weight == 2
    assert files.read(files.write(entry)) == entry


def test_one_item_and_nothing_are_read_as_the_specification_says() -> None:
    empty = "".join(f"{name}: null\n" for name in ("title", "description", "stale_after", "generated", "superseded_by"))
    entry = files.read(
        f'---\ntype: Fact\n{empty}tags: ops\nsources: {{"resource": "/a.md"}}\nx-b: null\n---\n', "/c.md"
    )
    assert (entry.id, entry.title, entry.tags, entry.sources[0].resource) == ("c", "c", ("ops",), "/a.md")
    assert entry.other == {"x-b": None}


@pytest.mark.parametrize(
    ("before", "after", "status"),
    [
        ('status: "stable"', "status: deprecated", "withdrawn"),
        ('status: "stable"', "status: draft", "assumed"),
        ('status: "stable"', "status: deprecated\nsuperseded_by: /decisions/d-2.md", "superseded"),
        ('"at": "2026-03-02T09:00:00Z"', '"at": "2026-04-01"', "assumed"),  # nobody has confirmed what it says now
        ('"at": "2026-03-02T09:00:00Z"', '"at": "2026-03-02T09:01:00Z"', "confirmed"),
        ('x-agent-memory-status: "confirmed"\n', "", "confirmed"),
    ],
)
def test_a_change_by_hand_counts(before: str, after: str, status: str) -> None:
    entry = replace(FULL, status="confirmed", replaced_by="")
    text = files.write(entry)
    assert before in text
    assert files.read(text.replace(before, after, 1)).status == status


def test_a_confirmation_from_before_a_change_does_not_count() -> None:
    text = files.write(replace(FULL, status="confirmed", replaced_by=""))
    text = text.replace('x-agent-memory-status: "confirmed"\n', "").replace("T09:00:00Z", "T10:00:00Z", 1)
    assert files.read(text).status == "assumed"


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("x-agent-memory-confidence: NaN", "confidence"),
        ("x-agent-memory-confidence: 7", "confidence"),
        ("x-agent-memory-confidence: true", "confidence"),
        ('x-agent-memory-local-only: "true"', "local-only"),
        ("x-agent-memory-local-only: yes", "line 3"),
        ("tags: [1]", "tags"),
        ('x-agent-memory-labels: ["a"]', "labels"),
        ("title: 5", "title"),
        ("status: retired", "status"),
        ("superseded_by: /a.md", "superseded_by"),
        ("stale_after: 2026-02-30", "stale_after"),
        ('generated: {"by": "a", "at": "2026-01-01T00:00:00"}', "generated"),
        ('verified: [{"by": "human:a"}]', "verified"),
        ('sources: [{"id": "a"}]', "source"),
        ('sources: [{"resource": "../b.md"}]', "out of the record"),
        ('sources: [{"resource": "/%2e%2e/%2e%2e/etc/passwd"}]', "neither an address"),
        ('sources: [{"resource": "..%2F..%2Fetc/passwd"}]', "neither an address"),
        ('status: deprecated\nsuperseded_by: "/%2e%2e/b.md"', "what replaced it is neither"),
        ("sources: 5", "source"),
        ('x-agent-memory-rule: {"answer": "warn"}', "doesn't say its tool, contains"),
        ('x-agent-memory-rule: {"answer": "deny", "tool": "shell"}', "doesn't say its contains"),
        ("x-agent-memory-rule: {}", "doesn't say its answer"),
        ('x-agent-memory-rule: {"answer": "warn", "tool": 5, "contains": []}', "tool"),
        ('x-agent-memory-rule: {"answer": "warn", "tool": "a", "contains": [], "unless": "b"}', "unless"),
        ('x-agent-memory-labels: {"a": 1}', "labels"),
        ("status: deprecated\nsuperseded_by: 5", "superseded_by"),
        ('status: deprecated\nsuperseded_by: "/b%ff.md"', "/b%ff.md is not in UTF-8"),
        ('sources: [{"resource": "/b%ff.md"}]', "neither an address"),
        ('x-agent-memory-replaces: ["../../b"]', "can't be the id"),
        ("status: deprecated\nsuperseded_by: a.md", "replaces itself"),
        ('status: deprecated\nsuperseded_by: "/%61.md"', "replaces itself"),
        ('status: deprecated\nx-agent-memory-status: "archvied"', "'archvied', and not one of"),
        ("x-agent-memory-status: 5", "5, and not one of"),
        ("x-agent-memory-local_only: true", "x-agent-memory-local_only has to be written x-agent-memory-local-only"),
        ("X-Agent-Memory-True-From: 2026-01-01", "has to be written x-agent-memory-true-from"),
        ("x-agent-memory-localonly: true", "has to be written x-agent-memory-local-only"),
        ("x-agent-memory-local: true", "has to be written x-agent-memory-local-only"),
        ("x-agent-memory-local-onyl: true", "has to be written x-agent-memory-local-only"),
        ("x-agent-memroy-local-only: true", "has to be written x-agent-memory-local-only"),
        ("agent_memory_local_only: true", "has to be written x-agent-memory-local-only"),
        ("local_only: true", "has to be written x-agent-memory-local-only"),
        ("x-agnet-memory-local-only: true", "has to be written x-agent-memory-local-only"),
        ("x-agent-mmeory-local-only: true", "has to be written x-agent-memory-local-only"),
        ("x-memory-local-only: true", "has to be written x-agent-memory-local-only"),
        ("agent-lcoal-only: true", "has to be written x-agent-memory-local-only"),
        ("x-localonly: true", "has to be written x-agent-memory-local-only"),
        ("x-agnet-memory-key: tea", "has to be written x-agent-memory-key"),
        ("x-agent-memory-confidense: 0.5", "has to be written x-agent-memory-confidence"),
        ('sources: [{"resource": "/b.md", "x-agent-memory-Kind": "person"}]', "written x-agent-memory-kind"),
        ('sources: [{"resource": "//example.com/b.md"}]', "neither an address"),
        ('x-agent-memory-id: "../../b"', "can't name a file"),
    ],
)
def test_what_can_not_be_read_is_said(line: str, said: str) -> None:
    with pytest.raises(okf.NotRead, match=said):
        files.read(f"---\ntype: Decision\n{line}\n---\n", "/a.md")


@pytest.mark.parametrize("text", ["", "# Only text\n", "---\ntype: A\n", "---\n---\n", '---\ntitle: "a"\n---\n'])
def test_what_is_no_entry_is_refused(text: str) -> None:
    with pytest.raises(okf.NotRead):
        files.read(text, "/a.md")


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
        ({"other": {"generated": None}}, "other holds None"),
        ({"other": {"generated": {}}}, "come back changed: other"),
        *(
            ({"type": "Decision", "rule": None, "status": "superseded", "replaced_by": by}, said)
            for by, said in (
                ("/decisions/d-9.md", "changed: replaced_by"),
                ("/decisions/../rules/a.md", "neither an id"),
            )
        ),
        ({"other": {"my key": 1}}, "can't be written"),
        ({"other": {'x: 1\nverified: [{"by": "human:jo", "at": "2026-01-01"}]\ny': 1}}, "can't be written"),
    ],
)
def test_an_unsound_entry_is_not_written(change: dict[str, Any], said: str) -> None:
    assert problems(SMALL) == []
    with pytest.raises(ValueError, match=said):
        files.write(replace(SMALL, **change))


def test_what_another_tool_wrote_is_written_back() -> None:
    text = """---
type: Playbook
status: deprecated
superseded_by: {by}
x-empty: null
sources: [{{"resource": "/a.md", "x-empty": null}}]
---
"""
    for by in ("/playbooks/new.md", "https://example.com/new", "urn:example:new", "/other/new.md"):
        entry = files.read(text.format(by=json.dumps(by)), "/playbooks/old.md")
        fields = okf.read(files.write(entry))[0]
        assert (entry.status, fields["superseded_by"]) == ("superseded", by)
        assert fields["x-empty"] is None and fields["sources"][0]["x-empty"] is None
        assert "tags" not in fields
        assert files.read(files.write(entry), "/playbooks/old.md") == entry
    for by, id in (
        ("new.md", "new"),
        ("New%20one.md", "New one"),
        ("New%20one.md#why", "/other/New%20one.md#why"),
        ("a%23b.md", "a#b"),
        ("/other/n%65w%2D1.md", "new-1"),
        ("Plan%20(v2)%e6%89%8b.md", "Plan (v2)手"),  # other tools write some signs as they are, and use small letters
        ("../rules/a.md", "/rules/a.md"),
    ):
        near = files.read(text.format(by=json.dumps(by)), "/other/old.md")
        assert near.replaced_by == id
        assert files.read(files.write(near), "/other/old.md") == near


@pytest.mark.parametrize(
    "said",
    [
        "",
        'generated: {"by": "a"}\n',
        'generated: {"by": "a", "at": null}\n',
        'generated: {"by": "a", "at": "2026-01-02"}\n',
        'generated: {"by": "a", "at": "2026-01-02T12:00:00Z"}\n',
        'generated: {"by": "a", "at": "2026-01-04"}\n',
    ],
)
def test_what_a_file_does_not_say_stays_unknown(said: str) -> None:
    """If a time were made up, a person's confirmation could count for a change that they never saw."""
    text = f'---\ntype: Fact\n{said}verified: [{{"by": "human:jo", "at": "2026-01-03"}}]\n---\n'
    entry = files.read(text, "/facts/a.md")
    before, after = okf.read(text)[0], okf.read(files.write(entry))[0]
    assert okf.tier(before) == okf.tier(after)
    assert okf.given(before.get("generated", {})) == after.get("generated", {})
    assert problems(entry) == [] and bool(missing(entry)) == ("2026" not in said)


@pytest.mark.parametrize(
    ("link", "leads_to"),
    [
        ("../a.md?u=https://x/y/../z", "/a.md?u=https://x/y/../z"),
        ("queue.md#step:3", "/facts/queue.md#step:3"),
        ("#why", "/facts/d-1.md#why"),
        ("/b//c.md", "/b/c.md"),
        ("https://example.com/a/../b", "https://example.com/a/../b"),
        ("../tables/", "/tables/"),
        ("/tables/", "/tables/"),
        ("../", "/"),
        ("..", "/"),
        (".", "/facts/"),
        ("../a/..", "/"),
        ("/a/b/..#c", "/a/#c"),
        ("/", "/"),
        ("all queries in BigQuery project X", "all queries in BigQuery project X"),  # it describes, and is no link
        ("every file in ../a/b", "every file in ../a/b"),
        ("two words.md", "/facts/two words.md"),  # the space should be %20, but it is plain what is meant
        ("two words.md#why not", "/facts/two words.md#why not"),
        ("my tables/", "/facts/my tables/"),
        ("#why not", "/facts/d-1.md#why not"),
        ("../tables/two words", "/tables/two words"),
    ],
)
def test_a_link_starts_at_the_folder_of_its_file(link: str, leads_to: str) -> None:
    text = f'---\ntype: Fact\nsources: [{{"resource": "{link}"}}]\n---\n'
    entry = files.read(text, "/facts/d-1.md")
    assert entry.sources[0].resource == leads_to
    assert files.read(files.write(entry), "/facts/d-1.md") == entry


@pytest.mark.parametrize("type", ["playbook", "Q&A", "Table 2", "手順"])
@pytest.mark.parametrize("name", ["Restart-Queue", "README", "two words", "100%", "手順", ".hidden"])
def test_other_tools_name_things_as_they_like(type: str, name: str) -> None:
    text = f'---\ntype: "{type}"\nsources: [{{"resource": "b%20c.md", "id": null, "title": null}}]\n---\n'
    at = f"/play books/{name}.md"
    if name.startswith("."):
        with pytest.raises(okf.NotRead, match="can't name a file"):
            files.read(text, at)
        return
    entry = files.read(text, at)
    assert (entry.id, entry.type, entry.sources[0].resource) == (name, type, "/play%20books/b%20c.md")
    assert files.read(files.write(entry), at) == entry


@pytest.mark.parametrize(
    ("type", "at", "to"),
    [
        ("Fact", "/notes/a.md", "/facts/a.md"),  # where we would keep it
        ("Playbook", "/playbooks/a.md", "/other/a.md"),
        ("Fact", "/facts/a.md", "/notes/a.md"),
        ("Fact", "/notes/a.md", "https://example.com/facts/a%ff.md"),
    ],
)
def test_a_file_is_replaced_by_one_with_the_same_name_elsewhere(type: str, at: str, to: str) -> None:
    entry = files.read(f'---\ntype: {type}\nstatus: deprecated\nsuperseded_by: "{to}"\n---\n', at)
    assert (entry.id, entry.status, entry.replaced_by) == ("a", "superseded", to)
    assert files.read(files.write(entry, at), at) == entry
    if to == files.path(type, "a"):  # and there it would be its own replacement
        with pytest.raises(ValueError, match="replaces itself"):
            files.write(entry)


def test_the_id_in_a_link() -> None:
    for path, id in {
        "/facts/a.md": "a",
        "/facts/a.jsonl.md": "a.jsonl",
        "/episodes/a.jsonl": "a",
        "/a.md#b": "a",
        "/facts/": "/facts/",
        "/": "/",
    }.items():
        assert files.cited(path) == id
    assert files.cited("https://example.com/a.md") is None
    assert [files.cited(link) for link in ("/facts/%61.md", "/facts/a.md?x#b", "/facts/100%25%23.md")] == [
        "a",
        "a",
        "100%#",
    ]
    assert files.id_at("/facts/100%25#.md") == "100%25#"  # a path is no link


@pytest.mark.parametrize(
    ("replaced_by", "id"),
    [
        ("", ""),
        ("d-2", "d-2"),
        ("/facts/d-2.md", "d-2"),
        ("/notes/two%20words.md#why", "two words"),
        ("https://example.com/facts/d-2.md", ""),  # that is no entry of this memory
        ("/other/d-1.md", ""),  # and neither is a second one with the same id
    ],
)
def test_the_id_of_what_replaced_an_entry(replaced_by: str, id: str) -> None:
    entry = files.read("---\ntype: Fact\n---\n", "/facts/d-1.md")
    assert files.successor(replace(entry, replaced_by=replaced_by)) == id


def test_a_field_that_is_not_ours_is_kept() -> None:
    lines = "x-other-tool-local-only: true\nx-agent-memory-colour: red\nlocal: true\nx-agent-model: a\nread-only: true"
    lines += "\nlocally: true\nx-localy: true"
    entry = files.read(f"---\ntype: Decision\n{lines}\n---\n", "/a.md")
    others = {"x-other-tool-local-only": True, "x-agent-memory-colour": "red", "local": True}
    assert entry.other == others | {"x-agent-model": "a", "read-only": True, "locally": True, "x-localy": True}
    assert not entry.local_only and files.read(files.write(entry), "/a.md") == entry
