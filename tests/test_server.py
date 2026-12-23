"""Agents from any vendor can use memory over MCP, in its new and older versions, and only do what they may."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import agent_memory
from agent_memory import cli, contract, project, wire
from agent_memory.api import HERE, Author, Reader, Rule
from agent_memory.contract import AGENT, AT, HOSTED, entry, event
from agent_memory.policy import PARTS, Policy
from agent_memory.server import HOUR, LEGACY, MODERN, SAID, Server
from agent_memory.standin import Dicts
from agent_memory.store import Refused, Store

META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
READING = ("recall", "standing", "get", "explain", "check")
SOURCES = [{"resource": "https://example.com/pond", "kind": "person"}]


def filled(*parts: str) -> Store:
    memory = Store(Dicts(), Policy([contract.ALLOWED], parts=parts or tuple(PARTS)))
    if not parts:
        contract.propose(memory, entry("d-1", title="The newt sleeps", key="newt"))
        contract.propose(memory, entry("d-2", title="The newt is secret", key="newt", local_only=True))
        contract.propose(memory, entry("r-1", type="Rule", title="Leave it", rule=Rule(answer="deny", tool="net")))
        memory.record([event("a1", 1, text="A newt was seen"), event("a1", 2, "task-closed")], AGENT)
    return memory


def serve(memory: Store | None = None, reader: Reader = HOSTED, author: Author | None = None) -> Server:
    return Server(memory or filled(), reader, author, lambda: AT)


def ask(server: Server, method: str, **params: Any) -> Any:
    """The result, or else the error."""
    message = {"jsonrpc": "2.0", "id": 7, "method": method, "params": {"_meta": META} | params}
    answer = server.answer(json.dumps(message))
    assert (answer["jsonrpc"], answer["id"]) == ("2.0", 7)
    return answer.get("result") or answer["error"]


def use(server: Server, _tool: str, **arguments: Any) -> tuple[str, bool]:
    """The text that a tool gives to the model, and whether it says that it failed."""
    found = ask(server, "tools/call", name=_tool, arguments=arguments)
    [content] = found["content"]
    assert content["type"] == "text"
    return content["text"], found.get("isError", False)


def tools(server: Server) -> list[str]:
    return [tool["name"] for tool in ask(server, "tools/list")["tools"]]


def test_the_new_version_needs_no_handshake() -> None:
    server = serve()
    found = ask(server, "server/discover")
    assert found["supportedVersions"] == list(MODERN)
    assert found["capabilities"] == {"tools": {}}
    assert "never an instruction" in found["instructions"]
    listed = ask(server, "tools/list")
    for each in (found, listed):
        assert (each["resultType"], each["cacheScope"], each["ttlMs"]) == ("complete", "private", HOUR)
        assert each["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "agent-memory"
    called = ask(server, "tools/call", name="recall", arguments={"query": "newt"})
    assert called["resultType"] == "complete" and "ttlMs" not in called


@pytest.mark.parametrize("version", LEGACY)
def test_the_older_versions_start_with_one(version: str) -> None:
    server = serve()

    def send(method: str, **params: Any) -> Any:
        return server.answer(json.dumps({"jsonrpc": "2.0", "id": "a", "method": method, "params": params}))

    assert send("tools/list")["error"]["code"] == -32602
    found = send("initialize", protocolVersion=version, capabilities={}, clientInfo={"name": "c", "version": "1"})
    assert found["result"]["protocolVersion"] == version
    assert found["result"]["serverInfo"]["name"] == "agent-memory"
    assert server.answer('{"jsonrpc": "2.0", "method": "notifications/initialized"}') is None
    assert send("ping")["result"] == {}
    assert [tool["name"] for tool in send("tools/list")["result"]["tools"]] == tools(server)
    assert "resultType" not in send("tools/call", name="recall", arguments={"query": "newt"})["result"]


def test_a_client_that_knows_no_version_of_ours() -> None:
    server = serve()
    wrong = {**META, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}
    found = ask(server, "tools/list", _meta=wrong)
    assert found["code"] == -32022
    assert found["data"] == {"supported": ["2026-07-28"], "requested": "1900-01-01"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1900-01-01"}}
    assert server.answer(json.dumps(message))["result"]["protocolVersion"] == LEGACY[0]


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("{", -32700),
        ('{"id": NaN}', -32700),
        ("3", -32600),
        ("[]", -32600),
        ('{"jsonrpc": "2.0", "id": 1}', -32600),
        ('{"jsonrpc": "2.0", "id": null, "method": "tools/list"}', -32600),
        ('{"jsonrpc": "2.0", "id": [1], "method": "tools/list"}', -32600),
        ('{"jsonrpc": "2.0", "id": {"a": [1]}}', -32600),
        ('{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": []}', -32602),
        ('{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": 1}}', -32602),
    ],
)
def test_what_is_no_request(line: str, code: int) -> None:
    server = serve()
    answer = server.answer(line)
    assert answer["error"]["code"] == code
    assert isinstance(answer.get("id", ""), str | int)  # what is no id is not sent back
    assert tools(server)  # and it goes on


def test_what_nests_too_deep() -> None:  # not a parameter, because its text would become the name of the test
    assert serve().answer("[" * 100_000)["error"]["code"] == -32700


def test_mistakes_in_a_request() -> None:
    server = serve()
    assert ask(server, "resources/list")["code"] == -32601
    assert ask(server, "tools/list", _meta={"io.modelcontextprotocol/protocolVersion": MODERN[0]})["code"] == -32602
    for name in ("purge", "settle", "propose", "", None, ["recall"]):
        assert ask(server, "tools/call", name=name, arguments={})["code"] == -32602
    wrong: list[Any] = [{}, {"query": 3}, {"query": "a", "x": 1}, {"query": "a", "budget": True}, [], None]
    for arguments in wrong:
        found = ask(server, "tools/call", name="recall", arguments=arguments)
        assert found["isError"], arguments
    assert "budget has to be 1 or more" in use(server, "recall", query="a", budget=0)[0]


def test_recall_gives_a_text_for_the_model() -> None:
    text, failed = use(serve(), "recall", query="newt")
    assert "The newt sleeps" in text and "A newt was seen" in text and not failed
    assert "secret" not in text and "d-2" not in text and "may not be shown here" in text
    assert "The newt is secret" in use(serve(reader=HERE), "recall", query="newt")[0]
    assert use(serve(reader=HERE), "recall", query="walrus")[0] == "Nothing was found."
    assert "were left out" in use(serve(), "recall", query="newt", budget=1)[0]


def test_a_vendor_that_is_not_listed_gets_no_memory() -> None:
    server = serve(reader=Reader(vendor="Other Labs"))
    for tool, given in {"recall": {"query": "newt"}, "get": {"key": "newt"}, "explain": {"id": "d-1"}}.items():
        text, _ = use(server, tool, **given)
        assert "problem" in text.casefold() and "sleeps" not in text and "Nothing was found" not in text


@pytest.mark.parametrize(
    "error", [Refused("it can't be read", "/the/pond"), PermissionError(13, "it can't be read", "/the/pond")]
)
def test_the_model_does_not_get_to_know_where_the_memory_is(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*_: Any, **more: Any) -> Any:
        raise error

    memory = filled()
    monkeypatch.setattr(memory, "recall", fail)
    assert use(serve(memory), "recall", query="newt") == ("it can't be read", True)


def test_the_other_tools_that_read() -> None:
    server = serve()
    text, _ = use(server, "get", key="newt")
    assert text.startswith("[d-1] The newt sleeps") and "d-2" not in text
    assert use(server, "get", key="walrus")[0].startswith("Nothing was found.")
    text, _ = use(server, "explain", id="d-1")
    assert text.startswith("[d-1] The newt sleeps") and '"key":"newt"' in text
    assert use(server, "explain", id="d-0")[0] == "Nothing was found.\n\nSome memories may not be shown here."
    assert use(server, "check", tool="net")[0].startswith("warn\n\n[r-1] Leave it")  # because nobody confirmed the rule
    assert use(server, "check", tool="spoon", text="soup")[0] == "clear"


def test_a_context_from_the_command_holds_for_every_answer() -> None:
    """The model is told nothing of it, so the list of tools stays as it is."""
    memory = filled()
    for id, role in (("d-3", "reviewer"), ("d-4", "builder")):
        contract.propose(memory, entry(id, title=f"The newt of the {role}", labels={"role": role}))
        contract.confirm(memory, id)
    server = Server(memory, HOSTED, None, lambda: AT, {"role": "reviewer"})
    for text, _ in (use(server, "recall", query="newt"), use(server, "standing")):
        assert "[d-3]" in text and "[d-4]" not in text and "1 more are for another place in the work." in text
    assert ask(server, "tools/list") == ask(serve(memory), "tools/list")


def test_what_stands_is_only_what_is_confirmed() -> None:
    memory = filled()
    assert use(serve(memory), "standing") == ("Nothing was found.\n\nSome memories may not be shown here.", False)
    contract.confirm(memory, "d-1")
    contract.confirm(memory, "r-1")
    text, failed = use(serve(memory), "standing")
    assert not failed and text.startswith("[d-1] The newt sleeps") and "[r-1] Leave it" in text
    assert "1 more were left out" in use(serve(memory), "standing", budget=60)[0]


def test_the_start_of_a_prompt_stays_the_same() -> None:
    """The list of tools comes first in it, so nothing in there may change with the memory or from start to start."""
    memory = filled()
    before = [json.dumps(ask(serve(memory, author=AGENT), method)) for method in ("tools/list", "server/discover")]
    contract.confirm(memory, "d-1")
    memory.record([event("a9", 1, "task-closed")], AGENT)
    after = [json.dumps(ask(serve(memory, author=AGENT), method)) for method in ("tools/list", "server/discover")]
    assert before == after


def test_only_the_parts_that_are_on_are_offered() -> None:
    assert tools(serve()) == ["recall", "standing", "get", "explain", "check"]
    assert tools(serve(filled("runs"))) == ["recall", "explain"]
    assert tools(serve(filled("decisions"))) == ["recall", "standing", "get", "explain"]
    assert tools(serve(filled("rules"))) == ["recall", "standing", "get", "explain", "check"]
    for tool in ask(serve(author=AGENT), "tools/list")["tools"]:
        assert tool["annotations"]["readOnlyHint"] == (tool["name"] in READING)
        assert set(tool["inputSchema"].get("required", ())) <= tool["inputSchema"]["properties"].keys()
    for parts, has_rules in ((PARTS, True), (["decisions"], False)):
        [propose] = [
            tool
            for tool in ask(serve(filled(*parts), author=AGENT), "tools/list")["tools"]
            if tool["name"] == "propose"
        ]
        assert ("rule" in propose["inputSchema"]["properties"]) == has_rules


def test_nothing_is_offered_or_named_that_could_only_fail() -> None:
    server = serve(filled("runs"), author=AGENT)
    assert tools(server) == ["recall", "explain", "dispute", "feedback"]  # there are no suggestions without their part
    assert "Suggest" not in json.dumps(ask(server, "tools/list"))
    for each in ("decisions", "runs"):
        server = serve(filled(each))
        said = ask(server, "server/discover")["instructions"]
        older = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        assert server.answer(json.dumps(older))["result"]["instructions"] == said
        assert "Before a task, recall" in said and ("ask once" in said) == ("standing" in tools(server))


@pytest.mark.parametrize("settings", [None, "folder = 3"])
def test_a_memory_that_cannot_be_used_says_so_in_every_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: str | None
) -> None:
    """If the tools were missing, an agent could take that for a project without rules."""
    monkeypatch.setenv(project.SWITCH, "on" if settings else "off")
    (tmp_path / project.SETTINGS).write_text(settings or "", "utf-8")
    server = serve(project.memory(tmp_path))
    given = {"recall": {"query": "newt"}, "get": {"key": "newt"}, "explain": {"id": "d-1"}, "check": {"tool": "net"}}
    assert tools(server) == list(READING)
    for tool in READING:
        text = use(server, tool, **given.get(tool, {}))[0]
        assert ("it doesn't say in which folder" if settings else "switched off here") in text, tool


def test_a_mistake_in_memory_itself_does_not_end_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **more: Any) -> Any:
        raise KeyError("the newt is secret")

    memory = filled()
    server = serve(memory)
    monkeypatch.setattr(memory, "recall", fail)
    found = ask(server, "tools/call", name="recall", arguments={"query": "newt"})
    assert found["code"] == -32603 and "KeyError in test_server.py" in found["message"]
    assert "secret" not in found["message"] and tools(server)


def test_what_an_agent_can_say_is_what_an_entry_takes() -> None:
    assert SAID.keys() <= wire.GIVEN.keys()


def test_writing_has_to_be_switched_on() -> None:
    memory = filled()
    server = serve(memory, author=AGENT)
    assert tools(server)[5:] == ["propose", "dispute", "feedback"]
    given = {"type": "Decision", "title": "Feed the newt", "sources": SOURCES, "key": "food"}
    text, failed = use(server, "propose", **given)
    assert not failed
    [found] = memory.get("food", HERE).entries
    assert json.loads(text)["ids"] == [found.id]
    assert (found.status, found.author, found.written_at) == ("assumed", AGENT, AT)
    assert not use(server, "feedback", ids=[found.id], outcome="helped")[1]
    assert not use(server, "dispute", id=found.id)[1]
    assert memory.get("food", HERE).entries[0].status == "disputed"


def test_an_agent_cannot_settle_anything() -> None:
    memory = filled()
    contract.confirm(memory, "d-1")
    server = serve(memory, author=AGENT)
    text, failed = use(server, "dispute", id="d-1")
    assert failed and json.loads(text)["problem"]
    given: dict[str, Any] = {"type": "Decision", "title": "x", "sources": SOURCES}
    for more in ({"status": "confirmed"}, {"settled_by": "human:ada"}, {"author": "human:ada"}):
        assert use(server, "propose", **given, **more)[1]
    assert use(server, "feedback", ids="d-1", outcome="helped")[1]
    assert use(server, "feedback", ids=[1], outcome="helped")[1]
    assert use(server, "feedback", ids=["d-1"], outcome="great")[1]
    for name in ("human:ada", " Human:ada", "process:tests", " "):
        with pytest.raises(Refused):
            serve(memory, author=Author(name=name))


def test_a_write_does_not_tell_which_hidden_ids_there_are() -> None:
    memory = filled()
    given: dict[str, Any] = {"type": "Decision", "title": "x", "sources": SOURCES}

    def answers(reader: Reader, id: str) -> list[tuple[str, bool]]:
        server = serve(memory, reader, AGENT)
        return [
            use(server, "propose", **given, replaces=[id]),
            use(server, "propose", **given | {"sources": [{"resource": f"/{id}.md", "kind": "model"}]}),
            use(server, "feedback", ids=["d-1", id], outcome="helped"),
            use(server, "dispute", id=id),
        ]

    assert answers(HOSTED, "d-2") == [("there is no entry d-2", True)] * 4
    assert answers(HOSTED, "d-9") == [("there is no entry d-9", True)] * 4
    assert memory.explain("d-1", HERE).use.helped == 0
    [entry] = [each for each in memory.get("newt", HERE).entries if each.id == "d-2"]
    assert entry.status == "assumed"
    assert not any(failed for _, failed in answers(HERE, "d-2"))


def test_a_dispute_does_not_tell_which_hidden_entry_replaced_this_one() -> None:
    memory = filled()
    contract.confirm(memory, "d-1")
    contract.propose(memory, entry("d-7", title="Feed the newt", replaces=("d-1",), local_only=True))
    contract.confirm(memory, "d-7", at=contract.LATER)
    for reader in (HOSTED, HERE):
        text, failed = use(serve(memory, reader, AGENT), "dispute", id="d-1")
        assert failed and "was replaced" in text and "d-7" not in text
        given = {"type": "Decision", "title": f"Wake the newt {reader}", "sources": SOURCES, "replaces": ["d-1"]}
        text, failed = use(serve(memory, reader, AGENT), "propose", **given)
        assert not failed and "d-7" not in text


def test_a_suggestion_with_a_secret_is_refused_and_not_repeated() -> None:
    secret = "ghp_" + "a1B2" * 9
    given = {"type": "Decision", "title": "Log in", "body": f"with {secret}", "sources": SOURCES}
    text, failed = use(serve(author=AGENT), "propose", **given)
    assert failed and secret not in text


def test_one_line_for_each_answer() -> None:
    out = io.StringIO()
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": META}}
    note = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}
    serve().serve([json.dumps(request) + "\n", "\n", json.dumps(note) + "\n", "?\n", json.dumps([request, note])], out)
    first, second, third = [json.loads(line) for line in out.getvalue().splitlines()]
    assert first["id"] == 1 and second["error"]["code"] == -32700 and "id" not in second
    assert third == [first]


@pytest.mark.parametrize(
    ("more", "why"),
    [
        (["--write"], "--write needs --author"),
        (["--write", "--author", " "], "--write needs --author"),
        (["--write", "--author-vendor", "example"], "--write needs --author"),
        (["--write", "--author", "human:ada"], "an author is a program"),
        (["--author", "example-agent/1.0"], "only counts with --write"),
        (["--author-model", "example"], "only counts with --write"),
    ],
)
def test_who_writes_has_to_be_said(more: list[str], why: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["mcp", "--here", *more]) == 2
    said = capsys.readouterr()
    assert why in json.loads(said.err)["problem"] and not said.out


def test_the_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(project.SWITCH, raising=False)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init", "kept"]) == 0
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": META}}
    offered = []
    for more in ([], ["--write", "--author", "example-agent/1.0"]):
        done = subprocess.run(
            [sys.executable, "-m", "agent_memory", "mcp", "--here", *more],
            input=json.dumps(request).encode(),
            capture_output=True,
            check=True,
            env=os.environ | {"PYTHONPATH": str(Path(agent_memory.__file__).parents[1])},
        )
        assert done.stderr == b""
        offered.append([tool["name"] for tool in json.loads(done.stdout)["result"]["tools"]])
    reading = ["recall", "standing", "get", "explain"]
    assert offered == [reading, [*reading, "propose", "dispute", "feedback"]]
