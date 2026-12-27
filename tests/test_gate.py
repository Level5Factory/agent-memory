"""A project's own check sees all that is about to be written.  Whatever goes wrong with it, nothing is written."""

import json
import re
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

from agent_memory import contract, folder, gate, project
from agent_memory.api import HERE, Kept
from agent_memory.contract import entry, event
from agent_memory.store import Refused, Store

SLEEP = [sys.executable, "-c", "import time; time.sleep(20)"]  # by a program that the check starts, which stays
LONG = {"a1": [event("a1", 1, text="x" * 3_000_000)]}  # more than any system keeps for a program that doesn't read
CHECK = """
import json, sys
given = json.load(sys.stdin)
with open("seen.jsonl", "a", encoding="utf-8") as seen:
    seen.write(json.dumps(given) + "\\n")
if "unicorn" in json.dumps(given):
    print("Nobody has seen\\n a unicorn, naïve as it is.")
    sys.exit(1)
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(project.SWITCH, raising=False)
    monkeypatch.delenv(project.GATE, raising=False)
    folder.create(tmp_path / "kept")
    (tmp_path / "home").mkdir()
    settings = 'folder = "../kept"\nparts = ["decisions", "runs"]\nchecks = ["process:tests"]\ngate = true\n'
    (tmp_path / "home" / project.SETTINGS).write_text(settings, "utf-8")
    (tmp_path / "home" / "check.py").write_text(CHECK, "utf-8")
    return tmp_path / "home"


def named(monkeypatch: pytest.MonkeyPatch, *command: str) -> None:
    monkeypatch.setenv(project.GATE, json.dumps(command))


def writes(memory: Store, word: str) -> dict[str, Kept]:
    return {
        "propose": memory.propose(entry("d-1", title=f"The {word} sleeps", key="sleep")),
        "record": memory.record([event("a1", 1, text=f"Saw a {word}")], contract.AGENT),
    }


def kept(home: Path) -> set[str]:
    return {path.stem for path in (home.parent / "kept").rglob("*-1.*")} | {
        path.stem for path in (home.parent / "kept").rglob("a1.*")
    }


def test_it_sees_what_is_about_to_be_written_and_can_refuse_it(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    named(monkeypatch, sys.executable, "check.py")
    memory = project.memory(home)
    for name, answer in writes(memory, "unicorn").items():
        assert (answer.ids, answer.problem) == ((), "Nobody has seen a unicorn, naïve as it is."), name
    assert not kept(home)
    for name, answer in writes(memory, "newt").items():
        assert answer.ids and not answer.problem, name
    assert kept(home) >= {"d-1", "a1"}
    assert memory.settle("d-1", "confirmed", "process:tests", at=contract.AT).ids == ("d-1",)
    *_, proposed, recorded, settled = map(json.loads, (home / "seen.jsonl").read_text("utf-8").splitlines())
    assert proposed["entries"][0]["title"] == "The newt sleeps" and proposed["events"] == {}
    assert recorded["events"]["a1"][0]["data"] == {"text": "Saw a newt"}
    assert (settled["entries"][0]["id"], settled["entries"][0]["status"]) == ("d-1", "confirmed")


def test_it_sees_also_what_is_empty_in_an_event(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All of it is written, so what is left out for the check could hide there."""
    named(monkeypatch, sys.executable, "check.py")
    data: dict[str, Any] = {"text": "", "none": None, "zero": 0, "no": False, "list": [], "a": {"b": {}, "c": [0, ""]}}
    assert project.memory(home).record([event("a1", 1, **data)], contract.AGENT).ids
    [seen] = map(json.loads, (home / "seen.jsonl").read_text("utf-8").splitlines())
    [written] = seen["events"]["a1"]
    assert written["data"] == data and json.dumps(written["data"]) == json.dumps(data)  # 0 is not false


def test_a_name_is_found_in_what_it_gets(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A check may search the text and not read the JSON.  What nobody sees and half a character are escaped."""
    named(monkeypatch, sys.executable, "-c", "import sys; open('got', 'wb').write(sys.stdin.buffer.read())")
    memory = project.memory(home)
    assert memory.propose(entry("d-1", title="M\u00fcller, \u5c71\u7530 and \U0001f98e", key="who")).ids
    assert "M\u00fcller, \u5c71\u7530 and \U0001f98e".encode() in (home / "got").read_bytes()
    data: dict[str, Any] = {"text": "M\u00fcller\u202e \ud800", "J\u00fcrgen": [1]}
    assert memory.record([event("a1", 1, **data)], contract.AGENT).ids
    got = (home / "got").read_bytes()
    assert all(name.encode() in got for name in ("M\u00fcller\\u202e \\ud800", "J\u00fcrgen"))
    assert json.loads(got)["events"]["a1"][0]["data"] == data


def test_a_check_in_python_reads_utf_8_whatever_it_opens(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    named(monkeypatch, sys.executable, "-c", "print(open(0).encoding.lower()); raise SystemExit(1)")
    assert project.memory(home).propose(entry("d-1")).problem == "utf-8"


@pytest.mark.parametrize(
    ("name", "is_kept"), [("Ada", True), ("Red\nNewt", False), ("J\u00fcrgen", False), ('"', False)]
)
def test_the_program_in_the_guide(home: Path, monkeypatch: pytest.MonkeyPatch, name: str, is_kept: bool) -> None:
    guide = (Path(__file__).parent.parent / "docs" / "ADOPTION.md").read_text("utf-8")
    [program] = re.findall(r"^  ```python\n(.*?)^  ```", guide, re.DOTALL | re.MULTILINE)
    (home / "texts.py").write_text(textwrap.dedent(program), "utf-8")
    search = "import sys; given = sys.stdin.buffer.read().decode(); sys.exit(any(name in given for name in NAMES))"
    (home / "search.py").write_text(search.replace("NAMES", ascii(["Red\nNewt", "J\u00fcrgen", '"'])), "utf-8")
    named(monkeypatch, sys.executable, "texts.py", sys.executable, "search.py")
    kept = project.memory(home).record([event("a1", 1, output=[{"seen by": name}])], contract.AGENT)
    assert bool(kept.ids) is is_kept and bool(kept.problem) is not is_kept
    named(monkeypatch, sys.executable, "texts.py", sys.executable, "is-not-there.py")
    assert project.memory(home).record([event("a2", 1)], contract.AGENT).problem


def test_a_purge_and_what_only_reads_need_no_check(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What has to go must be able to go, also if the check is broken."""
    named(monkeypatch, sys.executable, "check.py")
    assert not any(answer.problem for answer in writes(project.memory(home), "newt").values())
    named(monkeypatch, sys.executable, "-c", "raise SystemExit(5)")
    memory = project.memory(home)
    assert contract.recalled(memory, "newt", HERE) == ["d-1"]
    assert memory.feedback(["d-1"], "helped").ids == ("d-1",)
    assert memory.purge(["d-1"], "human:ada").ids == ("d-1",)


@pytest.mark.parametrize(
    ("command", "problem"),
    [
        (["-c", "raise SystemExit(1)"], "it says no, and doesn't say why"),
        (["-c", "raise SystemExit(2)"], "it broke, with exit code 2"),
        (["-c", "print('x' * 1000); raise SystemExit(1)"], "x" * gate.LONG),
        (["-c", r"print('no\x1b[2J \u202enewts'); raise SystemExit(1)"], "no\ufffd[2J \ufffdnewts"),
        (["-c", "import time; time.sleep(60)"], "it took longer than 1 seconds"),
        (["-c", f"import subprocess; subprocess.run({SLEEP})"], "it took longer than 1 seconds"),
    ],
)
def test_nothing_is_written_unless_it_says_yes(
    home: Path, monkeypatch: pytest.MonkeyPatch, command: list[str], problem: str
) -> None:
    named(monkeypatch, sys.executable, *command)
    monkeypatch.setattr(gate, "SECONDS", 1.0 if "sleep" in command[1] else 60.0)
    for answer in writes(project.memory(home), "newt").values():
        assert answer.problem == problem.replace("it ", "the project's own check ", 1)
    assert not kept(home)


def test_the_time_counts_also_if_it_reads_nothing_of_a_long_input(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Or a check that hangs would block the memory for every process, which a pipe did on Windows."""
    monkeypatch.setattr(gate, "SECONDS", 1.0)
    start = time.monotonic()
    with pytest.raises(Refused, match="took longer"):
        gate.Command([sys.executable, "-c", "import time; time.sleep(60)"], home)([], LONG)
    assert time.monotonic() - start < 30


def test_a_long_input_arrives_as_it_is(home: Path) -> None:
    code = "import json, sys, time; time.sleep(0.5); given = json.load(sys.stdin)['events']['a1'][0]['data']['text']"
    command = [sys.executable, "-c", f"{code}; print(len(given)); sys.exit(1)"]
    assert gate.Command(command, home)([], LONG) == "3000000"


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        (None, "asks for a check of the project's own"),
        (" ", "asks for a check of the project's own"),
        ("python check.py", "no list of texts in JSON"),
        ("[]", "no list of texts in JSON"),
        ('[""]', "no list of texts in JSON"),
        ('["python", 1]', "no list of texts in JSON"),
        ('["there-is-no-such-program"]', "can't be started"),
        ('["python\\u0000"]', "can't be started"),
    ],
)
def test_a_check_that_is_not_there_refuses_too(
    home: Path, monkeypatch: pytest.MonkeyPatch, given: str | None, problem: str
) -> None:
    if given is not None:
        monkeypatch.setenv(project.GATE, given)
    memory = project.memory(home)
    for answer in writes(memory, "newt").values():
        assert problem in answer.problem
    assert not kept(home) and not memory.recall("newt", 100, HERE).problem


def test_no_file_of_the_project_can_name_the_command(home: Path) -> None:
    """It would run on the machine of everybody who opens the repository."""
    path = home / project.SETTINGS
    for value in ('"python check.py"', '["python", "check.py"]', "1"):
        path.write_text(path.read_text("utf-8").rpartition("gate = ")[0] + f"gate = {value}\n", "utf-8")
        for answer in writes(project.memory(home), "newt").values():
            assert "gate can only be true or false" in answer.problem
    assert not (home / "seen.jsonl").exists()


def test_without_the_setting_the_command_counts_as_well(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = home / project.SETTINGS
    path.write_text(path.read_text("utf-8").replace("gate = true", "gate = false"), "utf-8")
    assert not any(answer.problem for answer in writes(project.memory(home), "newt").values())
    named(monkeypatch, sys.executable, "check.py")
    assert "unicorn" in project.memory(home).propose(entry("d-2", title="The unicorn sleeps")).problem
