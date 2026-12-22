"""The store in a folder keeps every promise, and says so if something is wrong with its files."""

import contextlib
import itertools
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Collection, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from agent_memory import contract, folder, okf
from agent_memory.api import HERE, Action, Reader, Rule, Source, Use
from agent_memory.contract import entry, event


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
    names = ["decisions/d-1.md", "decisions/d-2.md", "episodes/a1.jsonl", "episodes/a1.md", "index.md", "rules/r-1.md"]
    assert sorted(record_of(root)) == names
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


OWN = [".agent-memory/index.sqlite", ".agent-memory/index.sqlite-journal", ".agent-memory/unfinished.json"]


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
    (root / "decisions").mkdir()
    link(root / "decisions" / f".d-1.md.{os.getpid()}.new", private)
    assert not folder.Folder(root).propose(entry("d-1")).problem
    assert private.read_text("utf-8") == "mine" and not (root / "decisions" / "d-1.md").is_symlink()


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
    assert "udcff" in memory.recall("feed", 1000, HERE).problem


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
    assert memory.preflight(Action(tool="shell"), HERE).answer == "ask"
    if name != "episodes/a1.jsonl":
        (root / name).unlink()
        assert not memory.recall("feed", 1000, HERE).problem


def test_a_rule_that_cannot_be_read_stops_the_check(root: Path) -> None:
    memory = filled(root)
    path = root / "rules" / "r-1.md"
    path.write_text(path.read_text("utf-8").replace('"answer"', "answer"), "utf-8")
    check = memory.preflight(Action(tool="shell"), HERE)
    assert check.answer == "not checked"
    assert "/rules/r-1.md" in check.problem


def test_nobody_knows_if_a_broken_file_is_local_only(root: Path) -> None:
    memory = filled(root)
    cites = (Source(resource="/decisions/d-2.md", kind="model"),)
    contract.propose(memory, entry("d-3", title="What the otter ate", sources=cites))
    hosted = Reader(vendor=contract.ALLOWED)
    assert "d-3" in contract.recalled(memory, "otter", hosted)
    (root / "decisions" / "d-2.md").write_text("broken", "utf-8")
    assert "d-3" not in [item.entry.id for item in memory.recall("otter", 1000, hosted).items]


@pytest.mark.parametrize("text", [None, "# Notes\n", '---\nx-agent-memory-layout: "2"\n---\n'])
def test_a_folder_that_is_no_memory_is_refused(tmp_path: Path, text: str | None) -> None:
    if text:
        (tmp_path / "index.md").write_text(text, "utf-8")
    memory = folder.Folder(tmp_path)
    assert memory.recall("otter", 1000, HERE).problem
    assert memory.record([event("a1", 1)], contract.AGENT).problem
    assert [path.name for path in tmp_path.iterdir()] == (["index.md"] if text else [])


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

    def crash(path: Path, data: bytes) -> None:
        if path.name != "unfinished.json" and next(left, None) is None:
            raise KeyboardInterrupt
        put(path, data)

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


@pytest.mark.parametrize("tail", [b'{"v": 1, "run": "a1", "se', b"\xff\xfe"])
def test_a_line_that_was_cut_short_is_left_out(root: Path, tail: bytes) -> None:
    memory = filled(root)
    log = root / "episodes" / "a1.jsonl"
    whole = log.read_bytes()
    log.write_bytes(whole + tail)
    assert not memory.record([event("a1", 3, text="More")], contract.AGENT).problem
    assert log.read_bytes().startswith(whole + b'{"v": 1, "run": "a1", "seq": 3')
    log.write_bytes(log.read_bytes().rstrip(b"\n"))  # as some editors do
    assert not memory.record([event("a1", 4, text="Still more")], contract.AGENT).problem
    assert [json.loads(line)["seq"] for line in log.read_bytes().splitlines()] == [1, 2, 3, 4]


def test_a_purge_leaves_no_trace_in_any_file(root: Path) -> None:
    memory = filled(root)
    contract.propose(memory, entry("very-private", title="Xylophone", body="Quagga " * 50))
    contract.propose(memory, entry("d-3", replaces=("very-private",)))
    memory.record([event("run-9", 1, text="Zeppelin"), event("run-9", 2, "task-closed")], contract.AGENT)
    assert set(contract.recalled(memory, "xylophone zeppelin quagga")) == {"run-9", "very-private"}
    assert memory.purge(["very-private", "run-9"], contract.PERSON).ids
    for path in root.rglob("*"):
        if path.is_file():
            data = path.read_bytes().lower()
            assert not [word for word in (b"xylophone", b"quagga", b"zeppelin", b"very-private") if word in data], path
    assert folder.Folder(root).explain("very-private", HERE).removed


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


def test_a_folder_in_use_is_waited_for_and_then_refused(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = filled(root)
    monkeypatch.setattr(folder, "WAIT", 0.1)
    with sqlite3.connect(root / ".agent-memory" / "index.sqlite", isolation_level=None) as other:
        other.execute("BEGIN IMMEDIATE")
        assert "locked" in memory.recall("otter", 1000, HERE).problem
        other.execute("ROLLBACK")
    other.close()
    assert memory.recall("otter", 1000, HERE).items
