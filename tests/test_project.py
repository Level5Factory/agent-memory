"""The settings files switch on exactly what they say, and a mistake in one never opens anything."""

from datetime import date
from pathlib import Path

import pytest

from agent_memory import contract, folder, project
from agent_memory.api import HERE, Action, Reader, Rule, Settled
from agent_memory.contract import entry, event

TODAY = date(2026, 12, 22)
SETTINGS = 'folder = "../kept"\nparts = ["decisions", "runs", "rules"]\n'
VENDORS = "[vendors.example-labs]\nchecked = 2026-01-31\n"
LISTED = Reader(vendor="example-labs")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(project.SWITCH, raising=False)
    folder.create(tmp_path / "kept")
    (tmp_path / "home" / "deep" / "down").mkdir(parents=True)
    set_up(tmp_path / "home")
    memory = project.memory(tmp_path / "home")
    contract.propose(memory, entry("d-1", title="The newt sleeps", key="newt"))
    contract.propose(memory, entry("r-1", type="Rule", title="Leave the newt", rule=Rule(answer="deny", tool="net")))
    memory.record([event("a1", 1, text="A newt was seen"), event("a1", 2, "task-closed")], contract.AGENT)
    return tmp_path / "home"


def set_up(home: Path, settings: str | None = SETTINGS, vendors: str | None = VENDORS) -> None:
    for name, text in ((project.SETTINGS, settings), (project.VENDORS, vendors)):
        (home / name).unlink(missing_ok=True)
        if text is not None:
            (home / name).write_text(text, "utf-8")


def test_the_settings_are_found_from_below(home: Path) -> None:
    (home / ".git").mkdir()
    for start in (home, home / "deep" / "down"):
        assert set(contract.recalled(project.memory(start), "newt", LISTED)) == {"d-1", "r-1", "a1"}
    assert "there is no memory.toml" in project.memory(home.parent).recall("newt", 100, HERE).problem


def test_outside_of_a_repository_only_the_folder_itself_counts(home: Path) -> None:
    """On a machine with more than one user, anybody could put settings above a folder, for example into /tmp."""
    assert contract.recalled(project.memory(home), "newt", LISTED)
    assert "no Git repository" in project.memory(home / "deep").recall("newt", 100, LISTED).problem


@pytest.mark.parametrize("worktree", [False, True])
def test_the_settings_around_a_repository_are_not_its_own(home: Path, worktree: bool) -> None:
    (home / ".git").mkdir()
    git = home / "deep" / ".git"
    git.write_text("gitdir: elsewhere", "utf-8") if worktree else git.mkdir()
    for start in (home / "deep", home / "deep" / "down"):
        assert "in this repository" in project.memory(start).recall("newt", 100, HERE).problem
    set_up(home / "deep", SETTINGS.replace("..", "../.."))
    assert contract.recalled(project.memory(home / "deep" / "down"), "newt")


@pytest.mark.parametrize(
    ("parts", "found"),
    [
        (["decisions"], {"d-1"}),
        (["runs"], {"a1"}),
        (["rules"], {"r-1"}),
        (["runs", "decisions"], {"d-1", "a1"}),
    ],
)
def test_a_part_that_is_off_does_nothing(home: Path, parts: list[str], found: set[str]) -> None:
    set_up(home, f'folder = "../kept"\nparts = {parts}\n')
    memory = project.memory(home)
    before = sorted((home.parent / "kept").rglob("*.*"))
    assert set(contract.recalled(memory, "newt")) == found
    used = {
        "decisions": memory.propose(entry("d-2")).problem,
        "runs": memory.record([event("a2", 1)], contract.AGENT).problem,
        "rules": memory.preflight(Action(tool="net"), HERE).problem,
    }
    for part, problem in used.items():
        assert ("switched off" in problem) == (part not in parts)
    for problem in (memory.get("newt", HERE).problem, memory.standing(1000, HERE).problem):
        assert ("switched off" in problem) == (parts == ["runs"])  # both also give rules
    for id, part in {"d-1": "decisions", "a1": "runs", "r-1": "rules"}.items():
        assert bool(memory.explain(id, HERE).entry) == (part in parts)
        assert bool(memory.feedback([id], "helped").problem) == (part not in parts)
        with memory.shelf.use():
            assert bool(memory.shelf.used(id).helped) == (part in parts)
        assert bool(memory.settle(id, "disputed", "x", at=contract.AT).problem) == (part not in parts)
    after = sorted((home.parent / "kept").rglob("*.*"))
    assert len(after) - len(before) == ("decisions" in parts) + 2 * ("runs" in parts)


@pytest.mark.parametrize("settings", ['folder = "../kept"\n', 'folder = "../kept"\nparts = []\n'])
def test_nothing_is_on_by_itself(home: Path, settings: str) -> None:
    set_up(home, settings)
    memory = project.memory(home)
    assert "switched off" in memory.recall("newt", 100, HERE).problem
    assert memory.preflight(Action(tool="net"), HERE).answer == "not checked"


@pytest.mark.parametrize(
    "settings",
    [
        None,
        "",
        "folder = 1",
        'folder = ""',
        'folder = "../kept"\nparts = "runs"',
        'folder = "../kept"\nparts = ["run"]',
        'folder = "../kept"\nparts = [1]',
        'folder = "../kept"\nparts = [["runs"]]',
        'folder = "~nobody-at-all/kept"\nparts = ["runs"]',
        f'folder = "../kept"\nparts = {"[" * 10_000}',
        'folder = "../kept"\npart = ["runs"]',
        'folder = "../kept"\nparts = ["runs"]\nsharing = "all"',
        'folder = "../kept"\nparts = ["runs"]\nchecks = "process:tests"',
        'folder = "../kept"\nparts = ["runs"]\nchecks = ["human:ada"]',
        'folder = "../kept"\nparts = ["runs"]\nchecks = ["process:"]',
        'folder = "../kept"\nparts = ["runs"]\nchecks = [1]',
        'folder = "../elsewhere"\nparts = ["runs"]',
        "folder = ../kept",
    ],
)
def test_a_mistake_in_the_settings_is_told_by_every_call(home: Path, settings: str | None) -> None:
    set_up(home, settings)
    memory = project.memory(home)
    problem = memory.recall("newt", 100, HERE).problem
    assert problem and str(home.parent) not in problem  # the path can name a person, or another project
    assert memory.record([event("a2", 1)], contract.AGENT).problem
    assert memory.preflight(Action(tool="net"), HERE).answer == "not checked"
    assert memory.purge(["d-1"], contract.PERSON).problem
    assert not (home.parent / "elsewhere").exists()


@pytest.mark.parametrize("word", ["off", "OFF", " 0", "false", "of", "disabled", "1", "yes", "true", "", " "])
def test_a_reviewer_can_run_without_memory(home: Path, monkeypatch: pytest.MonkeyPatch, word: str) -> None:
    monkeypatch.setenv(project.SWITCH, word)
    assert "switched off here" in project.memory(home).recall("newt", 100, HERE).problem
    for word in ("on", " ON"):
        monkeypatch.setenv(project.SWITCH, word)
        assert project.memory(home).recall("newt", 100, HERE).items


def test_only_the_checks_that_are_named_may_settle(home: Path) -> None:
    def settle(by: str, status: Settled = "confirmed") -> str:
        return project.memory(home).settle("d-1", status, by, at=contract.AT).problem

    assert "none of the checks" in settle("process:tests")
    assert "none of the checks" in settle("process:tests", "disputed")
    set_up(home, SETTINGS + 'checks = ["process:tests"]\n')
    assert "none of the checks" in settle("process:other")
    assert not settle("process:tests") and not settle(contract.PERSON)


@pytest.mark.parametrize(
    ("text", "allowed"),
    [
        (VENDORS, ("example-labs",)),
        (VENDORS + 'paths = ["src/**"]\n[vendors.other]\nchecked = 2026-12-23\n', ("example-labs", "other")),
        (VENDORS + "[vendors.other]\n", ("example-labs",)),
        ("", ()),
        ("[vendors]\n", ()),
    ],
)
def test_who_is_allowed(text: str, allowed: tuple[str, ...]) -> None:
    assert project.vendors(text, TODAY) == allowed


@pytest.mark.parametrize(
    "text",
    [
        VENDORS + "chekced = 2026-01-31\n",
        VENDORS + "[vendor.other]\nchecked = 2026-01-31\n",
        VENDORS + "[vendors.Other]\nchecked = 2026-01-31\n",
        VENDORS + '[vendors.other]\nchecked = "2026-01-31"\n',
        VENDORS + "[vendors.other]\nchecked = 2026-01-31T10:00:00\n",
        VENDORS + "[vendors.other]\nchecked = 2026-12-24\n",
        VENDORS + "[vendors.other]\nchecked = true\n",
        VENDORS + "[vendors.example-labs]\nchecked = 2026-01-31\n",
        'vendors = ["example-labs"]\n',
        "[vendors]\nexample-labs = true\n",
        "[vendors.example-labs\n",
        VENDORS + f"more = {'[' * 10_000}",
    ],
)
def test_one_mistake_shuts_out_everybody(home: Path, text: str) -> None:
    with pytest.raises(ValueError):
        project.vendors(text, TODAY)
    set_up(home, vendors=text if "12-24" not in text else text.replace("2026-12-24", "9999-12-24"))
    memory = project.memory(home)
    problem = memory.recall("newt", 100, LISTED).problem
    assert "agent-policy.toml" in problem and str(home.parent) not in problem
    assert contract.recalled(memory, "newt")


def test_without_a_list_no_hosted_model_gets_anything(home: Path) -> None:
    set_up(home, vendors=None)
    memory = project.memory(home)
    problem = memory.recall("newt", 100, LISTED).problem
    assert "agent-policy.toml" in problem and str(home.parent) not in problem
    assert contract.recalled(memory, "newt")
