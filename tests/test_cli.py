"""Every call works from the command line, and its exit code says how it went."""

import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import agent_memory
from agent_memory import cli, project
from agent_memory.server import META, MODERN

HERE = ["--here"]
AUTHOR = ["--author", "example-agent/1.0"]
SOURCES = [{"resource": "https://example.com/pond", "kind": "outside"}]
DECISION = {"id": "d-1", "type": "Decision", "title": "The newt sleeps", "key": "newt", "sources": SOURCES}
RULE = {"id": "r-1", "type": "Rule", "title": "Leave the newt", "sources": SOURCES, "rule": {"answer": "deny"}}


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class Command:
    def __init__(self, patch: pytest.MonkeyPatch, screen: pytest.CaptureFixture[str]) -> None:
        self._patch, self._screen = patch, screen

    def __call__(self, *arguments: str, given: Any = "", terminal: bool = False) -> tuple[int, Any, str]:
        """The exit code, the JSON on the output, and what is on the error output."""
        text = given if isinstance(given, str) else json.dumps(given)
        self._patch.setattr(sys, "stdin", Terminal(text) if terminal else io.StringIO(text))
        code = cli.main(arguments)
        out, error = self._screen.readouterr()
        return code, json.loads(out) if out.startswith("{") else out, error


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Command:
    monkeypatch.delenv(project.SWITCH, raising=False)
    (tmp_path / "home").mkdir()
    monkeypatch.chdir(tmp_path / "home")
    command = Command(monkeypatch, capsys)
    assert command("init", "../kept", "--title", "Pond")[0] == 0
    settings = Path(project.SETTINGS)
    more = '"runs", "rules"]\nchecks = ["process:tests"]'
    settings.write_text(settings.read_text("utf-8").replace('"runs"]', more), "utf-8")
    return command


def test_a_new_memory_can_be_used_at_once(tmp_path: Path, run: Command) -> None:
    assert 'folder = "../kept"' in Path(project.SETTINGS).read_text("utf-8")
    assert run("propose", *AUTHOR, given=DECISION)[:2] == (0, {"ids": ["d-1"]})
    code, found, _ = run("recall", "newt", *HERE)
    assert code == 0 and found["items"][0]["entry"]["title"] == "The newt sleeps"
    assert run("get", "newt", "--project", str(tmp_path / "home"), *HERE)[1]["entries"][0]["id"] == "d-1"


def test_recall_makes_no_patterns_for_secrets(run: Command) -> None:
    """Making them takes longer than all else at the start of a call, so only what is new waits for them."""
    assert run("propose", *AUTHOR, given=DECISION)[0] == 0
    code = (
        "import sys; from agent_memory import cli, scan; cli.main(sys.argv[1:]); print(scan._any.cache_info().currsize)"
    )
    command = [sys.executable, "-c", code, "recall", "newt", "--here", "--text"]
    for made in (1, 0):  # the first time, somebody could have written something into the file
        found = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        assert "The newt sleeps" in found and found.endswith(f"\n{made}\n")


def test_init_writes_nothing_through_a_link(tmp_path: Path, run: Command) -> None:
    """A folder that somebody else made could have one that leads anywhere."""
    settings = Path(project.SETTINGS)
    settings.unlink()
    try:
        settings.symlink_to(tmp_path / "elsewhere")
    except OSError:
        pytest.skip("this system allows no links here")
    code, found, _ = run("init", "../new")
    assert code == 0 and "was there already" in found["note"] and not (tmp_path / "elsewhere").exists()


def test_init_leaves_what_is_there_alone(tmp_path: Path, run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    before = Path(project.SETTINGS).read_text("utf-8")
    for folder in ("../kept", "../other"):
        code, found, _ = run("init", folder)
        assert code == 0 and "was there already" in found["note"]
    assert Path(project.SETTINGS).read_text("utf-8") == before
    assert run("get", "newt", *HERE)[1]["entries"][0]["id"] == "d-1"
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "index.md").write_text("# Our wiki\n", "utf-8")
    code, _, error = run("init", "../wiki")
    assert code == 2 and json.loads(error)["problem"]


def test_the_folder_can_have_any_name(run: Command) -> None:
    Path(project.SETTINGS).unlink()
    name = '../Teich "日本" 🦎' if os.name == "posix" else "../Teich 日本 🦎"
    assert run("init", name)[0] == 0
    assert run("propose", *AUTHOR, given=DECISION)[0] == 0
    assert list(Path(name).rglob("d-1.md"))


def test_answers_as_text(run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    for command in (["recall", "newt"], ["get", "newt"], ["explain", "d-1"]):
        code, text, _ = run(*command, "--text", *HERE)
        assert code == 0 and text.startswith("[d-1] The newt sleeps")
    run("propose", *AUTHOR, given=RULE | {"rule": {"answer": "deny", "tool": "net"}})
    code, text, _ = run("check", "net", "--text", *HERE)
    assert code == 1 and text.startswith("warn\n\n[r-1] ")
    code, text, _ = run("recall", "newt", "--text", "--vendor", "example-labs")
    assert code == 2 and text.startswith("Problem: ")


def test_json_is_short_unless_a_person_looks(run: Command, monkeypatch: pytest.MonkeyPatch) -> None:
    run("propose", *AUTHOR, given=DECISION)
    for screen, lines in ((io.StringIO(), 1), (Terminal(), 10)):
        monkeypatch.setattr(sys, "stdout", screen)
        assert cli.main(["get", "newt", *HERE]) == 0
        assert len(screen.getvalue().splitlines()) >= lines and (lines > 1 or ": " not in screen.getvalue())


def test_what_stands_for_the_start_of_a_prompt(run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    assert run("standing", *HERE)[:2] == (0, {"items": []})
    run("settle", "d-1", "confirmed", "--by", "process:tests")
    code, text, _ = run("standing", "--text", *HERE)
    assert code == 0 and text.startswith("[d-1] The newt sleeps")
    assert run("standing", "--budget", "1", *HERE)[1] == {"items": [], "left_out": 1}


def test_a_context_leaves_out_what_is_for_another_place(run: Command) -> None:
    for id, labels in (("d-1", {}), ("d-2", {"role": "builder"}), ("d-3", {"role": "reviewer", "stage": "2.3"})):
        assert run("propose", *AUTHOR, given=DECISION | {"id": id, "key": id, "labels": labels})[0] == 0
        assert run("settle", id, "confirmed", "--by", "process:tests")[0] == 0
    for command in (["recall", "newt"], ["standing"]):

        def ids(*context: str, command: list[str] = command) -> set[str]:
            found = run(*command, *HERE, *context)[1]
            assert found.get("elsewhere", 0) == 3 - len(found["items"])
            return {item["entry"]["id"] for item in found["items"]}

        assert ids() == {"d-1", "d-2", "d-3"}
        assert ids("-c", "role=reviewer") == {"d-1", "d-3"}
        assert ids("--context", "role=reviewer", "--context", "stage = 2.4") == {"d-1"}
        assert ids("-c", "role=reviewer", "-c", "role=builder") == {"d-1", "d-2", "d-3"}
        text = run(*command, "--text", *HERE, "-c", "role=planner")[1]
        assert text.endswith("2 more are for another place in the work.\n")
        with pytest.raises(SystemExit) as stop:
            run(*command, *HERE, "-c", "reviewer")
        assert stop.value.code == 2


def test_a_server_gets_its_context_from_the_command(run: Command) -> None:
    for id, role in (("d-1", "builder"), ("d-2", "reviewer")):
        assert run("propose", *AUTHOR, given=DECISION | {"id": id, "key": id, "labels": {"role": role}})[0] == 0
    meta = {f"{META}protocolVersion": MODERN[0], f"{META}clientCapabilities": {}}
    params = {"name": "recall", "arguments": {"query": "newt"}, "_meta": meta}
    asked = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    code, found, _ = run("mcp", *HERE, "-c", "role=reviewer", given=asked)
    text = found["result"]["content"][0]["text"]
    assert code == 0 and "[d-2]" in text and "[d-1]" not in text and "1 more are for another place" in text


def test_a_run_is_recorded_and_worked_through(run: Command) -> None:
    lines = [
        {"v": 1, "run": "a1", "seq": 1, "at": "2026-03-02T09:00:00Z", "kind": "step", "data": {"text": "Saw a newt"}},
        {"v": 1, "run": "a1", "seq": 2, "at": "2026-03-02T09:01:00Z", "kind": "task-closed", "data": {}},
    ]
    code, found, _ = run("record", *AUTHOR, given="\n".join(json.dumps(line) for line in lines) + "\n")
    assert (code, found) == (0, {"ids": ["a1"]})
    assert run("recall", "newt", *HERE)[1]["items"][0]["entry"]["id"] == "a1"
    assert run("consolidate")[0] == 0
    assert run("feedback", "helped", "a1")[0] == 0
    assert run("explain", "a1", *HERE)[1]["use"]["helped"] == 1
    assert run("record", *AUTHOR, given="{")[0] == 2


@pytest.mark.parametrize("answer", ["warn", "ask", "deny"])
def test_check_says_in_its_exit_code_whether_to_go_on(run: Command, answer: str) -> None:
    rule = RULE | {"rule": {"answer": answer, "tool": "net", "contains": ["newt"]}}
    assert run("propose", *AUTHOR, given=rule)[0] == 0
    assert run("settle", "r-1", "confirmed", "--by", "process:tests")[0] == 0
    found = run("check", "net", "catch the newt", *HERE)
    assert (found[0], found[1]["answer"]) == (1, answer)
    assert run("check", "net", "-", *HERE, given="catch the newt")[0] == 1
    assert run("check", "net", *HERE)[:2] == (0, {"answer": "clear"})
    Path(project.SETTINGS).write_text('folder = "../kept"\nparts = ["runs"]\n', "utf-8")
    found = run("check", "net", "catch the newt", *HERE)
    assert (found[0], found[1]["answer"]) == (2, "not checked")


def test_only_a_person_at_a_terminal_acts_as_a_person(run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    for command in (["settle", "d-1", "confirmed"], ["purge", "d-1"]):
        code, _, error = run(*command, "--by", "human:ada", given="yes\n")
        assert code == 2 and "in a terminal" in error
        code, _, error = run(*command, "--by", "human:ada", given="\n", terminal=True)
        assert code == 2 and "nothing was done" in error
    assert run("get", "newt", *HERE)[1]["entries"][0]["status"] == "assumed"
    code, _, error = run("settle", "d-1", "confirmed", "--by", "human:ada", given="yes\n", terminal=True)
    assert code == 0 and "The newt sleeps" in error  # so that nobody says yes to an id alone
    assert run("get", "newt", *HERE)[1]["entries"][0]["status"] == "confirmed"
    assert run("purge", "d-1", "--by", "example-agent/1.0")[0] == 2
    assert run("purge", "d-1", "--by", "human:ada", given="Yes\n", terminal=True)[0] == 0
    assert run("explain", "d-1", *HERE)[:2] == (0, {"entry": None, "removed": True})
    assert run("explain", "d-2", *HERE)[:2] == (0, {"entry": None})


@pytest.mark.parametrize("name", ["human:ada", " Human:ada", "HUMAN: Ada"])
def test_no_program_writes_as_a_person(run: Command, tmp_path: Path, name: str) -> None:
    event = {"v": 1, "run": "a1", "seq": 1, "at": "2026-03-01T10:00:00Z", "kind": "step", "data": {"text": "newt"}}
    for terminal in (True, False):
        assert run("propose", "--author", name, given=DECISION, terminal=terminal)[0] == 2
        assert run("record", "--author", name, given=event, terminal=terminal)[0] == 2
    assert not list((tmp_path / "kept").rglob("*-1.md")) + list((tmp_path / "kept").rglob("a1.*"))
    run("propose", *AUTHOR, given=DECISION)
    for command in (["settle", "d-1", "disputed"], ["purge", "d-1"]):
        code, _, error = run(*command, "--by", name, given="yes\n")
        assert code == 2 and "in a terminal" in error


def test_a_person_sees_what_the_yes_is_for(run: Command, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    person = ["--by", "human:ada"]
    code, _, error = run("settle", "d-1", "confirmed", *person, given="yes\n", terminal=True)
    assert code == 2 and "there is no entry d-1" in error and "Type yes" not in error
    run("propose", *AUTHOR, given=DECISION)
    citing = {
        "id": "d-2",
        "title": "Feed it at noon",
        "sources": [{"resource": "/decisions/d-1.md", "kind": "outside"}],
    }
    assert run("propose", *AUTHOR, given=DECISION | citing)[0] == 0
    citing["sources"] = [{"resource": "https://example.com/pond", "kind": "outside", "title": "Never feed it"}]
    assert run("propose", *AUTHOR, given=DECISION | citing | {"id": "d-3"})[0] == 0
    error = run("settle", "d-3", "confirmed", *person, given="no\n", terminal=True)[2]
    assert "Never feed it" in error and "events" not in error
    event = {"v": 1, "run": "a1", "seq": 1, "at": "2026-03-01T10:00:00Z", "kind": "step", "data": {}}
    assert run("record", *AUTHOR, given=event)[0] == 0
    error = run("settle", "a1", "confirmed", *person, given="no\n", terminal=True)[2]
    assert "Its events are not shown here." in error
    path = next((tmp_path / "kept").rglob("d-1.md"))

    class Changed(Terminal):
        def readline(self, *_: Any) -> str:  # type: ignore[override]  # StringIO has it the same way
            path.write_text(path.read_text("utf-8").replace("newt sleeps", "newt is gone"), "utf-8")
            return "yes\n"

    for command, seen in ((["settle", "d-1", "confirmed"], ""), (["purge", "d-1"], "[d-2] Feed it at noon")):
        path.write_text(path.read_text("utf-8").replace("newt is gone", "newt sleeps"), "utf-8")
        code, _, error = run(*command, *person, given="no\n", terminal=True)
        assert code == 2 and "[d-1] The newt sleeps" in error and seen in error
        with monkeypatch.context() as patch:
            patch.setattr(sys.modules[__name__], "Terminal", Changed)
            code, _, error = run(*command, *person, given="yes\n", terminal=True)
        assert code == 2 and "changed in the meantime" in error
        assert run("explain", "d-1", *HERE)[1]["entry"]["status"] == "assumed"
    path.write_text("---\nstatus: [", "utf-8")
    for command in (["settle", "d-1", "confirmed"], ["purge", "d-2", "d-1"]):
        code, _, error = run(*command, *person, given="yes\n", terminal=True)
        assert code == 2 and "can't be read" in error and "Type yes" not in error


def test_a_vendor_that_is_not_listed_gets_nothing(run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    for command in (["recall", "newt"], ["standing"], ["get", "newt"], ["explain", "d-1"], ["check", "net"]):
        code, found, error = run(*command, "--vendor", "example-labs")
        assert code == 2 and "newt" not in str(found) + error, command
        with pytest.raises(SystemExit) as stop:
            run(*command)
        assert stop.value.code == 2


@pytest.mark.parametrize("given", ["", "{", "[]", '{"title": NaN}', json.dumps(DECISION | {"status": "confirmed"})])
def test_a_bad_suggestion_is_refused(run: Command, given: str) -> None:
    code, _, error = run("propose", *AUTHOR, given=given)
    assert code == 2 and json.loads(error)["problem"]


def test_problems_names_the_files_that_cannot_be_read(tmp_path: Path, run: Command) -> None:
    run("propose", *AUTHOR, given=DECISION)
    assert run("problems", *HERE)[:2] == (0, {})
    [path] = [path for path in (tmp_path / "kept").rglob("*.md") if path.stem == "d-1"]
    path.write_text("---\ntype: [\n---\n", "utf-8")
    code, found, _ = run("problems", *HERE)
    assert code == 2 and any("d-1" in name for name in found)
    for more in ([], ["--vendor", "example-labs"], [*HERE, "--vendor", "example-labs"]):
        with pytest.raises(SystemExit) as stop:  # nobody knows what is in them, so no hosted model gets their names
            run("problems", *more)
        assert stop.value.code == 2
    code, found, _ = run("recall", "newt", *HERE)
    assert code == 2 and "can't be read" in found["problem"]


def test_it_runs_as_a_program_with_any_letters(run: Command) -> None:
    found = os.environ | {"PYTHONPATH": str(Path(agent_memory.__file__).parents[1])}

    def program(*arguments: str, given: str = "") -> subprocess.CompletedProcess[bytes]:
        command = [sys.executable, "-m", "agent_memory", *arguments]
        return subprocess.run(command, input=given.encode(), capture_output=True, check=False, env=found)

    title = "Der Molch schläft 日本 🦎"
    done = program("propose", *AUTHOR, given=json.dumps(DECISION | {"title": title}, ensure_ascii=False))
    assert (done.returncode, done.stderr) == (0, b"")
    done = program("recall", "Molch", "--here")
    assert json.loads(done.stdout.decode())["items"][0]["entry"]["title"] == title
    assert program("nothing").returncode == 2


def test_the_text_for_agents_leaves_the_vendor_open() -> None:
    """Agents of every vendor read it, and one that names another vendor would get what its own may not see."""
    guide = (Path(__file__).parent.parent / "docs" / "START.md").read_text("utf-8")
    [text] = re.findall(r"^```markdown\n(.*?)^```", guide, re.MULTILINE | re.DOTALL)
    assert set(re.findall(r"--vendor (\S+)", text)) == {"<vendor>"}


@pytest.mark.skipif(os.name != "nt" or not shutil.which("agent-memory"), reason="needs Windows and an installed copy")
@pytest.mark.parametrize("shell", ["powershell", "pwsh"])
def test_the_guides_line_for_powershell_keeps_all_letters(run: Command, shell: str) -> None:
    if not shutil.which(shell):
        pytest.skip(f"there is no {shell} here")
    guide = (Path(__file__).parent.parent / "docs" / "START.md").read_text("utf-8")
    [line] = re.findall(r"^In PowerShell, write `(.*?)`", guide, re.MULTILINE)
    given = DECISION | {"title": "Der Molch schläft übermäßig"}
    Path("decision.json").write_text(json.dumps(given, ensure_ascii=False), "utf-8")
    done = subprocess.run([shell, "-NoProfile", "-Command", line], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert run("get", "newt", *HERE)[1]["entries"][0]["title"] == given["title"]
