"""What one session saves to the branch, the next one has, and nothing is lost or sent by mistake."""

import errno
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, get_args

import pytest

from agent_memory import cli, contract, folder, project, sync
from agent_memory import entry as entry_module
from agent_memory.api import HERE
from agent_memory.contract import AGENT, AT, LATER, PERSON, confirm, entry, event, propose
from agent_memory.folder import Folder
from agent_memory.standin import InMemory

BRANCH = "agent-memory"
ME = ("-c", "user.name=a", "-c", "user.email=a@example.com")


def git(where: Path, *command: str) -> str:
    done = subprocess.run(["git", *command], cwd=where, capture_output=True, encoding="utf-8", check=False)
    assert not done.returncode, done.stderr
    return done.stdout


def trouble(memory: Folder, *names: str) -> str:
    """The problem as every agent gets it.  These names are only for somebody on this machine."""
    said, here = (sync.sync(memory, here=here).problem for here in (False, True))
    assert here.startswith(said) and all(name in here and name not in said for name in names), (said, here)
    assert str(memory.shelf.root.parent) not in said
    return said


@pytest.fixture(autouse=True)
def only_our_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "none"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "none"))  # as in a hook of another repository
    monkeypatch.delenv(project.SWITCH, raising=False)


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("GIT_DIR")
    git(tmp_path, "init", "--quiet", "--bare", "remote.git")
    return tmp_path / "remote.git"


@pytest.fixture
def first(tmp_path: Path, remote: Path) -> Folder:
    """A new memory, with its first entry saved."""
    folder.create(tmp_path / "first")
    git(tmp_path / "first", "init", "--quiet", "-b", BRANCH)
    git(tmp_path / "first", "remote", "add", "origin", remote.as_uri())
    memory = Folder(tmp_path / "first")
    propose(memory, entry("d-1", key="newt"))
    done = sync.sync(memory)
    assert (done.saved, done.loaded, done.problem) == (3, 0, "")
    return memory


def everything(where: Path) -> str:
    """All texts that a repository has, also those that no commit leads to."""
    found = git(where, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)").splitlines()
    names = [line.split()[0] for line in found if not line.endswith("tree")]
    return "\n".join(git(where, "cat-file", "-p", name) for name in names)


def clone(remote: Path, name: str, *more: str) -> Folder:
    git(remote.parent, "clone", "--quiet", "--branch", BRANCH, *more, remote.as_uri(), name)
    return Folder(remote.parent / name)


def the_memory(memory: Folder) -> list[Path]:
    root = memory.shelf.root
    return sorted(path for path in root.rglob("*") if ".git" not in path.relative_to(root).parts)


def synced(memory: Folder) -> tuple[int, int]:
    done = sync.sync(memory)
    assert not done.problem, done.problem
    return done.saved, done.loaded


def test_the_next_session_has_what_was_saved(first: Folder, remote: Path) -> None:
    first.record([event("a1", 1, text="Saw a newt"), event("a1", 2, "task-closed")], AGENT)
    assert synced(first) == (2, 0)
    assert synced(first) == (0, 0)
    second = clone(remote, "second")
    assert set(contract.recalled(second, "newt")) == {"a1", "d-1"}
    assert sorted(git(remote, "ls-tree", "-r", "--name-only", BRANCH).split()) == [
        *(".gitattributes", "decisions/d-1.md", "episodes/a1.jsonl", "episodes/a1.md", "index.md"),
    ]


@pytest.mark.parametrize("more", [(), ("--depth", "1")])
def test_two_sessions_at_the_same_time(first: Folder, remote: Path, more: tuple[str, ...]) -> None:
    propose(first, entry("d-2"))
    synced(first)
    second = clone(remote, "second", *more)
    propose(first, entry("d-3"))
    propose(second, entry("d-4"))
    confirm(second, "d-1")
    assert synced(first) == (1, 0)
    assert synced(second) == (2, 1)
    assert synced(first) == (0, 2)
    for memory in (first, second):
        assert sorted(memory.shelf.root.glob("decisions/*.md"))[-1].name == "d-4.md"
        assert memory.get("newt", HERE).entries[0].status == "confirmed"


def test_someone_else_saves_in_the_same_moment(first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    second = clone(remote, "second")
    propose(first, entry("d-2"))
    propose(second, entry("d-3"))
    there, once = sync._Branch._there, [True]

    def late(branch: sync._Branch) -> str:
        found = there(branch)
        if once:
            once.clear()
            synced(second)
        return found

    monkeypatch.setattr(sync._Branch, "_there", late)
    assert synced(first) == (1, 1)
    assert (first.shelf.root / "decisions" / "d-3.md").exists()


def test_the_same_entry_changed_on_both_sides(first: Folder, remote: Path) -> None:
    second = clone(remote, "second")
    first.settle("d-1", "confirmed", PERSON, at=AT)
    second.settle("d-1", "withdrawn", PERSON, at=LATER)
    propose(second, entry("d-2"))
    synced(first)
    for _ in range(2):  # nothing is half done, so it can be tried again
        assert "a file was changed here and elsewhere" in trouble(second, "decisions/d-1.md")
        explained = second.explain("d-1", HERE)
        assert explained.entry and explained.entry.status == "withdrawn"
        assert not git(second.shelf.root, "status", "--porcelain")
    for by in ("", "agent-b", "process:tests"):
        assert "only a person may drop" in sync.sync(second, keep="mine", by=by).problem
    done = sync.sync(second, keep="mine", by=PERSON)
    assert (done.saved, done.loaded, done.problem) == (2, 0, "")
    assert synced(first) == (0, 2)
    for memory in (first, second):
        explained = memory.explain("d-1", HERE)
        assert explained.entry and explained.entry.status == "withdrawn"


def test_the_file_from_elsewhere_can_hold_too(first: Folder, remote: Path) -> None:
    second = clone(remote, "second")
    propose(first, entry("d-2"))
    confirm(first, "d-1")
    synced(first)
    second.settle("d-1", "disputed", "agent-b", at=LATER)
    propose(second, entry("d-3"))
    done = sync.sync(second, keep="theirs")
    assert (done.saved, done.loaded, done.problem) == (1, 2, "")
    assert second.get("newt", HERE).entries[0].status == "confirmed"
    assert synced(first) == (0, 1)
    assert git(remote, "ls-tree", "-r", BRANCH) == git(second.shelf.root, "ls-tree", "-r", "HEAD")


@pytest.mark.parametrize(("keep", "events", "status"), [("mine", 1, "disputed"), ("theirs", 2, "assumed")])
def test_a_run_and_its_log_come_from_the_same_side(
    first: Folder, remote: Path, keep: sync.Keep, events: int, status: str
) -> None:
    """The log was changed only there, but it says what the entry there is about."""
    first.record([event("a1", 1)], AGENT)
    synced(first)
    second = clone(remote, "second")
    first.record([event("a1", 2, text="Saw a newt")], AGENT)
    synced(first)
    second.settle("a1", "disputed", "agent-b", at=LATER)
    assert "a file was changed here and elsewhere" in trouble(second, "episodes/a1.md", "episodes/a1.jsonl")
    assert not sync.sync(second, keep=keep).problem
    sync.sync(first)
    for memory in (first, second):
        found = memory.explain("a1", HERE).entry
        assert found and (found.status, len(memory.shelf.log("a1"))) == (status, events)
        assert found.body.startswith(f"Events: {events}.")


def test_an_agent_settles_only_what_no_person_has_settled(first: Folder, remote: Path) -> None:
    propose(first, entry("d-2"))
    synced(first)
    second = clone(remote, "second")
    for memory, by, at in ((first, "agent-a", AT), (second, "agent-b", LATER)):
        assert not memory.settle("d-2", "disputed", by, at=at).problem
    propose(second, entry("d-3"))
    synced(first)
    assert not sync.sync(second, keep="mine").problem
    path = first.shelf.root / "decisions" / "d-3.md"
    synced(first)
    path.write_text("---\ntype: [\n---\n", "utf-8")  # a person may have settled it, and nobody can tell
    assert "need a look" in sync.sync(first).problem
    confirm(second, "d-3")
    assert "only a person may drop" in sync.sync(second, keep="mine").problem
    assert "only a person may drop" in sync.sync(second, keep="theirs").problem
    path.unlink()  # so nobody has settled what is there
    synced(first)
    assert "a file was changed here and elsewhere" in trouble(second, "decisions/d-3.md", "theirs: it isn't there")
    assert not sync.sync(second, keep="mine").problem


@pytest.mark.parametrize("keep", get_args(sync.Keep))
@pytest.mark.parametrize("last", ["the one who purged it", "the one who changed it"])
def test_a_purge_holds_against_every_change(first: Folder, remote: Path, last: str, keep: sync.Keep) -> None:
    """Also if somebody says which file holds, because they may mean another one."""
    first.record([event("a1", 1, text="Saw a newt"), event("a1", 2, "task-closed")], AGENT)
    propose(first, entry("d-2"))
    synced(first)
    second = clone(remote, "second")
    assert not first.purge(["d-1", "a1"], PERSON).problem
    confirm(second, "d-1")
    second.record([event("a1", 3, text="Saw a frog")], AGENT)
    propose(second, entry("d-3"))
    order = [first, second] if last == "the one who changed it" else [second, first]
    if keep:
        first.settle("d-2", "withdrawn", PERSON, at=AT)
        second.settle("d-2", "disputed", PERSON, at=AT)
    synced(order[0])
    done = sync.sync(order[1], keep=keep, by=PERSON)
    assert not done.problem
    synced(order[0])
    for memory in order:
        assert memory.get("newt", HERE).entries == () and memory.explain("d-1", HERE).removed
        assert sorted(path.name for path in memory.shelf.root.glob("[a-q]*/*")) == ["d-2.md", "d-3.md"]
    there = git(remote, "ls-tree", "-r", "--name-only", BRANCH).split()
    assert [path for path in there if path.startswith(("decisions", "episodes"))] == [
        *("decisions/d-2.md", "decisions/d-3.md"),
    ]
    if last == "the one who changed it":  # and else it was there before anybody purged it
        for text in ("Saw a frog", '"confirmed"'):
            assert text in everything(second.shelf.root) and text not in everything(remote)


def test_what_was_purged_and_comes_back_to_the_branch_is_taken_out(first: Folder, remote: Path) -> None:
    """Somebody may have sent an older commit with Git, and not with sync."""
    second = clone(remote, "second")
    old = git(remote, "rev-parse", BRANCH).strip()
    assert not first.purge(["d-1"], PERSON).problem
    synced(first)
    root = second.shelf.root
    git(root, "fetch", "--quiet")
    git(root, "reset", "--quiet", "--hard", f"origin/{BRANCH}")
    git(root, "checkout", "--quiet", old, "--", "decisions/d-1.md")
    git(root, *ME, "commit", "--quiet", "-m", "By hand")
    git(root, "push", "--quiet")
    assert not sync.sync(first, new_history=True, by=PERSON).problem
    assert "decisions/d-1.md" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)
    assert not list(first.shelf.root.glob("decisions/*"))


def test_what_was_purged_before_it_could_be_saved_is_never_sent(first: Folder, remote: Path) -> None:
    remote.rename(remote.with_name("away.git"))
    propose(first, entry("d-2", title="The olm sleeps"))
    assert "is only here" in sync.sync(first).problem
    propose(first, entry("d-3"))
    assert not first.purge(["d-2"], PERSON).problem
    remote.with_name("away.git").rename(remote)
    assert synced(first) == (2, 0)
    assert "The olm sleeps" not in everything(remote)


def test_what_was_purged_and_comes_back_by_hand_is_not_sent(first: Folder, remote: Path) -> None:
    path = first.shelf.root / "decisions" / "d-1.md"
    before = path.read_bytes()
    assert not first.purge(["d-1"], PERSON).problem
    synced(first)
    path.write_bytes(before)
    propose(first, entry("d-2"))
    said = sync.sync(first, here=True)
    assert said.saved == 1 and "decisions/d-1.md" in said.problem  # the person who put it there may still need it
    assert "decisions/d-1.md" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)
    path.unlink()
    assert synced(first) == (0, 0)


def older(remote: Path) -> str:
    """All that is in any commit of the branch."""
    return git(remote, "log", "--patch", BRANCH)


def test_a_new_history_has_nothing_of_what_was_purged(first: Folder, remote: Path) -> None:
    second, third, late = (clone(remote, name) for name in ("second", "third", "late"))
    propose(first, entry("d-2", title="The olm sleeps"))
    synced(first)
    synced(second)
    synced(third)
    confirm(second, "d-2")  # and it is not saved yet
    propose(second, entry("d-3"))
    assert not first.purge(["d-2"], PERSON).problem
    propose(first, entry("d-4"))
    for by in ("", AGENT.name, "process:tests"):
        assert "only a person may drop the history" in sync.sync(first, new_history=True, by=by).problem
    assert "The olm sleeps" in older(remote)
    done = sync.sync(first, new_history=True, by=PERSON)
    assert (done.saved, done.problem) == (3, "")
    assert "The olm sleeps" not in older(remote)
    assert len(git(remote, "rev-list", BRANCH).split()) == 1
    propose(first, entry("d-5"))
    assert synced(first) == (1, 0)

    assert synced(second) == (1, 4)  # d-3 goes there; d-2 goes away, and its mark, d-4 and d-5 come
    assert synced(third) == (0, 5)
    assert synced(first) == (0, 1)
    assert not sync.sync(second, new_history=True, by=PERSON).problem  # and once more, on another machine
    propose(third, entry("d-6"))
    assert synced(third) == (1, 0)
    propose(late, entry("d-7"))
    said = trouble(late)  # it has never synced, so nobody knows what is new in it
    assert "another memory, or this one with a new history" in said and "into a new folder" in said
    for memory in (first, second):
        synced(memory)
        assert sorted(path.stem for path in memory.shelf.root.glob("decisions/*")) == [
            "d-1",
            "d-3",
            "d-4",
            "d-5",
            "d-6",
        ]
        assert git(memory.shelf.root, "rev-parse", "HEAD") == git(remote, "rev-parse", BRANCH)
    assert "The olm sleeps" not in older(remote)
    root = second.shelf.root  # as the guide says
    git(root, "reflog", "expire", "--expire=now", "--all")
    git(root, "gc", "--quiet", "--prune=now")
    assert "The olm sleeps" not in git(root, "log", "--patch", "--all")
    assert "About d-3" in everything(root) and "The olm sleeps" not in everything(root)


def test_a_short_clone_goes_over_to_a_new_history_too(first: Folder, remote: Path) -> None:
    propose(first, entry("d-2"))
    synced(first)
    second = clone(remote, "second", "--depth", "1")
    is_short = ("rev-parse", "--is-shallow-repository")
    assert git(second.shelf.root, *is_short).strip() == "true"
    assert synced(second) == (0, 0)
    assert git(second.shelf.root, *is_short).strip() == "false"
    assert not sync.sync(first, new_history=True, by=PERSON).problem
    propose(second, entry("d-3"))
    assert synced(second) == (1, 0)
    assert len(git(remote, "rev-list", BRANCH).split()) == 2


def test_the_same_entry_changed_before_and_after_a_new_history(first: Folder, remote: Path) -> None:
    second = clone(remote, "second")
    synced(second)
    second.settle("d-1", "disputed", "agent-b", at=LATER)
    confirm(first, "d-1")
    assert not sync.sync(first, new_history=True, by=PERSON).problem
    for _ in range(2):
        assert "a file was changed here and elsewhere" in trouble(second, "decisions/d-1.md", "disputed", "confirmed")
    assert "only a person may drop" in sync.sync(second, keep="mine").problem
    assert not sync.sync(second, keep="theirs").problem
    assert second.get("newt", HERE).entries[0].status == "confirmed"
    assert len(git(remote, "rev-list", BRANCH).split()) == 1  # nothing of it is new there


@pytest.mark.parametrize("when", ["before it is sent", "after it is sent"])
def test_a_new_history_that_is_disturbed(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    second = clone(remote, "second")
    propose(second, entry("d-2"))
    run = sync._Branch._git

    def disturbed(branch: sync._Branch, *command: str) -> subprocess.CompletedProcess[str]:
        if command[0] != "push" or not any("force" in each for each in command):
            return run(branch, *command)
        monkeypatch.setattr(sync._Branch, "_git", run)
        if when == "before it is sent":
            synced(second)  # somebody else saves
            return run(branch, *command)
        run(branch, *command)
        raise OSError(errno.EIO, "the power is gone")

    monkeypatch.setattr(sync._Branch, "_git", disturbed)
    said = sync.sync(first, new_history=True, by=PERSON).problem
    assert ("still has its old history" in said) == (when == "before it is sent")
    assert synced(first) == ((0, 1) if when == "before it is sent" else (0, 0))
    propose(first, entry("d-3"))
    assert synced(first) == (1, 0)
    assert git(first.shelf.root, "rev-parse", "HEAD") == git(remote, "rev-parse", BRANCH)


def test_what_was_loaded_counts_also_if_nothing_could_be_sent(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = clone(remote, "second")
    synced(second)
    propose(first, entry("d-2"))
    synced(first)
    propose(second, entry("d-3"))
    run = sync._Branch._git

    def no_push(branch: sync._Branch, *command: str) -> subprocess.CompletedProcess[str]:
        return run(branch, *command) if command[0] != "push" else subprocess.CompletedProcess(command, 1, "", "no")

    monkeypatch.setattr(sync._Branch, "_git", no_push)
    assert "could not be saved" in sync.sync(second).problem and second.explain("d-2", HERE).entry
    monkeypatch.setattr(sync._Branch, "_git", run)
    confirm(first, "d-2")
    assert not sync.sync(first, new_history=True, by=PERSON).problem
    assert synced(second) == (1, 1)  # only one side has changed d-2
    explained = second.explain("d-2", HERE)
    assert explained.entry and explained.entry.status == "confirmed"


def test_another_memory_that_was_begun_again_stays_apart(first: Folder, remote: Path, tmp_path: Path) -> None:
    folder.create(tmp_path / "other", "Another title")
    other = Folder(tmp_path / "other")
    git(tmp_path, "init", "--quiet", "--bare", "other.git")
    assert not sync.sync(other, remote=(tmp_path / "other.git").as_uri()).problem
    assert not sync.sync(other, new_history=True, by=PERSON).problem
    git(tmp_path / "other", "push", "--quiet", "--force", remote.as_uri(), BRANCH)  # somebody mixed them up
    propose(first, entry("d-2"))
    before = git(remote, "rev-parse", BRANCH)
    assert "another memory, or this one with a new history" in trouble(first)
    assert (first.shelf.root / "decisions" / "d-2.md").exists() and git(remote, "rev-parse", BRANCH) == before


def test_what_hooks_write_into_a_message_is_taken_off(first: Folder, remote: Path, tmp_path: Path) -> None:
    """A person may have hooks for all of their projects.  One that checks something still counts."""
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    git(first.shelf.root, "config", "core.hooksPath", hooks.as_posix())

    def hook(name: str, text: str) -> None:
        (hooks / name).write_bytes(f"#!/bin/sh\n{text}\n".encode())
        (hooks / name).chmod(0o755)

    hook("commit-msg", 'echo "Signed-off-by: a@example.com" >> "$1"')
    propose(first, entry("d-2"))
    assert synced(first) == (1, 0)
    assert "a@example.com" not in git(remote, "log", "--format=%B", BRANCH)
    hook("pre-push", "echo Not today >&2; exit 1")
    propose(first, entry("d-3"))
    assert "could not be saved to origin" in trouble(first, "Not today")


@pytest.mark.parametrize("begun", ["merge", "cherry-pick", "revert"])
def test_a_merge_that_is_half_done_is_not_saved(first: Folder, remote: Path, begun: str) -> None:
    """Git writes both versions into one file, and to add it would say that this is settled."""
    second = clone(remote, "second")
    confirm(first, "d-1")
    synced(first)
    root = second.shelf.root
    path = root / "decisions" / "d-1.md"
    for status in ("withdrawn", "disputed"):
        path.write_text(
            path.read_text("utf-8").replace('"assumed"', f'"{status}"').replace("withdrawn", status), "utf-8"
        )
        git(root, *ME, "commit", "--quiet", "--all", "-m", status)
    git(root, "fetch", "--quiet")
    what = "HEAD~1" if begun == "revert" else f"origin/{BRANCH}"
    done = subprocess.run(["git", *ME, begun, what], cwd=root, capture_output=True, check=False)
    assert done.returncode and "<<<<<<<" in path.read_text("utf-8")

    def state() -> list[str]:
        return [git(remote, "rev-parse", BRANCH), git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain")]

    before = state()
    for keep in get_args(sync.Keep):
        assert "is half done" in sync.sync(second, keep=keep).problem
    assert state() == before


def test_two_changes_of_one_entry_are_never_put_together(first: Folder, remote: Path) -> None:
    """A person would have confirmed a text that they never saw."""
    second = clone(remote, "second")
    propose(first, entry("d-2", body="\n".join(f"Line {n}." for n in range(20))))
    synced(first)
    synced(second)
    confirm(second, "d-2")
    synced(second)
    path = first.shelf.root / "decisions" / "d-2.md"
    path.write_text(path.read_text("utf-8").replace("Line 19.", "Line 19 is new."), "utf-8")
    assert "a file was changed here and elsewhere" in trouble(first, "decisions/d-2.md")
    explained = first.explain("d-2", HERE)
    assert explained.entry and "is new" in explained.entry.body and explained.entry.status == "assumed"


def test_a_change_never_ends_up_in_another_entry(first: Folder, remote: Path) -> None:
    """Git's usual way to merge takes a new file that is like one that is gone for the same file."""
    second = clone(remote, "second")
    body = "\n".join(f"Line {n}." for n in range(20))
    propose(first, entry("d-2", body=body))
    synced(first)
    synced(second)
    confirm(second, "d-2")
    synced(second)
    assert not first.purge(["d-2"], PERSON).problem
    propose(first, entry("d-3", body=body))
    synced(first)
    assert first.explain("d-2", HERE).removed
    explained = first.explain("d-3", HERE)
    assert explained.entry and explained.entry.status == "assumed" and not explained.entry.confirmed


def test_a_new_file_never_takes_the_place_of_one_that_moved(first: Folder, remote: Path) -> None:
    """The same with a move that sync can't see as a change of the same file: only one side has touched each path."""
    second = clone(remote, "second")
    root = first.shelf.root
    git(root, "mv", "decisions", "facts")
    (second.shelf.root / "decisions" / "d-9.md").write_text("new", "utf-8")
    synced(first)
    assert "need a look" in sync.sync(second).problem
    assert sorted(path.name for path in (second.shelf.root / "decisions").iterdir()) == ["d-9.md"]


def test_two_decisions_for_the_same_key_are_noticed(first: Folder, remote: Path) -> None:
    second = clone(remote, "second")
    for memory, id in ((first, "d-2"), (second, "d-3")):
        propose(memory, entry(id, key="pond"))
        confirm(memory, id)
    synced(first)
    done = sync.sync(second)
    assert (done.saved, done.loaded) == (1, 1)
    assert done.problem == "it is saved and loaded, but 1 of the files need a look"
    assert trouble(first, "/decisions/d-3.md: d-2 is confirmed for the key pond too") == done.problem
    assert not second.settle("d-3", "withdrawn", PERSON, at=LATER).problem
    assert synced(second) == (1, 0)


def test_what_was_purged_is_gone_for_all(first: Folder, remote: Path) -> None:
    second = clone(remote, "second")
    assert not first.purge(["d-1"], PERSON).problem
    assert synced(first) == (2, 0)
    assert synced(second) == (0, 2)
    assert second.explain("d-1", HERE).removed
    assert "is taken" in second.propose(entry("d-1")).problem


def test_a_secret_that_someone_wrote_by_hand_is_not_sent(first: Folder, remote: Path) -> None:
    before = git(remote, "rev-parse", BRANCH)
    path = first.shelf.root / "decisions" / "d-1.md"
    clean = path.read_bytes()
    path.write_bytes(clean + f"\nLog in with ghp_{'a1B2' * 9}\n".encode())
    assert "a file seems to hold a GitHub token" in trouble(first, "decisions/d-1.md")
    assert "ghp_" not in sync.sync(first, here=True).problem
    assert git(remote, "rev-parse", BRANCH) == before == git(first.shelf.root, "rev-parse", "HEAD")
    path.write_bytes(clean)  # as text, Windows would end each line in another way
    assert synced(first) == (0, 0)


def test_a_secret_that_someone_committed_by_hand_is_not_sent(first: Folder, remote: Path) -> None:
    before = git(remote, "rev-parse", BRANCH)
    root, secret = first.shelf.root, f"ghp_{'a1B2' * 9}"
    path = root / "decisions" / "d-1.md"
    clean = path.read_bytes()
    path.write_bytes(clean + f"\nLog in with {secret}\n".encode())
    git(root, *ME, "commit", "--quiet", "--all", "-m", "By hand")
    assert "a file seems to hold a GitHub token" in trouble(first, "d-1.md")
    assert git(remote, "rev-parse", BRANCH) == before
    path.write_bytes(clean)  # then only an older version here has it
    assert synced(first) == (0, 0)
    assert secret not in everything(remote)


def test_a_file_that_git_ignores_is_not_forgotten(first: Folder, remote: Path, tmp_path: Path) -> None:
    """A person may have told Git so, for all of their projects."""
    (tmp_path / "ignored").write_text("*.jsonl\n", "utf-8")
    git(first.shelf.root, "config", "core.excludesFile", str(tmp_path / "ignored"))
    first.record([event("a1", 1)], AGENT)
    assert "Git was told to ignore a file" in trouble(first, "episodes/a1.jsonl")
    git(first.shelf.root, "config", "--unset", "core.excludesFile")
    assert synced(first) == (2, 0)


def test_secrets_that_were_left_out_of_events_do_not_stop_it(first: Folder) -> None:
    data = {"password": "hunter2hunter2", "text": "password: hunter2hunter2", "more": ["a", {"api-key": "k9k9k9k9"}]}
    assert first.record([event("a1", 1, "step", **data)], AGENT).secrets == 3
    assert synced(first) == (2, 0)


def test_only_the_memory_is_sent(first: Folder, remote: Path) -> None:
    root = first.shelf.root
    (root / "notes.txt").write_text("mine", "utf-8")
    (root / "decisions" / ".d-9.md.swp").write_text("half", "utf-8")
    (root / "decisions" / ".editor").mkdir()
    (root / "decisions" / ".editor" / "open.json").write_text("{}", "utf-8")
    propose(first, entry("d-2"))
    for name in ("d-1.md~", "d-1.md.bak"):  # if the entry is purged, nobody thinks of these
        (root / "decisions" / name).write_text("as it was", "utf-8")
    git(root, "config", "core.excludesFile", str(root.parent / "ignored"))
    (root.parent / "ignored").write_text("*.bak\n", "utf-8")
    assert synced(first) == (1, 0)
    assert synced(first) == (0, 0)
    assert (root / "decisions" / "d-1.md~").read_text("utf-8") == "as it was"
    assert "as it was" not in everything(remote)
    assert sorted(git(remote, "ls-tree", "-r", "--name-only", BRANCH).split()) == [
        *(".gitattributes", "decisions/d-1.md", "decisions/d-2.md", "index.md"),
    ]
    git(root, "add", "notes.txt")
    git(root, *ME, "commit", "--quiet", "-m", "x")
    assert "holds more than a memory" in trouble(first, "notes.txt")


def test_a_stray_file_with_the_name_of_an_entry_takes_no_choice() -> None:
    """It is no part of the memory, so nobody is asked which one holds, and the change of the entry stays."""
    was = {"decisions/d-1.md": "a", "decisions/d-1": "x"}
    mine, theirs = was | {"decisions/d-1.md": "b"}, was | {"decisions/d-1": "y"}
    for one, other in ((mine, theirs), (theirs, mine)):
        assert sync.merged(was, one, other, "") == ({"decisions/d-1.md": "b"}, [])


@pytest.mark.parametrize("where", ["here", "on the branch"])
def test_a_backup_copy_that_somebody_committed_is_taken_out(first: Folder, remote: Path, where: str) -> None:
    """A purge of the entry wouldn't find it, so its text would stay there."""
    second = clone(remote, "second")
    memory = first if where == "here" else second
    copy = memory.shelf.root / "decisions" / "d-1.md~"
    copy.write_text("as it was", "utf-8")
    git(memory.shelf.root, "add", "--all")
    git(memory.shelf.root, *ME, "commit", "--quiet", "-m", "x")
    if where == "on the branch":
        git(memory.shelf.root, "push", "--quiet")
        third = clone(remote, "third")
        copy.write_text("as it is now", "utf-8")
        git(memory.shelf.root, *ME, "commit", "--quiet", "--all", "-m", "x")
        git(memory.shelf.root, "push", "--quiet")
        propose(third, entry("d-3"))
        assert synced(third) == (2, 0)  # and nobody has to say which copy holds
    said = copy.read_text("utf-8")
    propose(first, entry("d-2"))
    synced(first)
    assert "d-1.md~" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)
    assert (where == "here") == ("as it was" not in everything(remote))
    synced(second)
    assert "d-1.md~" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)
    assert copy.read_text("utf-8") == said  # whoever made it still has it
    assert not sync.sync(first, new_history=True, by=PERSON).problem
    assert "d-1.md~" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)


@pytest.mark.parametrize("path", ["facts/x.md", ".agent-memory/unfinished.json", "removed"])
def test_nothing_is_loaded_that_leads_elsewhere(first: Folder, remote: Path, path: str) -> None:
    """Whoever can write to the branch could otherwise have any file read or changed, on every machine that loads it."""
    second = clone(remote, "second").shelf.root
    hash = git(second, "hash-object", "-w", "index.md").strip()
    mode = "100644" if path.startswith(".agent") else "120000"
    git(second, "update-index", "--add", "--cacheinfo", f"{mode},{hash},{path}")
    git(second, *ME, "commit", "--quiet", "-m", "x")
    git(second, "push", "--quiet")
    before = the_memory(first)
    assert "nothing was loaded" in trouble(first, path)
    assert the_memory(first) == before
    new = Folder(remote.parent / "new")
    assert "nothing was loaded" in sync.sync(new, remote=remote.as_uri()).problem
    assert the_memory(new) == []
    # Somebody has cloned it by hand, and so has the file or link already.
    cloned = clone(remote, "cloned")
    before = the_memory(cloned)
    assert sync.sync(cloned).problem
    assert the_memory(cloned) == before


def test_no_link_is_saved(first: Folder, remote: Path) -> None:
    (first.shelf.root / "facts").mkdir()
    try:
        (first.shelf.root / "facts" / "x.md").symlink_to(remote / "HEAD")
    except OSError:
        pytest.skip("this system allows no links here")
    assert "a file is a link" in trouble(first, "facts/x.md")
    assert git(first.shelf.root, "diff", "--cached", "--name-only") == ""
    git(first.shelf.root, "add", "facts/x.md")
    git(first.shelf.root, *ME, "commit", "--quiet", "-m", "x")
    assert "a file is a link" in trouble(first, "facts/x.md")
    assert "facts" not in git(remote, "ls-tree", "-r", "--name-only", BRANCH)


def test_nobody_is_named_in_the_history(first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for setting in ("user.email", "author.email", "committer.name"):
        git(first.shelf.root, "config", setting, "ada@private.example")
    git(first.shelf.root, "config", "commit.gpgSign", "true")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "ada")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "ada@private.example")
    propose(first, entry("d-2"))
    synced(first)
    assert set(git(remote, "log", "--format=%an %ae %cn %ce", BRANCH).split()) == {
        "agent-memory",
        "agent-memory@example.invalid",
    }


def test_a_commit_says_no_time_zone(first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    propose(first, entry("d-2"))
    synced(first)
    assert git(remote, "log", "-1", "--format=%ad %cd", "--date=format:%z", BRANCH).split() == ["+0000", "+0000"]


def test_a_commit_that_can_say_who_made_it_is_not_sent(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its files are, in a commit that sync makes."""
    for n, more in enumerate((ME, ("-c", "user.name=b", "-c", "user.email=b@example.com")), 2):
        propose(first, entry(f"d-{n}"))
        git(first.shelf.root, "add", "decisions")
        monkeypatch.setenv("GIT_COMMITTER_DATE", "@1 +0900")
        git(first.shelf.root, *more, "commit", "--quiet", "-m", "By hand, says a@example.com")
        monkeypatch.delenv("GIT_COMMITTER_DATE")
    propose(first, entry("d-4"))
    assert synced(first) == (3, 0)
    said = git(remote, "log", "--format=%ae %ce %ci %B", BRANCH)
    assert "@example.com" not in said and "+0900" not in said and "By hand" not in said
    assert len(git(remote, "rev-list", BRANCH).split()) == 2


def test_a_first_commit_by_hand(tmp_path: Path, remote: Path) -> None:
    folder.create(tmp_path / "first")
    memory = Folder(tmp_path / "first")
    git(tmp_path / "first", "init", "--quiet", "-b", BRANCH)
    git(tmp_path / "first", "add", "--all")
    git(tmp_path / "first", *ME, "commit", "--quiet", "-m", "By hand")
    done = sync.sync(memory, remote=remote.as_uri())
    assert (done.saved, done.loaded, done.problem) == (2, 0, "")
    assert git(remote, "log", "--format=%an %s", BRANCH).splitlines() == [f"{sync.NAME} {sync.SAVED}"]


def test_only_what_was_looked_at_is_sent(first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    look = sync._Branch._check

    def then_commit(branch: sync._Branch, head: str, there: str) -> None:
        look(branch, head, there)
        git(first.shelf.root, *ME, "commit", "--quiet", "--allow-empty", "-m", "A moment later")

    monkeypatch.setattr(sync._Branch, "_check", then_commit)
    propose(first, entry("d-2"))
    assert synced(first) == (1, 0)
    assert git(remote, "log", "-1", "--format=%s", BRANCH).strip() == "Save the memory"


def test_a_new_machine_needs_only_the_address(first: Folder, remote: Path, tmp_path: Path) -> None:
    second = Folder(tmp_path / "far" / "second")
    done = sync.sync(second, remote=remote.as_uri())
    assert (done.saved, done.loaded, done.problem) == (0, 3, "")
    assert contract.recalled(second, "newt") == ["d-1"]
    propose(second, entry("d-2"))
    done = sync.sync(second, remote=remote.as_uri())  # the same command does no harm later
    assert (done.saved, done.loaded, done.problem) == (1, 0, "")
    assert synced(first) == (0, 1)


def test_so_does_the_first_one(tmp_path: Path, remote: Path) -> None:
    address = remote.as_uri()
    memory = Folder(tmp_path / "first")
    assert "make one with init" in sync.sync(memory, remote=address).problem
    folder.create(tmp_path / "first")
    done = sync.sync(memory, remote=address)
    assert (done.saved, done.loaded, done.problem) == (2, 0, "")
    folder.create(tmp_path / "other", "Another title")  # or both could make the same commit in the same second
    assert "holds another memory" in sync.sync(Folder(tmp_path / "other"), remote=address).problem
    login = address.replace("file://", "file://ada:hunter2@")
    git(tmp_path / "other", "remote", "set-url", "origin", login.replace("remote.git", "more.git"))
    said = sync.sync(Folder(tmp_path / "other"), remote=address, here=True).problem
    assert "has another remote already" in said and "more.git" in said and "hunter2" not in said
    git(tmp_path / "other", "remote", "set-url", "origin", login)  # only the login is an old one
    assert "holds another memory" in sync.sync(Folder(tmp_path / "other"), remote=address).problem
    assert git(tmp_path / "other", "remote", "get-url", "origin").strip() == address


def test_where_no_memory_can_be_loaded_to(first: Folder, remote: Path, tmp_path: Path) -> None:
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "mine.txt").write_text("mine", "utf-8")
    assert "holds something else" in sync.sync(Folder(tmp_path / "full"), remote=remote.as_uri()).problem
    inside = Folder(first.shelf.root / "deep")
    assert "needs a Git repository of its own" in sync.sync(inside, remote=remote.as_uri()).problem
    closed = project.memory(tmp_path)
    assert f"there is no {project.SETTINGS}" in sync.sync(closed, remote=remote.as_uri()).problem
    assert not (tmp_path / ".git").exists()
    for each in first.shelf.root.iterdir():
        if each.name != ".git":
            shutil.rmtree(each) if each.is_dir() else each.unlink()
    git(first.shelf.root, *ME, "commit", "--quiet", "--allow-empty", "-m", "Only here")
    assert "`git reset --hard` brings them back" in sync.sync(first, remote=remote.as_uri()).problem
    gone = (remote.parent / "nowhere.git").as_uri()
    assert "can't be reached" in sync.sync(Folder(tmp_path / "new"), remote=gone).problem


def test_the_ends_of_lines_stay_as_they_are(first: Folder, remote: Path) -> None:
    git(first.shelf.root, "config", "core.autocrlf", "true")
    second = clone(remote, "second", "-c", "core.autocrlf=true")
    ours, theirs = ((memory.shelf.root / "decisions" / "d-1.md").read_bytes() for memory in (first, second))
    assert ours == theirs


def test_where_it_cannot_work(first: Folder, remote: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "only a memory in a folder" in sync.sync(InMemory()).problem
    assert "there is no memory in" in trouble(Folder(tmp_path / "nowhere"), str(tmp_path))
    folder.create(tmp_path / "plain", "Another title")
    plain = Folder(tmp_path / "plain")
    assert "is in no Git repository" in trouble(plain)
    git(tmp_path / "plain", "init", "--quiet", "-b", BRANCH)
    assert "has no remote" in trouble(plain)
    git(tmp_path / "plain", "remote", "add", "origin", remote.as_uri())
    assert "holds another memory" in trouble(plain)
    folder.create(first.shelf.root / "deep")
    assert "needs a Git repository of its own" in trouble(Folder(first.shelf.root / "deep"), str(tmp_path))
    git(first.shelf.root, "checkout", "--quiet", "--detach")
    assert "is on no branch" in trouble(first)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert "Git is not installed" in sync.sync(first).problem


def test_a_failure_of_the_machine_is_an_answer(first: Folder, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **more: object) -> None:
        raise PermissionError(errno.EACCES, "nobody may start this", str(first.shelf.root))

    monkeypatch.setattr(subprocess, "run", fail)
    assert sync.sync(first).problem == "nobody may start this"
    assert repr(str(first.shelf.root)) in sync.sync(first, here=True).problem


@pytest.mark.parametrize(
    ("wrong", "damage"),
    [
        *((wrong, "zeros") for wrong in ("ls-tree", "ls-files", "diff", "update-index")),
        *((wrong, damage) for wrong in ("ls-tree", "ls-files") for damage in ("a zero in between", "a start missing")),
        ("ls-tree", "nothing"),
        ("ls-tree", "a file missing"),
    ],
)
def test_nothing_is_lost_if_git_answers_wrongly(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch, wrong: str, damage: str
) -> None:
    """As on a damaged disk, where a file can come back as zeros and nothing says so."""
    second = clone(remote, "second")
    propose(first, entry("d-2"))
    synced(first)
    propose(second, entry("d-3"))
    git_itself = sync._Branch._run

    def run(self: Any, *command: str, given: bytes = b"", **more: Any) -> subprocess.CompletedProcess[bytes]:
        if command[0] == wrong == "update-index":
            given = b"\0".join(given.split(b"\0")[1:])  # it leaves out a file
        done = git_itself(self, *command, given=given, **more)
        if command[0] == wrong != "update-index":
            half = len(done.stdout) // 2
            done.stdout = {
                "zeros": bytes(len(done.stdout)),
                "a zero in between": done.stdout[:half] + b"\0" + done.stdout[half:],
                "a start missing": done.stdout[60:],
                "nothing": b"",
                "a file missing": done.stdout.partition(b"\0")[2],
            }[damage]
        return done

    with monkeypatch.context() as patched:
        patched.setattr(sync._Branch, "_run", run)
        lost = wrong == "update-index" or damage in ("nothing", "a file missing")
        said = "so some would be lost" if lost else f"git {wrong} has given an answer that makes no"
        assert said in sync.sync(second).problem
    assert synced(second) == (1, 1)
    assert synced(first) == (0, 1)
    assert {"d-1", "d-2", "d-3"} <= {path.stem for path in the_memory(first)} & {
        path.stem for path in the_memory(second)
    }


def test_nothing_is_lost_if_one_list_leaves_out_a_file(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In any one of them: of what both began with, of what is here, of what is there, and of what comes of them."""
    second = clone(remote, "second")
    propose(first, entry("d-2"))
    synced(first)
    propose(second, entry("d-3"))
    list_them = sync._Branch._files
    for place in range(7):  # for the first six, a list of a commit and one of the tree that is made of it take turns
        lists = itertools.count()

        def files(branch: sync._Branch, commit: str, place: int = place, lists: Any = lists) -> dict[str, str]:
            found = list_them(branch, commit)
            return dict([*found.items()][1:]) if next(lists) == place else found

        with monkeypatch.context() as patched:
            patched.setattr(sync._Branch, "_files", files)
            said = "did not list all files" if place in (0, 2, 4) else "did not take all files"
            assert said in sync.sync(second).problem, place
    assert synced(second) == (1, 1)
    assert synced(first) == (0, 1)
    assert {"d-1", "d-2", "d-3"} <= {path.stem for path in the_memory(second)}


def test_a_remote_that_is_away(first: Folder, remote: Path) -> None:
    remote.rename(remote.with_name("away.git"))
    propose(first, entry("d-2"))
    assert "origin can't be reached, so what is here is only here" in trouble(first, "fatal: ")
    remote.with_name("away.git").rename(remote)
    assert synced(first) == (1, 0)


def test_a_login_in_an_address_is_not_shown() -> None:
    done = subprocess.CompletedProcess(
        ["git"], 128, "", "fatal: unable to access 'https://ada:pw1@example.com/x.git/'\n"
    )
    assert sync._said(done) == "fatal: unable to access 'https://example.com/x.git/'"


def test_the_command(first: Folder, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    propose(first, entry("d-2"))
    (first.shelf.root.parent / "home").mkdir()
    monkeypatch.chdir(first.shelf.root.parent / "home")
    Path(project.SETTINGS).write_text('folder = "../first"\n', "utf-8")
    assert cli.main(["sync"]) == 0
    assert json.loads(capsys.readouterr().out) == {"saved": 1}
    (first.shelf.root / "decisions" / "d-3.md").write_text("---\ntype: [\n---\n", "utf-8")
    for more in ([], ["--here"]):
        assert cli.main(["sync", *more]) == 2
        problem = json.loads(capsys.readouterr().out)["problem"]
        assert "1 of the files" in problem and ("d-3" in problem) == bool(more)
    Path(project.SETTINGS).write_text('folder = "../none"\n', "utf-8")
    assert cli.main(["sync"]) == 2
    assert os.listdir() == [project.SETTINGS]


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_a_person_says_it_in_a_terminal(
    first: Folder, remote: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    second = clone(remote, "second")
    propose(first, entry("d-2"))
    synced(first)
    propose(second, entry("d-3"))
    monkeypatch.chdir(remote.parent)
    Path(project.SETTINGS).write_text('folder = "second"\n', "utf-8")

    def run(*more: str, given: io.StringIO) -> tuple[int, dict[str, Any], str]:
        monkeypatch.setattr(sys, "stdin", given)
        code = cli.main(["sync", *more])
        told = capsys.readouterr()
        return code, json.loads(told.out or "{}"), told.err

    def state() -> list[Any]:
        root = second.shelf.root
        files = {path: path.read_bytes() for path in root.glob("[a-z]*/*")}
        return [git(remote, "for-each-ref"), git(root, "for-each-ref"), git(root, "status", "--porcelain"), files]

    noes = [(io.StringIO("yes\n"), "only that person can do this"), (Terminal("no\n"), "nothing was done")]
    code, _, said = run("--by", PERSON, given=Terminal("yes\n"))
    assert code and "--by only counts with" in said
    before = state()
    for given, why in noes:
        code, told, said = run("--new-history", "--by", PERSON, given=given)
        assert code and why in str(told)
        assert state() == before  # nothing was sent or loaded, although there is no conflict
    assert "for everybody and for good" in said
    code, told, _ = run("--new-history", "--by", PERSON, given=Terminal("yes\n"))
    assert not code and told == {"saved": 1, "loaded": 1}
    assert len(git(remote, "rev-list", BRANCH).split()) == 1

    synced(first)
    first.settle("d-1", "confirmed", PERSON, at=AT)
    synced(first)
    second.settle("d-1", "withdrawn", PERSON, at=LATER)
    before = [each for n, each in enumerate(state()) if n in (0, 3)]
    for given, why in noes:
        code, told, said = run("--keep", "mine", "--by", PERSON, given=given)
        assert code and why in str(told)
        assert [each for n, each in enumerate(state()) if n in (0, 3)] == before
    assert "confirmed" in said and "withdrawn" in said and "keep the version that is called mine" in said
    code, told, said = run("--keep", "mine", "--by", PERSON, given=Terminal("yes\n"))
    assert not code and told == {"saved": 1}
    code, told, said = run("--keep", "mine", "--by", PERSON, given=Terminal(""))
    assert not code and "Type yes" not in said  # there is nothing to decide
    synced(first)
    assert first.get("newt", HERE).entries[0].status == "withdrawn"


def test_the_guide_names_people_and_checks_as_they_count() -> None:
    texts = [path.read_text("utf-8") for path in (Path(__file__).parent.parent / "docs").glob("*.md")]
    names = {name for text in texts for name in re.findall(r"--by ([\w-]+:)", text)}
    assert names and names <= {entry_module.PERSON, entry_module.CHECK}
