"""Memory takes few tokens, lets vendors keep the start of a prompt, and finds as much as before.  See limits.toml."""

import functools
import itertools
import json
import tomllib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

import pytest

from agent_memory import contract, folder, wire
from agent_memory.api import HERE, Action, Answer, Entry, Source
from agent_memory.contract import AGENT, AT, entry, event
from agent_memory.server import INSTRUCTIONS, Server
from agent_memory.standin import InMemory
from agent_memory.store import Store
from bench import run, ways
from bench.histories import UNKNOWN, Statement, make

LIMITS = tomllib.loads((Path(__file__).parent / "limits.toml").read_text("utf-8"))
SLACK = 0.02  # what a number may be better than its limit before the limit has to follow

SAMPLE = [
    entry(
        f"d-{number}",
        title=title,
        body=f"{title}, because that worked best in the two years before.",
        key=f"garden.{key}",
        decided_by="human:ada",
        words=f"{title} from now on.",
        sources=(Source(resource=f"https://example.com/minutes/{number}", kind="person"),),
    )
    for number, (key, title) in enumerate(
        {
            "rootstock": "Graft on dwarf stock",
            "water": "Water the seedlings before eight",
            "compost": "Turn the compost every third week",
            "netting": "Put the netting up when the cherries turn red",
            "bees": "Leave the hives alone while it rains",
            "paths": "Keep the paths free of gravel",
        }.items(),
        start=1,
    )
]


def garden() -> Store:
    """Six confirmed entries, the last of which has replaced another, and one run."""
    memory = InMemory([contract.ALLOWED])
    contract.propose(memory, entry("d-0", title="Put gravel on the paths"))
    contract.confirm(memory, "d-0")
    for each in SAMPLE:
        contract.propose(memory, each if each.id != "d-6" else replace(each, replaces=("d-0",)))
        contract.confirm(memory, each.id)
    memory.record([event("a1", 1, text="The pump broke"), event("a1", 2, "task-closed")], AGENT)
    return memory


def beside(answer: Answer, *entries: Entry, said: str = "") -> int:
    """How long the text of an answer is without what the entries say."""
    text = wire.text(answer)
    for given in (said, *(part for each in entries for part in (each.words, each.body, each.title))):
        assert given in text
        text = text.replace(given, "", 1)
    return len(text)


def tools(memory: Store, *, writes: bool) -> str:
    """The tools as a model gets to see them.  What only the client reads is not among it."""
    server = Server(memory, HERE, AGENT if writes else None, lambda: AT)
    server.answer('{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}')
    answer = server.answer('{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}')
    return json.dumps([{**tool, "annotations": None} for tool in answer["result"]["tools"]], separators=(",", ":"))


def same(before: str, after: str) -> float:
    alike = itertools.takewhile(lambda pair: pair[0] == pair[1], zip(before, after, strict=False))
    return len(list(alike)) / len(before)


def fixed_chars() -> dict[str, float]:
    memory = garden()
    return {
        "tools for reading": len(tools(memory, writes=False)),
        "tools for reading and writing": len(tools(memory, writes=True)),
        "instructions": len(INSTRUCTIONS),
        "standing": beside(memory.standing(10_000, HERE), *SAMPLE),
    }


def step_chars() -> dict[str, float]:
    memory = garden()
    [water] = [each for each in SAMPLE if each.key == "garden.water"]
    [paths] = [each for each in SAMPLE if each.key == "garden.paths"]
    return {
        "recall of an entry": beside(memory.recall("seedlings", 1000, HERE), water),
        "recall of an event": beside(memory.recall("pump", 1000, HERE), said="The pump broke"),
        "get": beside(memory.get("garden.water", HERE), water),
        "explain": beside(memory.explain("d-6", HERE), paths, said="Put gravel on the paths"),
        "check that is clear": beside(memory.preflight(Action(tool="hose"), HERE)),
    }


def stable_share() -> dict[str, float]:
    memory = garden()
    standing, offered = wire.text(memory.standing(10_000, HERE)), tools(memory, writes=True)
    contract.propose(memory, entry("a-0", title="Prune in winter", written_at="2026-01-01"))
    contract.confirm(memory, "a-0", at="2026-03-03T09:00:00Z")
    memory.recall("prune", 1000, HERE)
    return {
        "standing, after one more confirmation": same(standing, wire.text(memory.standing(10_000, HERE))),
        "tools, after the memory has changed": same(offered, tools(memory, writes=True)),
    }


Told = Literal["right", "nothing", "wrong"]


@functools.cache
def answers() -> dict[str, list[Told]]:
    """What a careful reader makes of a recall, for each of the judge's questions.  With the store in a folder, because
    that is the one that people use.
    """
    found: dict[str, list[Told]] = {name: [] for name in ("250 tokens", "500 tokens", "500 tokens, in keywords")}
    with TemporaryDirectory(ignore_cleanup_errors=True) as place:
        for seed in (1, 2, 3):
            root, history = Path(place) / str(seed), make(seed)
            folder.create(root)
            memory = ways.Store(functools.partial(folder.Folder, root))
            memory.learn(history)
            for name, question in itertools.product(found, history.questions):
                keywords = " ".join([*question.path, *sorted({str(question.at), str(question.known)})])
                asked = keywords if "keywords" in name else question.text
                answer = run.careful(history, question, memory.context(asked, int(name.split()[0])))
                is_right = run.right(answer, question)
                found[name].append("right" if is_right else "nothing" if answer == UNKNOWN else "wrong")
    return found


def right_share() -> dict[str, float]:
    return {name: told.count("right") / len(told) for name, told in answers().items()}


def wrong_share() -> dict[str, float]:
    """Worse than nothing: the recall holds what no longer held, and not what would have shown that."""
    return {name: told.count("wrong") / len(told) for name, told in answers().items()}


def for_one_place() -> dict[str, float]:
    """An agent at one place asks who has a role there, and doesn't say where it is.  Its context does."""
    found: dict[str, list[bool]] = {"250 tokens": [], "250 tokens, without a context": []}
    for seed in (1, 2, 3):
        history, memory = make(seed), InMemory()
        told = [each for each in history.said if isinstance(each, Statement)]
        for number, each in enumerate(told):
            labels = {"place": each.subject}
            contract.propose(memory, entry(f"d-{number}", title=each.text, labels=labels, written_at=str(each.told)))
        for question in history.questions:
            place, role = question.path[:2]
            if question.kind == "now":
                for name, answers in found.items():
                    context = None if "without" in name else {"place": place}
                    given = memory.recall(f"Who is the {role} here today?", 250, HERE, context=context)
                    read = "\n".join(item.text for item in given.items)
                    answers.append(run.right(run.careful(history, question, read), question))
    return {name: sum(answers) / len(answers) for name, answers in found.items()}


def test_a_context_finds_more_with_the_same_tokens() -> None:
    found = for_one_place()
    assert found["250 tokens"] > found["250 tokens, without a context"] + 0.2


MEASURES = [fixed_chars, step_chars, stable_share, right_share, wrong_share, for_one_place]


@pytest.mark.parametrize("measure", MEASURES)
def test_no_number_gets_worse(measure: Callable[[], dict[str, float]]) -> None:
    limits: dict[str, Any] = LIMITS[measure.__name__]
    found = measure()
    assert found.keys() == limits.keys()
    is_a_share = measure.__name__.endswith("_share") or measure is for_one_place
    less_is_better = measure in (fixed_chars, step_chars, wrong_share)
    for name, limit in limits.items():
        number = found[name]
        better = limit - number if less_is_better else number - limit
        print(f"{measure.__name__}: {name}: {round(number, 4)}, with a limit of {limit}")
        assert better >= 0, f"{name} is {number:.4g}, and the limit is {limit}: see the top of limits.toml"
        slack = SLACK if is_a_share else SLACK * limit
        assert better <= slack, f"{name} is now {number:.4g}, so write that into limits.toml instead of {limit}"


def test_every_limit_is_measured() -> None:
    assert LIMITS.keys() == {measure.__name__ for measure in MEASURES}
