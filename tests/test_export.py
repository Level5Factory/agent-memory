"""A copy holds all that its reader may see, and no trace of anything else."""

import errno
import json
from pathlib import Path

import pytest

from agent_memory import cli, contract, files, folder, okf, project
from agent_memory.api import HERE, Reader, Rule, Source
from agent_memory.contract import AGENT, AT, HOSTED, confirm, entry, event
from agent_memory.export import MADE, export
from agent_memory.folder import Folder
from agent_memory.policy import Policy

HIDDEN = ("axolotl", "s-1", "s-2", "s-3", "secret-run")


@pytest.fixture
def memory(tmp_path: Path) -> Folder:
    """Everything about the axolotl is only for this machine."""
    folder.create(tmp_path / "kept")
    memory = Folder(tmp_path / "kept", [contract.ALLOWED])
    contract.propose(
        memory,
        entry("d-1", title="The newt [sleeps](http://x.example) <b>", key="newt", description="In the *pond*"),
        entry("d-2", title="The newt is awake", key="newt", replaces=("d-1",)),
        entry("d-3", title="Feed it at noon", key="food"),
        entry("s-1", title="Feed the axolotl", key="food", replaces=("d-3",), local_only=True),
        entry("s-2", title="An axolotl eats more", sources=(Source(resource="/decisions/s-1.md", kind="model"),)),
        entry("s-3", title="So buy more", sources=(Source(resource="/decisions/s-2.md", kind="model"),)),
        entry("r-1", type="Rule", title="Leave the newt", rule=Rule(answer="deny", tool="net")),
        entry("h-1", type="House Style", title="Write newt in small letters"),
    )
    confirm(memory, "d-2")
    confirm(memory, "s-1")
    memory.record([event("a1", 2, "task-closed"), event("a1", 1, text="Saw a newt")], AGENT)
    memory.record([event("secret-run", 1, text="Saw an axolotl")], AGENT, local_only=True)
    return memory


def copied(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): path.read_text("utf-8") for path in root.rglob("*") if path.is_file()}


def test_a_hosted_model_gets_no_trace_of_what_is_hidden(memory: Folder, tmp_path: Path) -> None:
    kept = export(memory, HOSTED, tmp_path / "copy", AT)
    assert not kept.problem and set(kept.ids) == {"d-1", "d-2", "d-3", "r-1", "h-1", "a1"}
    found = copied(tmp_path / "copy")
    assert found.keys() == {
        "index.md",
        *(f"{name}/index.md" for name in ("decisions", "rules", "other", "episodes")),
        *("decisions/d-1.md", "decisions/d-2.md", "decisions/d-3.md", "rules/r-1.md", "other/h-1.md"),
        *("episodes/a1.md", "episodes/a1.jsonl"),
    }
    for path, text in found.items():
        assert not [word for word in HIDDEN if word in text.casefold()], path


@pytest.mark.parametrize("reader", [HERE, HOSTED], ids=["here", "hosted"])
@pytest.mark.parametrize("where", ["decisions/d-1.md", "episodes/a1.jsonl"])
def test_no_copy_has_a_password_in_it(memory: Folder, tmp_path: Path, reader: Reader, where: str) -> None:
    key = "ghp_" + "b2" * 20  # in two parts, so that no scan takes this file for a leak
    line = f"The newt opens it with {key}"
    with (tmp_path / "kept" / where).open("a", encoding="utf-8") as file:
        file.write(json.dumps(event("a1", 3, text=line)) + "\n" if where.endswith("l") else line)
    kept = export(memory, reader, tmp_path / "copy", AT)
    assert "a password or a key" in kept.problem and key not in kept.problem and not kept.ids
    assert sorted(path.name for path in tmp_path.iterdir()) == ["kept"]


def test_a_file_of_another_tool_is_copied_too(memory: Folder, tmp_path: Path) -> None:
    text = '---\ntype: "Q&A"\nsources: [{"resource": "/decisions/s%2D1.md"}]\n---\n'
    (tmp_path / "kept" / "other" / "Read me.md").write_text(text.replace("s%2D1", "d-1"), "utf-8")
    (tmp_path / "kept" / "other" / "Not me.md").write_text(text, "utf-8")  # it cites a hidden entry
    assert "Read me" in export(memory, HOSTED, tmp_path / "copy", AT).ids
    found = copied(tmp_path / "copy")
    assert "other/Not me.md" not in found and "(Read%20me.md)" in found["other/index.md"]
    assert files.read(found["other/Read me.md"]).written_at == ""


def test_on_this_machine_it_holds_everything(memory: Folder, tmp_path: Path) -> None:
    kept = export(memory, HERE, tmp_path / "copy", AT)
    assert set(HIDDEN[1:]) < set(kept.ids) and len(kept.ids) == 10


def test_the_entries_are_unchanged(memory: Folder, tmp_path: Path) -> None:
    export(memory, HOSTED, tmp_path / "copy", AT)
    found = copied(tmp_path / "copy")
    for id in ("d-1", "d-2", "r-1", "a1"):
        ours = memory.explain(id, HOSTED).entry
        assert ours
        path = files.path(ours.type, id)
        assert files.read(found[path[1:]], path) == ours
    assert [json.loads(line)["seq"] for line in found["episodes/a1.jsonl"].splitlines()] == [1, 2]
    d_3 = files.read(found["decisions/d-3.md"])
    assert (d_3.status, d_3.replaced_by) == ("withdrawn", "")  # and not by what it was replaced


def test_a_name_is_found_in_the_copy_of_a_log(memory: Folder, tmp_path: Path) -> None:
    assert memory.record([event("a1", 3, text="M\u00fcller")], AGENT).ids == ("a1",)
    export(memory, HERE, tmp_path / "copy", AT)
    assert "M\u00fcller" in copied(tmp_path / "copy")["episodes/a1.jsonl"]


def test_the_lists_in_it(memory: Folder, tmp_path: Path) -> None:
    export(memory, HOSTED, tmp_path / "copy", AT)
    found = copied(tmp_path / "copy")
    fields, body = okf.read(found["index.md"])
    assert fields["okf_version"] == "0.3" and fields[MADE] == {"for": contract.ALLOWED, "at": AT}
    assert "* [decisions](decisions/) - 3 in all\n" in body
    holds, _, no_longer = found["decisions/index.md"].partition("# What no longer holds\n")
    assert "* [The newt is awake](d-2.md) - confirmed\n" in holds
    assert r"* [The newt \[sleeps\](http://x.example) \<b\>](d-1.md) - In the \*pond\*" in no_longer
    assert "d-3.md" in no_longer


def test_nobody_gets_a_copy_who_may_not_read(memory: Folder, tmp_path: Path) -> None:
    refused = export(memory, Reader(vendor="Other Labs"), tmp_path / "copy", AT)
    memory.policy = Policy([contract.ALLOWED], sealed=True)
    sealed = [export(memory, reader, tmp_path / "copy", AT) for reader in (HOSTED, HERE)]
    assert "not on this project's list" in refused.problem
    assert all("sealed" in kept.problem and not kept.ids for kept in sealed)
    assert not (tmp_path / "copy").exists()


def test_a_part_that_is_off_is_not_copied(memory: Folder, tmp_path: Path) -> None:
    memory.policy = Policy([contract.ALLOWED], parts=("rules",))
    assert export(memory, HOSTED, tmp_path / "copy", AT).ids == ("r-1",)


def test_nothing_is_written_over(memory: Folder, tmp_path: Path) -> None:
    (tmp_path / "copy").mkdir()
    assert "is there already" in export(memory, HOSTED, tmp_path / "copy", AT).problem
    assert "is there already" in export(memory, HOSTED, tmp_path / "kept", AT).problem
    for inside in ("copy", "decisions/copy", "decisions/../copy"):  # where it would become a part of the memory
        assert "own folder" in export(memory, HOSTED, tmp_path / "kept" / inside, AT).problem
    assert not memory.problems()
    assert not copied(tmp_path / "copy")


def test_it_is_whole_or_not_there(memory: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = sorted(tmp_path.iterdir())
    (tmp_path / "kept" / "decisions" / "d-3.md").write_text("---\ntype: [\n---\n", "utf-8")
    assert "can't be read" in export(memory, HERE, tmp_path / "copy", AT).problem
    (tmp_path / "kept" / "decisions" / "d-3.md").unlink()

    def full(entry: object) -> str:
        raise OSError(errno.ENOSPC, "the disk is full", str(tmp_path))

    monkeypatch.setattr(files, "write", full)
    problem = export(memory, HERE, tmp_path / "copy", AT).problem
    assert "the disk is full" in problem and str(tmp_path) not in problem  # which can name a person
    assert sorted(tmp_path.iterdir()) == before


def test_a_copy_is_no_memory(memory: Folder, tmp_path: Path) -> None:
    export(memory, HERE, tmp_path / "copy", AT)
    assert "doesn't say that this is a memory" in Folder(tmp_path / "copy").recall("newt", 100, HERE).problem


def test_the_command(memory: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(project.SWITCH, raising=False)
    monkeypatch.chdir(tmp_path)
    settings = 'folder = "kept"\nparts = ["decisions"]\n'
    Path(project.SETTINGS).write_text(settings, "utf-8")
    assert cli.main(["export", "copy", "--vendor", "example-labs"]) == 2
    assert cli.main(["export", "deep/copy", "--here"]) == 0
    assert (tmp_path / "deep" / "copy" / "decisions" / "s-1.md").exists()
    Path(project.SETTINGS).write_text(settings + 'sharing = "sealed"\n', "utf-8")
    assert cli.main(["export", "other", "--here"]) == 2
    assert not (tmp_path / "other").exists()


def test_the_view_changes_nothing_in_the_memory(memory: Folder, tmp_path: Path) -> None:
    before = memory.explain("d-3", HERE).entry
    export(memory, HOSTED, tmp_path / "copy", AT)
    assert before and before.replaced_by == "s-1"
    assert memory.explain("d-3", HERE).entry == before
