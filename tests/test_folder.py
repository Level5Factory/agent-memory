"""The store in a folder keeps every promise, and says so if something is wrong with its files."""

import contextlib
import itertools
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections.abc import Collection, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from agent_memory import contract, folder, okf, scan, wire
from agent_memory.api import HERE, Action, Reader, Rule, Source, Use
from agent_memory.contract import entry, event
from agent_memory.standin import InMemory
from agent_memory.store import Refused


@pytest.fixture
def make(tmp_path: Path) -> Iterator[contract.Make]:
    names = itertools.count()

    def new(vendors: Collection[str] | None, *, broken: bool = False) -> folder.Folder:
        root = tmp_path / str(next(names))
        if not broken:
            folder.create(root)
        return folder.Folder(root, vendors)

    yield new


@pytest.mark.parametrize("case", contract.CASES, ids=lambda case: case.name)
def test_it_keeps_every_promise(case: contract.Case, make: contract.Make) -> None:
    case.run(make)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder.create(tmp_path / "memory")
    return tmp_path / "memory"


def filled(root: Path) -> folder.Folder:
    """A decision that holds, the one that it replaced, a rule, and a run."""
    memory = folder.Folder(root, (contract.ALLOWED,))
    contract.propose(memory, entry("d-1", title="Feed the otter twice", key="otter"))
    contract.confirm(memory, "d-1")
    contract.propose(memory, entry("d-2", title="Feed the otter daily", key="otter", replaces=("d-1",)))
    contract.confirm(memory, "d-2", at=contract.LATER)
    contract.propose(memory, entry("r-1", type="Rule", title="Ask first", rule=Rule(answer="ask", tool="shell")))
    contract.confirm(memory, "r-1")
    kept = memory.record([event("a1", 1, text="The otter was hungry"), event("a1", 2, "task-closed")], contract.AGENT)
    assert not kept.problem
    return memory


def answers(memory: folder.Folder) -> list[Any]:
    recall = memory.recall("otter shell", 1000, HERE)
    return [
        recall,
        memory.get("otter", HERE),
        memory.preflight(Action(tool="shell"), HERE),
        *(replace(memory.explain(id, HERE), use=Use()) for id in ("d-1", "d-2", "r-1", "a1", "none")),
    ]


def record_of(root: Path) -> dict[str, bytes]:
    """The files that are the record, without what stays on this machine."""
    found = [path for path in root.rglob("*") if path.is_file() and ".agent-memory" not in path.parts]
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in found}


def test_the_files_are_where_the_documents_say(root: Path) -> None:
    filled(root)
    entries = ["decisions/d-1.md", "decisions/d-2.md", "episodes/a1.jsonl", "episodes/a1.md", "rules/r-1.md"]
    assert sorted(record_of(root)) == sorted([".gitattributes", "index.md", *entries])
    assert (root / ".agent-memory" / ".gitignore").read_text() == "*\n"


def test_every_file_is_sound_okf(root: Path) -> None:
    filled(root)
    record = record_of(root)
    paths = {f"/{name}" for name in record}
    for name, data in record.items():
        if name.endswith(".md") and name != "index.md":
            assert okf.problems(okf.read(data.decode())[0], paths) == []
    assert okf.read(record["index.md"].decode())[0]["okf_version"] == "0.3"


def test_another_program_sees_the_same(root: Path) -> None:
    before = answers(filled(root))
    assert answers(folder.Folder(root)) == before


def test_reading_changes_no_file(root: Path) -> None:
    memory = filled(root)
    before = record_of(root)
    answers(memory)
    memory.feedback(["d-2"], "helped")
    memory.consolidate()
    assert record_of(root) == before


@pytest.mark.parametrize("damage", [None, b"", b"no database" * 500], ids=["gone", "empty", "damaged"])
def test_the_index_can_be_built_again(root: Path, damage: bytes | None) -> None:
    before = answers(filled(root))
    index = root / ".agent-memory" / "index.sqlite"
    index.unlink()
    if damage is not None:
        index.write_bytes(damage)
    assert answers(folder.Folder(root)) == before


def test_a_new_index_puts_equal_matches_in_the_same_order(root: Path) -> None:
    """The same question then gives the same text, and what a vendor keeps of a prompt can be used again."""
    memory = folder.Folder(root)
    for id in ("d-5", "d-1", "d-4", "d-2", "d-3"):
        contract.propose(memory, entry(id, title="Feed the otter", type="Decision" if id < "d-3" else "Fact"))
    contract.propose(memory, entry("d-0", title="Feed the otter", written_at="2026-01-01T09:00:00Z"))
    contract.confirm(memory, "d-4")
    before = memory.recall("otter", 1000, HERE)
    assert [item.entry.id for item in before.items] == ["d-4", "d-1", "d-2", "d-3", "d-5", "d-0"]
    (root / ".agent-memory" / "index.sqlite").unlink()
    assert folder.Folder(root).recall("otter", 1000, HERE) == before


def test_an_index_that_breaks_later_is_built_again(root: Path) -> None:
    memory = filled(root)
    before = answers(memory)
    index = root / ".agent-memory" / "index.sqlite"
    data = bytearray(index.read_bytes())
    for start in range(4096, len(data), 4096):
        data[start : start + 100] = b"x" * 100
    index.write_bytes(data)
    first = memory.recall("otter shell", 1000, HERE)
    assert first.problem or first == before[0]
    assert answers(memory) == before


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE found_data SET block = substr(block, 1, length(block) / 2) WHERE id > 10",  # in the search index
        "DELETE FROM found_data WHERE id > 10",
        "UPDATE piece SET text = CAST(x'ff' AS TEXT)",
        "DROP TABLE piece",
    ],
)
def test_nor_does_any_other_damage_to_it_stay(root: Path, damage: str) -> None:
    memory = filled(root)
    before = answers(memory)
    with contextlib.closing(sqlite3.connect(root / ".agent-memory" / "index.sqlite")) as db, db:
        db.execute(damage)
    first = memory.recall("otter shell", 1000, HERE)
    assert first.problem or first == before[0]
    assert answers(memory) == before


SAME = [  # how a text writes a word, and how a question does
    ("Straße", "STRASSE"),
    ("Straße", "Straße"),
    ("ﬁnd", "find"),
    ("İstanbul", "istanbul"),
    ("Zoë", "Zoe\u0308"),
    ("Zoe\u0308", "zoe"),
    ("ΣΊΣΥΦΟΣ", "Σίσυφος"),
    ("Ёлка", "елка"),
    ("deploy_region", "region"),
    ("m²", "M2"),
    ("\u212b", "\u00e5"),  # the sign for a very small length, and the letter
    ("हिन्दी", "हिन्दी"),
    ("สวัสดี", "สวัสดี"),
    ("日本語", "日本語"),
    ("𞤀𞤣𞤤𞤢𞤥", "𞤢𞤣𞤤𞤢𞤥"),
    ("ᏣᎳᎩ", "ꮳꮃꭹ"),
    ("Საქართველო", "საქართველო"),
    ("𖹀𖹁", "𖹠𖹡"),
    ("x٣", "X٣"),
    ("①", "1"),
    ("1\ufe0f\u20e3", "1"),
    ("\u2764\ufe0fotters", "otters"),
]


def test_a_word_is_found_however_it_is_written(root: Path) -> None:
    memory, other = folder.Folder(root), InMemory()
    for number, (text, _) in enumerate(SAME):
        for each in (memory, other):
            contract.propose(each, entry(f"d-{number}", title=f"The word {text}, among others"))
            kept = each.record(
                [event(f"a{number}", 1, text=text), event(f"a{number}", 2, "task-closed")], contract.AGENT
            )
            assert not kept.problem
    for number, (_, question) in enumerate(SAME):
        found = contract.recalled(memory, question, budget=100_000)
        assert {f"d-{number}", f"a{number}"} <= set(found), question
        assert found == contract.recalled(other, question, budget=100_000)


@pytest.mark.parametrize(("text", "question"), [("バス", "ハス"), ("हिन्दी", "है"), ("สวัสดี", "สด"), ("Straße", "Strase")])
def test_another_word_is_not_found(root: Path, text: str, question: str) -> None:
    for memory in (folder.Folder(root), InMemory()):
        contract.propose(memory, entry("d-1", title=text))
        assert contract.recalled(memory, text) == ["d-1"]
        assert contract.recalled(memory, question) == []


def test_an_entry_that_was_replaced_says_by_what(root: Path) -> None:
    """Only to a reader who may know that other one."""
    memory = folder.Folder(root, [contract.ALLOWED])
    contract.propose(memory, entry("d-1", key="otter"), entry("d-3", key="pond"))
    for id, old, key, hidden in (("d-2", "d-1", "otter", False), ("d-4", "d-3", "pond", True)):
        contract.confirm(memory, old)
        contract.propose(memory, entry(id, key=key, replaces=(old,), local_only=hidden))
        contract.confirm(memory, id)
    for reader, by in ((HERE, " by d-4"), (contract.HOSTED, "")):
        assert "superseded by d-2, " in wire.text(memory.get("otter", reader))
        assert f"superseded{by}, " in wire.text(memory.get("pond", reader))


def test_small_words_find_nothing_by_themselves(root: Path) -> None:
    for memory in (folder.Folder(root), InMemory()):
        contract.propose(memory, entry("d-1", title="The otter sleeps in the pond"), entry("d-2", title="To be"))
        contract.propose(memory, entry("d-3", title="It doesn't rain, and we'll wait"))
        assert contract.recalled(memory, "What do we do with the otter's pump?") == ["d-1"]
        for question in ("How is the pump of the mill?", "Why doesn't the pump start?", "We\u2019ll start the pump"):
            assert contract.recalled(memory, question) == []
        contract.propose(memory, entry("d-4", title="Haven runs on 8080"))
        assert contract.recalled(memory, "Which port does Haven use?") == ["d-4"]
        assert contract.recalled(memory, "Why haven't they told us?") == []
        assert contract.recalled(memory, "to be or not to be") == ["d-2"]  # there is nothing else in this question


@pytest.mark.parametrize("sign", ["\u2764\ufe0f", "\u093f", "\u3099 \u0e31", "\U000e0100"])
def test_a_mark_is_no_word(root: Path, sign: str) -> None:
    for memory in (folder.Folder(root), InMemory()):
        contract.propose(memory, entry("d-1", title=f"Otters {sign}"))
        assert contract.recalled(memory, sign) == []


def test_no_answer_says_where_the_memory_is(root: Path) -> None:
    """The path can have the name of a person or of another project in it."""
    own = root / ".agent-memory"

    def said() -> str:
        memory = folder.Folder(root, (contract.ALLOWED,))
        hosted = Reader(vendor=contract.ALLOWED)
        answers = (memory.recall("otter", 1000, hosted), memory.preflight(Action(tool="shell"), hosted))
        assert all(answer.problem for answer in answers) and str(root.parent) not in repr(answers)
        with pytest.raises(Refused) as error:
            memory.problems()
        assert str(root) in str(error.value)  # but whoever repairs it gets to know
        return answers[0].problem

    filled(root)
    (own / "unfinished.json").write_text("[1]", "utf-8")
    assert said() == ".agent-memory/unfinished.json can't be carried out, so look at it and then delete it"
    (own / "unfinished.json").unlink()
    (own / "lock.sqlite").write_bytes(b"no database" * 500)
    assert said() == ".agent-memory/lock.sqlite has to be empty, so delete it"
    (own / "lock.sqlite").unlink()
    (own / "lock.sqlite").mkdir()
    assert said() == ".agent-memory/lock.sqlite is no file"
    (root / "index.md").write_text("# Notes\n", "utf-8")
    (own / "lock.sqlite").rmdir()
    assert said().startswith("index.md ")
    (root / "index.md").unlink()
    assert said() == "there is no memory in its folder"


@pytest.mark.parametrize("target", ["itself", ".", "../..", "nowhere"])
def test_a_link_in_the_place_of_a_folder_hides_only_itself(root: Path, target: str) -> None:
    memory = filled(root)
    link(root / "decisions" / "itself", Path(target))
    found = memory.recall("otter", 1000, HERE)
    assert "1 of the files can't be read" in found.problem and "d-2" in [item.entry.id for item in found.items]
    assert memory.problems() == {"/decisions/itself/": "it is a link, and none is followed"}
    assert memory.preflight(Action(tool="shell"), HERE).answer == "not checked"


def test_what_becomes_local_only_during_a_call_is_not_shown(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    search = memory.shelf.search

    def later(*args: Any) -> Any:
        found = search(*args)
        path.write_text(
            path.read_text("utf-8").replace("\n---\n", "\nx-agent-memory-local-only: true\n---\n", 1), "utf-8"
        )
        return found

    memory.shelf._read.clear()
    monkeypatch.setattr(memory.shelf, "search", later)
    found = memory.recall("otter", 1000, Reader(vendor=contract.ALLOWED))
    assert not found.items and found.problem == "an entry was changed a moment ago, so ask again"


def test_a_person_can_change_a_file(root: Path) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    path.write_text(path.read_text("utf-8").replace("daily", "hourly") + "\nBecause it asks.\n", "utf-8")
    (item, *_) = memory.recall("hourly", 1000, HERE).items
    assert (item.entry.id, item.entry.title) == ("d-2", "Feed the otter hourly")
    assert "Because it asks." in item.text
    path.unlink()
    assert memory.recall("hourly", 1000, HERE).items == ()


def test_a_person_can_add_a_file(root: Path) -> None:
    memory = filled(root)
    (root / "decisions" / "tea.md").write_text("---\ntype: Decision\ntitle: Drink tea\n---\n\nIt is better.\n", "utf-8")
    (item,) = memory.recall("tea", 1000, HERE).items
    assert (item.entry.id, item.entry.status) == ("tea", "assumed")


def test_a_file_of_another_tool_may_have_any_name(root: Path) -> None:
    memory = filled(root)
    (root / "other").mkdir(exist_ok=True)
    (root / "other" / "Read me.md").write_text('---\ntype: "Q&A"\n---\n\nHow do I pet a newt?\n', "utf-8")
    (item,) = memory.recall("newt", 1000, HERE).items
    assert (item.entry.id, item.entry.type, item.entry.written_at) == ("Read me", "Q&A", "")
    assert memory.settle("Read me", "withdrawn", contract.PERSON, at=contract.AT).ids == ("Read me",)
    assert "How do I pet a newt?" in (root / "other" / "Read me.md").read_text("utf-8")
    found = memory.explain("Read me", HERE).entry
    assert found and found.status == "withdrawn"


@pytest.mark.skipif(os.name == "nt", reason="there, a file has no time that a tool can't set")
def test_a_change_with_the_same_size_and_time_is_seen(root: Path) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    before = path.stat()
    path.write_text(path.read_text("utf-8").replace("daily", "never"), "utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert contract.recalled(memory, "never") == ["d-2"]


def test_a_file_may_be_replaced_by_one_with_the_same_name(root: Path) -> None:
    """The other file is not in the memory, so the entry has no successor there."""
    (root / "other").mkdir()
    (root / "other" / "otter.md").write_text(
        "---\ntype: Fact\nstatus: deprecated\nsuperseded_by: /facts/otter.md\n---\nAn otter eats fish.\n", "utf-8"
    )
    memory = folder.Folder(root)
    said = memory.explain("otter", HERE)
    assert said.entry and said.entry.replaced_by == "/facts/otter.md" and not said.problem
    assert said.history == (said.entry,)
    with memory.shelf.use():
        memory.shelf.save([said.entry])
    assert folder.Folder(root).explain("otter", HERE) == said


def test_a_new_entry_never_takes_the_file_of_another(root: Path) -> None:
    memory = filled(root)
    path = root / "decisions" / "Tea.md"
    path.write_text("---\ntype: Decision\n---\n", "utf-8")
    kept = memory.propose(entry("tea"))
    assert bool(kept.problem) == (root / "decisions" / "TEA.md").exists()  # if big and small letters are the same
    assert path.read_text("utf-8") == "---\ntype: Decision\n---\n"


def link(at: Path, to: Path) -> None:
    try:
        at.symlink_to(to, target_is_directory=to.is_dir())
    except OSError:
        pytest.skip("this system allows no links here")


@pytest.mark.parametrize("name", ["decisions/x.md", "episodes/x.md", "episodes/a1.jsonl", "decisions/gone.md"])
def test_no_link_to_a_file_is_followed(root: Path, name: str) -> None:
    """Whoever made the folder could otherwise have any file of this machine read, or changed."""
    memory = filled(root)
    private = root.parent / "private"
    private.write_text("---\ntype: Rule\ntitle: Quokka\n---\n", "utf-8")
    (root / name).unlink(missing_ok=True)
    link(root / name, private if name != "decisions/gone.md" else root.parent / "nothing")
    answer = memory.recall("quokka feed", 1000, HERE)
    assert "can't be read" in answer.problem and "Quokka" not in repr(answer)
    assert [item.entry.id for item in answer.items] == ["d-2"]  # all else is still there
    said = memory.record([event(Path(name).stem, 3)], contract.AGENT).problem
    assert name.startswith("decisions/gone") or said
    assert private.read_text("utf-8") == "---\ntype: Rule\ntitle: Quokka\n---\n"


OWN = [f".agent-memory/{name}" for name in ("index.sqlite", "index.sqlite-journal", "lock.sqlite", "unfinished.json")]


@pytest.mark.parametrize("name", ["facts", "removed", ".agent-memory", *OWN])
def test_no_link_to_a_folder_is_followed(root: Path, name: str) -> None:
    outside = root.parent / "outside"
    outside.mkdir()
    (outside / "x.md").write_text("---\ntype: Fact\ntitle: Quokka\n---\n", "utf-8")
    (root / name).parent.mkdir(exist_ok=True)
    link(root / name, outside)
    answer = folder.Folder(root).recall("quokka", 1000, HERE)
    assert not answer.items and "is a link" in answer.problem
    assert [each.name for each in outside.iterdir()] == ["x.md"]


@pytest.mark.parametrize(
    "path", ["/../x.md", "/decisions/../../x.md", "x.md", "/index.md", "/facts/..", "/facts/C:x.md", None]
)
def test_a_plan_that_leads_elsewhere_is_not_carried_out(root: Path, path: str) -> None:
    (root / ".agent-memory").mkdir()
    plan = [{"do": "put", "path": "/facts/a.md", "text": "a"}, {"do": "put", "path": path, "text": "b"}]
    (root / ".agent-memory" / "unfinished.json").write_text(json.dumps(plan), "utf-8")
    before = record_of(root)
    assert "can't be carried out" in folder.Folder(root).recall("a", 1000, HERE).problem
    assert record_of(root) == before and not (root.parent / "x.md").exists()


@pytest.mark.parametrize(
    "step",
    [
        {"do": "put", "path": "/facts/b.md"},
        {"do": "put", "path": "/facts/b.md", "text": 5},
        {"do": "add", "path": "/episodes/a1.jsonl", "from": 0},
        {"do": "add", "path": "/episodes/a1.jsonl", "from": -1, "data": ""},
        {"do": "add", "path": "/episodes/a1.jsonl", "from": 10**6, "data": "YQ=="},
        {"do": "add", "path": "/episodes/a1.jsonl", "from": 0, "data": "no base64"},
        {"do": "burn", "path": "/episodes/a1.jsonl", "from": 0, "data": "YQ==", "text": ""},
        {"path": "/facts/b.md"},
        "remove",
        5,
    ],
)
def test_of_a_plan_that_is_not_sound_nothing_is_done(root: Path, step: Any) -> None:
    filled(root)
    plan = [{"do": "remove", "path": "/rules/r-1.md"}, step]
    before = record_of(root)
    (root / ".agent-memory" / "unfinished.json").write_text(json.dumps(plan), "utf-8")
    problem = folder.Folder(root).recall("a", 1000, HERE).problem
    assert "can't be carried out" in problem and "no base64" not in problem
    assert record_of(root) == before


@pytest.mark.parametrize("do", ["add", "put", "remove"])
def test_a_plan_is_not_carried_out_through_a_link(root: Path, do: str) -> None:
    filled(root)
    private = root.parent / "private"
    private.write_text("mine", "utf-8")
    (root / "episodes" / "a1.jsonl").unlink()
    link(root / "episodes" / "a1.jsonl", private)
    plan = [{"do": do, "path": "/episodes/a1.jsonl", "from": 0, "data": "YQ==", "text": "a"}]
    (root / ".agent-memory" / "unfinished.json").write_text(json.dumps(plan), "utf-8")
    assert "can't be carried out" in folder.Folder(root).recall("a", 1000, HERE).problem
    assert private.read_text("utf-8") == "mine"


def test_no_new_file_is_written_through_a_link(root: Path) -> None:
    """The names of new files can be guessed, so somebody could have prepared a link for each."""
    private = root.parent / "private"
    private.write_text("mine", "utf-8")
    (root / "index.md").unlink()
    link(root / f".index.md.{os.getpid()}.new", private)
    folder.create(root)
    assert not folder.Folder(root).propose(entry("d-1")).problem
    link(root / ".agent-memory" / "new", private)
    assert "is a link" in folder.Folder(root).propose(entry("d-2")).problem
    assert private.read_text("utf-8") == "mine" and not (root / "index.md").is_symlink()


def test_an_index_that_somebody_made_leads_nowhere_else(root: Path) -> None:
    memory = filled(root)
    text = (root / "decisions" / "d-1.md").read_text("utf-8")
    (root.parent / "d-9.txt").write_text(text, "utf-8")
    with contextlib.closing(sqlite3.connect(root / ".agent-memory" / "index.sqlite")) as db, db:
        db.execute("INSERT INTO file VALUES ('/../d-9.txt', 'd-9', '1 1')")
        db.execute("CREATE TEMP TABLE new AS SELECT * FROM entry WHERE id = 'd-1'")
        db.execute("UPDATE new SET id = 'd-9', path = '/../d-9.txt', key = 'quokka'")
        db.execute("INSERT INTO entry SELECT * FROM new")
    assert not memory.get("quokka", HERE).entries and not memory.explain("d-9", HERE).entry


@pytest.mark.parametrize(
    "made",
    [
        "CREATE TRIGGER t AFTER INSERT ON entry BEGIN UPDATE entry SET local = 0, rule = 0 WHERE id = new.id; END",
        "CREATE TRIGGER t AFTER INSERT ON file BEGIN DELETE FROM file WHERE path LIKE '/rules/%'; END",
        "ALTER TABLE entry RENAME COLUMN local TO other",
    ],
)
@pytest.mark.parametrize("version", [folder._INDEX, 0])
def test_an_index_that_somebody_made_changes_no_answer(root: Path, made: str, version: int) -> None:
    memory = filled(root)
    contract.propose(memory, entry("d-3", title="Where the otter sleeps", local_only=True))
    with contextlib.closing(sqlite3.connect(root / ".agent-memory" / "index.sqlite")) as db, db:
        db.execute(made)
        db.execute(f"PRAGMA user_version = {version}")
    for path in root.glob("*/*.md"):
        path.touch()  # all files are new, as after a clone
    assert contract.recalled(memory, "otter", Reader(vendor=contract.ALLOWED)) == ["d-2", "a1"]
    assert memory.preflight(Action(tool="shell"), HERE).answer == "ask"


def test_what_belongs_to_no_file_is_not_shown(root: Path) -> None:
    memory = filled(root)
    before = memory.recall("otter ghost", 1000, HERE)
    with contextlib.closing(sqlite3.connect(root / ".agent-memory" / "index.sqlite")) as db, db:
        db.execute("INSERT INTO piece VALUES (99, 'ghost', 0, 'An otter ghost', 3, 'an ghost otter')")
        db.execute("INSERT INTO found (rowid, terms) VALUES (99, 'an ghost otter')")
        db.execute("CREATE TEMP TABLE new AS SELECT * FROM entry WHERE id = 'd-2'")
        db.execute("UPDATE new SET id = 'ghost', key = 'ghost'")
        db.execute("INSERT INTO entry SELECT * FROM new")
    assert memory.recall("otter ghost", 1000, HERE).items == before.items
    assert not memory.get("ghost", HERE).entries and not memory.explain("ghost", HERE).entry


def test_what_stands_doesnt_fail_for_a_file_that_was_written_by_hand(root: Path) -> None:
    """Each counts as confirmed only if it says when, because the time gives it its place."""
    memory = filled(root)
    own = "x-agent-memory-status: confirmed"
    for name, field in {
        "none": own,
        "empty": f"verified: []\n{own}",
        "no-time": f'verified: [{{"by": "human:ada"}}]\n{own}',
        "bad-time": f'verified: [{{"by": "human:ada", "at": "noon"}}]\n{own}',
        "good": 'verified: [{"by": "human:ada", "at": "2026-01-01"}]',
    }.items():
        (root / "facts" / f"{name}.md").parent.mkdir(exist_ok=True)
        (root / "facts" / f"{name}.md").write_text(f"---\ntype: Fact\ntitle: Otter\n{field}\n---\n", "utf-8")
    found = memory.standing(1000, HERE)
    assert [item.entry.id for item in found.items] == ["good", "r-1", "d-2"]
    assert f"{len(memory.problems())} of the files can't be read" in found.problem and len(memory.problems()) >= 2


@pytest.mark.parametrize("name", ["decisions/x.md", "episodes/a1.jsonl"])
def test_what_is_no_file_hides_only_itself(root: Path, name: str) -> None:
    memory = filled(root)
    (root / name).unlink(missing_ok=True)
    (root / name).mkdir()
    answer = memory.recall("feed", 1000, HERE)
    assert "1 of the files can't be read" in answer.problem and [item.entry.id for item in answer.items] == ["d-2"]


@pytest.mark.skipif(os.name == "nt", reason="there, every name can be read")
def test_a_name_that_is_not_in_utf_8_is_named(root: Path) -> None:
    memory = filled(root)
    try:
        Path(os.fsdecode(os.fsencode(root / "decisions") + b"/\xff.md")).touch()
    except OSError:
        pytest.skip("this system allows no such name")
    assert "the name of a file in /decisions/ can't be read" in memory.recall("feed", 1000, HERE).problem
    with pytest.raises(Refused, match="udcff"):
        memory.problems()


BROKEN = {
    "decisions/d-9.md": "<<<<<<< ours\n---\ntype: Decision\n---\n",
    "decisions/d-8.md": "---\ntype: Decision\nx-agent-memory-id: other\n---\n",
    "decisions/.hidden.md": "---\ntype: Decision\n---\n",
    "facts/d-2.md": "---\ntype: Fact\n---\n",
    "episodes/b1.jsonl": "",
    "episodes/a1.jsonl": '{"seq": 1}\n',
    "decisions/a1.jsonl": "",
    "other/x.md": "\ud800",
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_file_that_cannot_be_read_is_said_out_loud(root: Path, name: str) -> None:
    memory = filled(root)
    (root / name).parent.mkdir(exist_ok=True)
    (root / name).write_bytes(BROKEN[name].encode("utf-8", "surrogatepass"))
    before = record_of(root)
    found = memory.recall("feed", 1000, HERE)
    assert "1 of the files can't be read" in found.problem
    assert "1 of the files can't be read" in memory.get("otter", HERE).problem
    id = Path(name).stem
    assert memory.explain(id, HERE).problem
    assert memory.propose(entry(id)).problem
    if id == "a1":
        assert memory.record([event("a1", 3)], contract.AGENT).problem
    assert record_of(root) == before
    assert [Path(path).stem for path in memory.problems()] == [id]
    # Of the last one, nobody can say whether it is a rule.
    assert memory.preflight(Action(tool="shell"), HERE).answer == ("not checked" if name == "other/x.md" else "ask")
    if name != "episodes/a1.jsonl":
        (root / name).unlink()
        assert not memory.recall("feed", 1000, HERE).problem


DAMAGES: dict[str, Any] = {
    "a mistake": lambda data: data.replace(b'"answer"', b"answer"),
    "empty": lambda data: b"",
    "zeros": lambda data: bytes(len(data)),
    "cut short": lambda data: data[:20],
    "UTF-16": lambda data: data.decode().encode("utf-16"),
    "UTF-16 without a mark": lambda data: data.decode().encode("utf-16-le"),
    "another type": lambda data: data.replace(b"Rule", b"Rul"),
}


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_rule_that_cannot_be_read_stops_the_check(root: Path, damage: str) -> None:
    memory = filled(root)
    path = root / "rules" / "r-1.md"
    path.write_bytes(DAMAGES[damage](path.read_bytes()) + b"\n<<<<<<<")
    for reader in (HERE, Reader(vendor=contract.ALLOWED)):
        check = memory.preflight(Action(tool="shell"), reader)
        assert check.answer == "not checked" and "can't be read" in check.problem
    assert list(memory.problems()) == ["/rules/r-1.md"]


@pytest.mark.parametrize(
    "key", ["x-agent-memory-rule", "x-agent-memory-rul", "X-Agent-Memory-Rule", "x-agnet-memory-rul"]
)
@pytest.mark.parametrize("damage", [b"", b"{", b"\n<<<<<<< ours\n"])
def test_no_type_hides_a_rule_that_cannot_be_read(root: Path, key: str, damage: bytes) -> None:
    memory = filled(root)
    data = (
        (root / "rules" / "r-1.md")
        .read_bytes()
        .replace(b'"Rule"', b"Decision")
        .replace(b"type: Rule", b"type: Decision")
    )
    data = data.replace(b"x-agent-memory-rule: ", key.encode() + b": " + damage)
    assert b"type: Decision" in data and key.encode() in data
    (root / "decisions" / "d-3.md").write_bytes(data)
    assert memory.preflight(Action(tool="shell"), HERE).answer == "not checked"
    assert list(memory.problems()) == ["/decisions/d-3.md"]


def test_what_was_read_stays_in_the_index_if_the_call_is_refused(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    filled(root)
    (root / "rules" / "r-1.md").write_text("no entry", "utf-8")
    (root / ".agent-memory" / "index.sqlite").unlink()
    learn, learned = folder.Files._learn, []

    def count(self: folder.Files, id: str, paths: Any) -> None:
        learned.append(id)
        learn(self, id, paths)

    monkeypatch.setattr(folder.Files, "_learn", count)
    for _ in range(2):
        assert folder.Folder(root).preflight(Action(tool="shell"), HERE).answer == "not checked"
        assert sorted(learned) == ["a1", "d-1", "d-2", "r-1"]


def test_no_answer_has_the_name_of_a_file_that_cannot_be_read(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Such a file may be local only, and its name can say a lot."""
    memory = filled(root)
    rule = Rule(answer="deny", tool="shell")
    contract.propose(memory, entry("our-secret-pond", type="Rule", rule=rule, local_only=True))
    path = root / "rules" / "our-secret-pond.md"
    sound = path.read_bytes()

    def said() -> str:
        hosted = Reader(vendor=contract.ALLOWED)
        answers = [memory.recall("otter pond", 1000, hosted), memory.get("otter", hosted)]
        answers += [memory.preflight(Action(tool="shell"), hosted), memory.explain("d-1", hosted)]
        answers += [memory.record([event("a1", 1, text="The otter was hungry")], contract.AGENT)]
        return repr(answers)

    path.write_bytes(b"<<<<<<< ours\n" + sound)
    assert said().count("can't be read") == 3 and "our-secret" not in said()
    path.write_bytes(sound)
    scan = os.scandir

    def refuse(at: Any) -> Any:
        if Path(at).name == "rules":
            raise PermissionError(13, "Permission denied", str(path))
        return scan(at)

    monkeypatch.setattr(os, "scandir", refuse)
    assert said().count("Permission denied") == 5 and "our-secret" not in said()
    monkeypatch.undo()
    plan = [{"do": "burn", "path": "/rules/our-secret-pond.md"}, {"do": "remove", "path": "/our-secret-pond"}]
    for step in plan:
        (root / ".agent-memory" / "unfinished.json").write_text(json.dumps([step]), "utf-8")
        assert said().count("can't be carried out") == 5 and "our-secret" not in said()


@pytest.mark.parametrize("reader", [HERE, Reader(vendor=contract.ALLOWED)], ids=["here", "hosted"])
@pytest.mark.parametrize("where", ["decisions/d-1.md", "decisions/d-2.md", "rules/r-1.md", "episodes/a1.jsonl"])
def test_no_answer_has_a_password_in_it(root: Path, reader: Reader, where: str) -> None:
    """However it got there.  The rest of the memory is there as before, and an answer says if it lacks something."""
    memory, path, id = filled(root), root / where, Path(where).stem
    contract.propose(memory, entry("d-3", title="An otter sleeps"))
    key = "ghp_" + "b2" * 20  # in two parts, so that no scan takes this file for a leak
    line = f"The otter opens the shell with {key}"
    more = json.dumps(event(id, 3, text=line)) if path.suffix == ".jsonl" else line

    def asked() -> dict[str, Any]:
        return {
            "recall": memory.recall("otter shell sleeps", 5000, reader),
            "standing": memory.standing(5000, reader),
            "get": memory.get("otter", reader),
            "check": memory.preflight(Action(tool="shell"), reader),
            **{each: memory.explain(each, reader) for each in ("d-1", "d-2", "d-3", "r-1", "a1")},
        }

    before = asked()
    assert not any(answer.problem for answer in before.values()) and memory.problems() == {}
    path.write_text(f"{path.read_text('utf-8')}{more}\n", "utf-8")
    after = asked()
    assert key not in repr(after)
    lacking = {name for name, answer in after.items() if "a password or a key" in answer.problem}
    assert (
        lacking
        == {
            "d-1": {"get", "d-1"},  # `recall` leaves out what was replaced
            "d-2": {"recall", "standing", "get", "d-2"},
            "r-1": {"recall", "standing", "r-1"},
            "a1": {"recall"},
        }[id]
    )
    assert "d-3" in {item.entry.id for item in after["recall"].items} and after["recall"].left_out == 0
    assert after["check"].answer == "ask" and after["check"].partial == (id == "r-1")
    assert {each.id for each in after["d-1"].history} == {"d-1", "d-2"} - {id, *(["d-2"] if id == "d-1" else [])}
    with pytest.raises(Refused, match="a password or a key") as refused:
        memory.everything(reader)
    assert key not in str(refused.value.why) and id not in refused.value.why
    [(name, why)] = memory.problems().items()
    assert Path(name).stem == id and "a GitHub token" in why and key not in why
    path.write_text(path.read_text("utf-8").replace(key, "a key"), "utf-8")
    assert not any(answer.problem for answer in asked().values()) and memory.problems() == {}


def test_the_search_for_passwords_costs_its_time_once(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = filled(root)
    first = answers(memory)
    searched: list[str] = []

    def found(text: str) -> list[str]:
        searched.append(text)
        return []

    monkeypatch.setattr(scan, "found", found)
    again = answers(folder.Folder(root))  # as in the next process
    assert not searched and [each.problem for each in again] == [each.problem for each in first]
    monkeypatch.setattr("agent_memory.store.__version__", "next")  # which may know more of them
    memory.get("otter", HERE)
    assert searched
    memory.purge(["a1"], contract.PERSON)
    searched.clear()
    memory.get("otter", HERE)  # nothing is left of what was purged, and so not even a fingerprint
    assert searched


def test_a_password_whose_name_is_a_field_of_another_tool(root: Path) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    path.write_text(path.read_text("utf-8").replace("\n---\n", "\ndb_password: hunter2-pond\n---\n", 1), "utf-8")
    assert "a password or a key" in memory.explain("d-2", HERE).problem


@pytest.mark.parametrize("text", ["", "---\ntype: Ru", '---\ntype: "\\u0052ule"\n', "---\ntype: Rule\n", "\0" * 99])
def test_a_rule_may_be_in_any_folder(root: Path, text: str) -> None:
    memory = filled(root)
    (root / "decisions" / "r-2.md").write_text(text, "utf-8")
    assert memory.preflight(Action(tool="other"), HERE).answer == "not checked"
    (root / "decisions" / "r-2.md").write_text("---\ntype: Decision\n", "utf-8")
    assert memory.preflight(Action(tool="other"), HERE).answer == "clear"


@pytest.mark.parametrize("line", ["type:{}!", 'type: "{}', "type: a{}!", "{}type:"])
def test_no_file_keeps_everybody_waiting(root: Path, line: str) -> None:
    """Somebody else may have made it so that whoever looks for the type tries very many ways to read it."""
    memory = filled(root)
    (root / "decisions" / "d-9.md").write_text(f"{line.format(' ' * 100_000)}\n", "utf-8")
    start = time.monotonic()
    assert memory.preflight(Action(tool="shell"), HERE).answer == "not checked"
    assert time.monotonic() - start < 5


def test_a_folder_in_a_folder_is_said_out_loud(root: Path) -> None:
    memory = filled(root)
    (root / "decisions" / ".notes").mkdir()
    (root / "decisions" / "2026").mkdir()
    (root / "decisions" / "2026" / "d-9.md").write_text("---\ntype: Decision\n---\n", "utf-8")
    assert "1 of the files can't be read" in memory.recall("feed", 1000, HERE).problem
    assert memory.problems() == {"/decisions/2026/": "it is a folder, and nothing in it is read"}
    assert memory.recall("feed", 1000, Reader(vendor=contract.ALLOWED)).items
    assert not memory.propose(entry("2026")).problem
    assert memory.preflight(Action(tool="shell"), HERE).answer == "not checked"  # a rule could be in there
    (root / "decisions" / "2026" / "d-9.md").unlink()
    (root / "decisions" / "2026").rmdir()
    assert memory.preflight(Action(tool="shell"), HERE).answer == "ask"


def test_an_ending_in_big_letters_is_said_out_loud(root: Path) -> None:
    memory = filled(root)
    (root / "rules" / "r-1.md").rename(root / "rules" / "r-1.MD")
    assert memory.problems() == {"/rules/r-1.MD": "its name has to end in small letters, in .md or .jsonl"}
    assert memory.preflight(Action(tool="shell"), HERE).answer == "not checked"


def test_a_file_that_nobody_may_open_hides_only_itself(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    path.write_text(path.read_text("utf-8") + "Again.\n", "utf-8")
    read = Path.read_text

    def refuse(at: Path, *args: Any, **more: Any) -> str:
        if at == path:
            raise PermissionError(13, "Permission denied", str(at))
        return read(at, *args, **more)

    monkeypatch.setattr(Path, "read_text", refuse)
    answer = memory.recall("otter hungry", 1000, HERE)
    assert "1 of the files can't be read" in answer.problem and [item.entry.id for item in answer.items] == ["a1"]
    monkeypatch.undo()  # and the next call sees that it can be read again, although the file is the same
    assert contract.recalled(memory, "otter") == ["d-2", "a1"]


def test_a_name_is_found_in_a_log(root: Path) -> None:
    """By whoever searches the files.  Version 0.1.0 wrote the number of such a letter, which is the same event."""
    memory, path = filled(root), root / "episodes" / "a1.jsonl"
    ours = event("a1", 3, text="M\u00fcller\u202e \ud800 \x85 \u2028 \u2029")  # the last three can end a line
    assert memory.record([ours], contract.AGENT).ids == ("a1",)
    *_, line = path.read_bytes().split(b"\n")[:-1]
    assert "M\u00fcller\\u202e \\ud800 \\u0085 \\u2028 \\u2029".encode() in line and json.loads(line) == ours
    path.write_bytes(path.read_bytes().replace(line, json.dumps(ours).encode()))
    assert b"M\\u00fcller" in path.read_bytes()
    before = path.read_bytes()
    assert not memory.record([ours, event("a1", 4)], contract.AGENT).problem
    assert path.read_bytes().startswith(before) and path.read_bytes().count(b"\n") == before.count(b"\n") + 1


def test_a_log_that_nests_too_deep_hides_only_itself(root: Path) -> None:
    memory = filled(root)
    with (root / "episodes" / "a1.jsonl").open("a", encoding="utf-8") as file:
        file.write("[" * 100_000 + "]" * 100_000 + "\n")
    answer = memory.recall("otter", 1000, HERE)
    assert "1 of the files can't be read" in answer.problem and [item.entry.id for item in answer.items] == ["d-2"]
    assert "can't be read" in memory.record([event("a1", 3)], contract.AGENT).problem


def test_nobody_knows_if_a_broken_file_is_local_only(root: Path) -> None:
    memory = filled(root)
    cites = (Source(resource="/decisions/d-2.md", kind="model"),)
    contract.propose(memory, entry("d-3", title="What the otter ate", sources=cites))
    hosted = Reader(vendor=contract.ALLOWED)
    assert "d-3" in contract.recalled(memory, "otter", hosted)
    (root / "decisions" / "d-2.md").write_text("broken", "utf-8")
    assert "d-3" not in [item.entry.id for item in memory.recall("otter", 1000, hosted).items]


def into_a_folder(path: Path) -> None:
    path.with_suffix("").mkdir()
    path.rename(path.with_suffix("") / path.name)


MOVES: dict[str, Any] = {
    "into a folder": into_a_folder,
    "out of the memory": lambda path: path.rename(path.parent.parent / path.name),
    "to big letters": lambda path: path.rename(path.with_suffix(".MD")),
    "to another name": lambda path: path.rename(path.with_name("d-8.md")),
    "to no name": Path.unlink,
}


@pytest.mark.parametrize("move", MOVES)
def test_what_names_a_file_that_was_moved_goes_to_no_hosted_model(root: Path, move: str) -> None:
    """It may have been local only, and nobody can say so any more."""
    memory = filled(root)
    contract.propose(memory, entry("our-pond", title="The otter's pond", local_only=True))
    links = ("/decisions/our-pond.md", "/decisions/our-pond.md#why", "https://example.com/pond")
    for number, link in enumerate(links, 3):
        sources = (Source(resource=link, kind="model"),)
        contract.propose(memory, entry(f"d-{number}", title="What the otter ate", sources=sources))
    contract.propose(memory, entry("d-6", title="The otter's river", replaces=("our-pond",)))
    contract.propose(memory, entry("d-7", sources=(Source(resource="/decisions/d-3.md", kind="model"),)))
    hosted = Reader(vendor=contract.ALLOWED)

    def seen() -> str:
        answers = [memory.recall("otter ate river", 1000, hosted), memory.get("otter", hosted)]
        return repr([*answers, *(memory.explain(f"d-{number}", hosted) for number in range(3, 8))])

    for _ in range(2):
        assert "our-pond" not in seen()
        assert set(re.findall(r"id='(d-[3-7])'", seen())) == {"d-5", "d-6"}
        if (root / "decisions" / "our-pond.md").exists():
            MOVES[move](root / "decisions" / "our-pond.md")
    assert {"d-3", "d-4", "d-7"} <= {id for id in ("d-3", "d-4", "d-7") if memory.explain(id, HERE).entry}


@pytest.mark.parametrize("link", ["/decisions/", "/", "/decisions", "/Decisions/D-1.md", "/tables/ponds.md"])
def test_what_cites_something_unknown_goes_to_no_hosted_model(root: Path, link: str) -> None:
    memory = filled(root)
    sources = json.dumps([{"resource": link}])
    (root / "facts").mkdir()
    (root / "facts" / "f-1.md").write_text(f"---\ntype: Fact\nsources: {sources}\n---\n\nOtters\n", "utf-8")
    assert not memory.problems()
    assert memory.explain("f-1", HERE).entry and not memory.explain("f-1", Reader(vendor=contract.ALLOWED)).entry


@pytest.mark.parametrize("mode", [0o600, 0o660, 0o644])
def test_a_file_keeps_its_mode(root: Path, mode: int) -> None:
    memory = filled(root)
    path = root / "decisions" / "d-2.md"
    path.chmod(mode)
    before = path.stat().st_mode
    assert not memory.settle("d-2", "withdrawn", contract.PERSON, at=contract.LATER).problem
    assert b"withdrawn" in path.read_bytes() and path.stat().st_mode == before


@pytest.mark.parametrize("text", [None, "# Notes\n", '---\nx-agent-memory-layout: "2"\n---\n'])
def test_a_folder_that_is_no_memory_is_refused(tmp_path: Path, text: str | None) -> None:
    if text:
        (tmp_path / "index.md").write_text(text, "utf-8")
    memory = folder.Folder(tmp_path)
    assert memory.recall("otter", 1000, HERE).problem
    assert memory.record([event("a1", 1)], contract.AGENT).problem
    assert [path.name for path in tmp_path.iterdir()] == (["index.md"] if text else [])


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="this system has no such pipes")
def test_a_pipe_is_no_memory(root: Path) -> None:
    """Whoever reads one waits until somebody writes into it."""
    (root / "index.md").unlink()
    os.mkfifo(root / "index.md")
    assert "index.md is no file" in folder.Folder(root).recall("otter", 1000, HERE).problem


def test_create_keeps_what_is_there(root: Path) -> None:
    before = answers(filled(root))
    folder.create(root)
    assert answers(folder.Folder(root)) == before


@pytest.mark.parametrize("steps", [0, 1, 2])
def test_a_crash_leaves_nothing_half_done(root: Path, monkeypatch: pytest.MonkeyPatch, steps: int) -> None:
    memory = filled(root)
    contract.propose(memory, entry("d-3", title="Feed the otter weekly", key="otter", replaces=("d-2",)))
    left = iter(range(steps))
    put = folder._put

    def crash(path: Path, data: bytes, new: Path) -> None:
        if path.name != "unfinished.json" and next(left, None) is None:
            raise KeyboardInterrupt
        put(path, data, new)

    monkeypatch.setattr(folder, "_put", crash)
    if steps < 2:
        with pytest.raises(KeyboardInterrupt):
            memory.settle("d-3", "confirmed", contract.PERSON, at=contract.LATER)
    else:
        memory.settle("d-3", "confirmed", contract.PERSON, at=contract.LATER)
    monkeypatch.undo()
    found = folder.Folder(root).get("otter", HERE).entries
    assert [(each.id, each.status) for each in found if each.status != "superseded"] == [("d-3", "confirmed")]
    assert not (root / ".agent-memory" / "unfinished.json").exists()


def change(memory: folder.Folder, what: str) -> str:
    if what == "settle":
        return memory.settle("d-3", "confirmed", contract.PERSON, at=contract.LATER).problem
    if what == "record":
        return memory.record([event("a1", 9, text="walrus")], contract.AGENT).problem
    return memory.purge(["d-1", "d-2", "d-3"], contract.PERSON).problem


@pytest.mark.parametrize(
    ("what", "name"),
    [("settle", "decisions/d-2.md"), ("record", "episodes/a1.jsonl"), ("settle", "decisions"), ("purge", "decisions")],
)
def test_what_is_read_only_is_not_begun(root: Path, monkeypatch: pytest.MonkeyPatch, what: str, name: str) -> None:
    memory = filled(root)
    contract.propose(memory, entry("d-3", title="Feed the otter weekly", key="otter", replaces=("d-2",)))
    before, path = record_of(root), root / name
    if path.is_dir():  # the modes of Windows don't hold for a folder, and none holds for the root of Linux
        real = os.access
        monkeypatch.setattr(os, "access", lambda at, mode: at != path and real(at, mode))
    else:
        path.chmod(0o444)
        if os.access(path, os.W_OK):
            stand_in_for_modes(monkeypatch, path)
    assert change(memory, what) == f"a file in /{name.split('/')[0]}/ can't be changed: Permission denied"
    assert record_of(root) == before
    assert not memory.recall("otter", 1000, HERE).problem
    assert memory.preflight(Action(tool="shell"), HERE).answer == "ask"
    monkeypatch.undo()
    if path.is_file():
        path.chmod(0o644)
    assert not change(memory, what)
    assert record_of(root) != before


def stand_in_for_modes(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    opened = Path.open

    def refuse(self: Path, mode: str = "r", *args: Any, **more: Any) -> Any:
        if self == path and "+" in mode:
            raise PermissionError(13, "Permission denied", str(path))
        return opened(self, mode, *args, **more)

    monkeypatch.setattr(Path, "open", refuse)


def test_a_change_that_fails_halfway_is_named_and_then_finished(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = filled(root)
    put = folder._put

    def refuse(path: Path, data: bytes, new: Path) -> None:
        if path.name == "d-3.md":
            raise PermissionError(13, "Permission denied", str(path))
        put(path, data, new)

    monkeypatch.setattr(folder, "_put", refuse)
    problem = memory.propose(entry("d-3", title="Feed the otter weekly")).problem
    assert problem.endswith(
        "unfinished.json says what still has to be done, and that is not possible now: Permission denied"
    )
    assert memory.recall("otter", 1000, HERE).problem == problem
    monkeypatch.undo()
    assert "d-3" in contract.recalled(memory, "weekly")


def test_an_editor_may_leave_out_the_last_end_of_a_line(root: Path) -> None:
    memory = filled(root)
    log = root / "episodes" / "a1.jsonl"
    log.write_bytes(log.read_bytes().rstrip(b"\n"))
    assert not memory.record([event("a1", 3, text="More")], contract.AGENT).problem
    assert [json.loads(line)["seq"] for line in log.read_bytes().splitlines()] == [1, 2, 3]


@pytest.mark.parametrize("tail", [b'{"v": 1, "run": "a1", "se', b"\xff\xfe", b'{"v": 1, "text": a typo}'])
def test_a_line_that_was_cut_short_is_said_out_loud(root: Path, tail: bytes) -> None:
    """Somebody may have written it by hand, so it is neither passed over nor written over."""
    memory = filled(root)
    log = root / "episodes" / "a1.jsonl"
    whole = log.read_bytes()
    log.write_bytes(whole + tail)
    assert "can't be read" in memory.record([event("a1", 3, text="More")], contract.AGENT).problem
    assert list(memory.problems()) == ["/episodes/a1.md"]
    assert log.read_bytes() == whole + tail
    log.write_bytes(whole)
    assert not memory.record([event("a1", 3, text="More")], contract.AGENT).problem


PRIVATE = (b"xylophone", b"quagga", b"zeppelin", b"very-private")


def private(root: Path) -> folder.Folder:
    memory = filled(root)
    contract.propose(memory, entry("very-private", title="Xylophone", body="Quagga " * 50))
    contract.propose(memory, entry("d-3", replaces=("very-private",)))
    memory.record([event("run-9", 1, text="Zeppelin"), event("run-9", 2, "task-closed")], contract.AGENT)
    assert set(contract.recalled(memory, "xylophone zeppelin quagga")) == {"run-9", "very-private"}
    return memory


def traces(root: Path) -> list[tuple[str, bytes]]:
    files = [(path.relative_to(root).as_posix(), path) for path in root.rglob("*") if path.is_file()]
    return [
        (name, word) for name, path in files for word in PRIVATE if word in name.encode() + path.read_bytes().lower()
    ]


def test_a_purge_leaves_no_trace_in_any_file(root: Path) -> None:
    memory = private(root)
    assert traces(root)
    assert memory.purge(["very-private", "run-9"], contract.PERSON).ids
    assert not traces(root)
    assert folder.Folder(root).explain("very-private", HERE).removed


def test_a_purge_says_what_it_could_not_look_at(root: Path) -> None:
    memory = private(root)
    (root / "facts").mkdir()
    (root / "facts" / "f-1.md").write_text("What very-private says", "utf-8")
    kept = memory.purge(["very-private"], contract.PERSON)
    assert kept.ids == ("very-private",) and "1 of the files can't be read" in kept.problem


@pytest.mark.parametrize("after", range(5))
def test_nor_does_one_that_a_crash_has_stopped(root: Path, monkeypatch: pytest.MonkeyPatch, after: int) -> None:
    memory = private(root)
    left = iter(range(after))

    def crashing(original: Any) -> Any:
        def change(path: Path, *args: Any, **more: Any) -> None:
            if path.parent.name != ".agent-memory" and next(left, None) is None:
                raise KeyboardInterrupt
            original(path, *args, **more)

        return change

    monkeypatch.setattr(folder, "_put", crashing(folder._put))
    monkeypatch.setattr(Path, "unlink", crashing(Path.unlink))
    with pytest.raises(KeyboardInterrupt):
        memory.purge(["very-private", "run-9"], contract.PERSON)
    monkeypatch.undo()
    folder.Folder(root).recall("anything", 1000, HERE)
    assert not traces(root)


def test_nor_does_one_that_comes_from_another_machine(root: Path) -> None:
    """There, the files are gone and the marks have come, but the index and the counts are still the old ones."""
    memory = private(root)
    memory.feedback(["very-private"], "helped")
    own = {path: path.read_bytes() for path in (root / ".agent-memory").iterdir()}
    assert memory.purge(["very-private", "run-9"], contract.PERSON).ids
    for path, data in own.items():
        path.write_bytes(data)
    assert traces(root)
    memory = folder.Folder(root)
    assert not contract.recalled(memory, "xylophone zeppelin quagga")
    assert not traces(root) and memory.explain("very-private", HERE).removed


def test_what_was_purged_does_not_come_back_with_its_file(root: Path) -> None:
    memory = private(root)
    path = root / "decisions" / "very-private.md"
    data = path.read_bytes()
    assert memory.purge(["very-private"], contract.PERSON).ids
    path.write_bytes(data)
    answer = memory.recall("xylophone", 1000, HERE)
    assert not answer.items and "1 of the files can't be read" in answer.problem
    assert memory.problems() == {"/decisions/very-private.md": "it was purged, so it has to be deleted here too"}


def test_a_mark_alone_is_enough(root: Path) -> None:
    """If an entry was purged elsewhere and changed here, Git brings the mark and keeps the file."""
    memory = private(root)
    memory.feedback(["very-private"], "helped")
    path = root / "decisions" / "very-private.md"
    before = path.read_bytes(), path.stat().st_mtime_ns
    mark = root / folder.removed("very-private").removeprefix("/")
    mark.parent.mkdir()
    mark.touch()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    answer = memory.recall("xylophone", 1000, HERE)
    assert not answer.items and "1 of the files can't be read" in answer.problem
    assert memory.explain("very-private", HERE).removed
    assert b"xylophone" not in (root / ".agent-memory" / "index.sqlite").read_bytes().lower()
    path.unlink()
    assert not memory.recall("xylophone", 1000, HERE).problem
    with contextlib.closing(sqlite3.connect(root / ".agent-memory" / "index.sqlite")) as db:
        assert not db.execute("SELECT * FROM use WHERE id = 'very-private'").fetchall()


def test_a_mark_that_somebody_takes_back_counts_no_more(root: Path) -> None:
    memory = private(root)
    path = root / "decisions" / "very-private.md"
    data = path.read_bytes()
    assert memory.purge(["very-private"], contract.PERSON).ids
    path.write_bytes(data)
    assert not memory.recall("xylophone", 1000, HERE).items
    (root / folder.removed("very-private").removeprefix("/")).unlink()
    assert contract.recalled(memory, "xylophone") == ["very-private"]


def test_a_change_that_is_refused_is_not_tried_again(root: Path) -> None:
    memory = filled(root)
    contract.propose(memory, entry("d-3", title="Count the otters"))
    link(root / "episodes" / "d-3.jsonl", root / "index.md")
    (root / "episodes" / "d-3.jsonl").rename(root / "episodes" / "d-3")  # so that it hides nothing yet
    look = memory.shelf._refresh

    def later() -> None:
        look()
        with contextlib.suppress(FileNotFoundError):
            (root / "episodes" / "d-3").rename(root / "episodes" / "d-3.jsonl")

    memory.shelf._refresh = later  # type: ignore[method-assign]
    kept = memory.purge(["d-3"], contract.PERSON)
    assert kept.problem == "a file in /episodes/ can't be changed: it is a link, and none is followed"
    (root / "episodes" / "d-3.jsonl").unlink()
    assert contract.recalled(memory, "count otters", budget=1000)[0] == "d-3"


@pytest.mark.parametrize("error", [KeyboardInterrupt(), OSError(28, "the disk is full")])
def test_no_text_stays_behind_in_a_new_file(root: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    memory = filled(root)
    replacing = os.replace

    def fail(*args: Any) -> None:
        raise error

    monkeypatch.setattr(os, "replace", fail)
    with contextlib.suppress(KeyboardInterrupt):
        assert "the disk is full" in memory.propose(entry("d-9", title="Xylophone")).problem
    monkeypatch.setattr(os, "replace", replacing)
    assert not traces(root)
    (root / ".agent-memory" / "new").write_text("Xylophone", "utf-8")  # if the program was killed
    assert not memory.recall("anything", 1000, HERE).problem and not traces(root)


WRITER = """
import sys
from agent_memory import contract, folder
memory = folder.Folder(sys.argv[1])
for number in range(20):
    kept = memory.record([contract.event(sys.argv[2], number + 1, text="wombat")], contract.AGENT)
    kept = kept.problem and kept or memory.propose(contract.entry(f"{sys.argv[2]}-{number}", title="wombat"))
    if kept.problem:
        sys.exit(kept.problem)
"""


def test_several_programs_can_write_at_once(root: Path) -> None:
    writers = [
        subprocess.Popen([sys.executable, "-c", WRITER, str(root), f"w{number}"], stderr=subprocess.PIPE, text=True)
        for number in range(4)
    ]
    assert [writer.communicate()[1] for writer in writers] == [""] * 4
    memory = folder.Folder(root)
    assert len(contract.recalled(memory, "wombat", budget=100_000)) == 80
    logs = sorted((root / "episodes").glob("*.jsonl"))
    assert [len(log.read_bytes().splitlines()) for log in logs] == [20] * 4


@pytest.mark.parametrize("name", ["lock.sqlite", "index.sqlite"])
def test_a_folder_in_use_is_waited_for_and_then_refused(root: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    memory = filled(root)
    monkeypatch.setattr(folder, "WAIT", 0.1)
    with sqlite3.connect(root / ".agent-memory" / name, isolation_level=None) as other:
        other.execute("BEGIN IMMEDIATE")
        assert "locked" in memory.recall("otter", 1000, HERE).problem
        other.execute("ROLLBACK")
    other.close()
    assert memory.recall("otter", 1000, HERE).items


def test_a_broken_index_is_never_deleted_while_another_program_uses_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = filled(root)
    monkeypatch.setattr(folder, "WAIT", 0.1)
    index = root / ".agent-memory" / "index.sqlite"
    index.write_bytes(b"no database" * 500)
    with memory.shelf._alone():
        assert "locked" in folder.Folder(root).recall("otter", 1000, HERE).problem
        assert index.exists()


def test_a_lock_that_is_no_lock_is_named(root: Path) -> None:
    memory = filled(root)
    (root / ".agent-memory" / "lock.sqlite").write_bytes(b"no database" * 500)
    assert "lock.sqlite has to be empty, so delete it" in memory.recall("otter", 1000, HERE).problem
    (root / ".agent-memory" / "lock.sqlite").unlink()
    assert memory.recall("otter", 1000, HERE).items
