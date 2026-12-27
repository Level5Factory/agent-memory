"""Saving and loading in every order that is possible on a few machines, and not only in the orders of the other tests.

This is a model.  What a machine does is written here in a few lines, but what it has after it loaded comes from
`sync.merged` itself.  It has one run, whose entry and log are two files.  Git, the folder and the remote are not in it:
`test_sync.py` tries them.
"""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, replace

import pytest

from agent_memory import folder, sync

ENTRY, LOG, PURGED = "episodes/a1.md", "episodes/a1.jsonl", folder.removed("a1").lstrip("/")
Files = tuple[tuple[str, str], ...]  # each path, and the changes in its file: e2 is an event, and s3 a person's word


def files(entry: set[str], log: set[str]) -> Files:
    return ((LOG, " ".join(sorted(log))), (ENTRY, " ".join(sorted(entry))))


GONE: Files = ((PURGED, ""),)
START = files({"e0"}, {"e0"})


def changes(given: Files, *paths: str) -> set[str]:
    return {change for path, text in given if path in (paths or (ENTRY, LOG)) for change in text.split()}


def settled(given: set[str]) -> set[str]:
    return {change for change in given if change.startswith("s")}


@dataclass(frozen=True)
class State:
    branch: Files
    known: tuple[Files, ...]  # what the branch had when each machine last loaded or saved
    here: tuple[Files, ...]
    changes: int = 0

    def at(self, machine: int, here: Files, known: Files) -> "State":
        def put(all: tuple[Files, ...], one: Files) -> tuple[Files, ...]:
            return (*all[:machine], one, *all[machine + 1 :])

        return replace(self, known=put(self.known, known), here=put(self.here, here))


def loaded(state: State, machine: int, keep: sync.Keep, by_person: bool) -> tuple[State, bool] | None:
    """What it has afterwards, and whether somebody had to choose.  None if `sync` refuses."""
    known, here = state.known[machine], state.here[machine]
    joined, both = sync.merged(dict(known), dict(here), dict(state.branch), keep)
    if both:
        dropped = state.branch if keep == "mine" else here
        if not keep or (ENTRY in both and settled(changes(dropped, ENTRY)) and not by_person):
            return None
    return state.at(machine, tuple(sorted(joined.items())), state.branch), bool(both)


def steps(state: State, most: int) -> Iterator[tuple[str, State]]:
    """Everything that can happen next."""
    for machine, (known, here) in enumerate(zip(state.known, state.here, strict=True)):
        if state.changes < most and here != GONE:
            number, entry, log = state.changes + 1, changes(here, ENTRY), changes(here, LOG)
            more = replace(state, changes=number)
            yield f"{machine} records", more.at(machine, files(entry | {f"e{number}"}, log | {f"e{number}"}), known)
            yield f"{machine} settles", more.at(machine, files(entry | {f"s{number}"}, log), known)
            yield f"{machine} purges", more.at(machine, GONE, known)
        if known != state.branch:
            if (found := loaded(state, machine, "", by_person=False)) and not found[1]:
                yield f"{machine} loads", found[0]
            else:
                for keep, by in ((keep, by) for keep in ("mine", "theirs") for by in ("an agent", "a person")):
                    if found := loaded(state, machine, keep, by_person=by == "a person"):  # type: ignore[arg-type]
                        yield f"{machine} loads and {by} keeps {keep}", found[0]
        elif here != known:  # nobody else has saved in the meantime, or Git would refuse
            yield f"{machine} saves", replace(state.at(machine, here, here), branch=here)


def wrong_after(step: str, before: State, after: State) -> str:
    """What a step must never do."""
    machine = int(step.split()[0])
    here, new, known = before.here[machine], after.here[machine], before.known[machine]
    if new != GONE:
        if "loads" in step and GONE in (here, before.branch):
            return "what was purged is back"
        if {change for change in changes(new, ENTRY) if change.startswith("e")} != changes(new, LOG):
            return "the entry of a run and its log say different things"
        lost = ((changes(here) - changes(known)) | changes(before.branch)) - changes(new)
        if "loads" in step and lost and "keeps" not in step:
            return "a change is lost, and nobody was asked"
        if "loads" in step and settled(lost) and "a person" not in step:
            return "an agent dropped what a person had settled"
    return ""


def wrong_at_the_end(state: State) -> str:
    """Once nobody changes anything any more, each machine syncs twice, and a person answers."""
    was_purged = GONE in (state.branch, *state.here)
    for machine in (*range(len(state.here)), *range(len(state.here))):
        found = loaded(state, machine, "mine", by_person=True)
        assert found
        here = found[0].here[machine]
        state = replace(state.at(machine, here, here), branch=here)
    if {*state.here} != {state.branch}:
        return "the machines don't agree at the end"
    return "a purge doesn't reach everybody" if was_purged and state.branch != GONE else ""


def explore(machines: int, most: int) -> tuple[int, dict[str, list[str]]]:
    """How many states there are with this many changes, and for each fault the shortest way to it."""
    first = State(START, (START,) * machines, (START,) * machines)
    came: dict[State, tuple[State, str] | None] = {first: None}
    faults: dict[str, list[str]] = {}

    def way(state: State, *last: str) -> list[str]:
        found = [*last]
        while before := came[state]:
            state, step = before
            found.insert(0, step)
        return found

    waiting = deque([first])
    while waiting:
        state = waiting.popleft()
        if (wrong := wrong_at_the_end(state)) and wrong not in faults:
            faults[wrong] = way(state)
        for step, new in steps(state, most):
            if (wrong := wrong_after(step, state, new)) and wrong not in faults:
                faults[wrong] = way(state, step)
            if new not in came:
                came[new] = (state, step)
                waiting.append(new)
    return len(came), faults


@pytest.mark.parametrize(("machines", "most"), [(2, 4), (3, 3)])
def test_no_order_of_changes_does_harm(machines: int, most: int) -> None:
    states, faults = explore(machines, most)
    assert not faults
    assert states > 5000  # so it did go through them


def test_it_finds_the_fault_that_version_0_1_0_had(monkeypatch: pytest.MonkeyPatch) -> None:
    """There, each file followed a choice of its own."""
    monkeypatch.setattr(sync, "_entry", lambda path: path)
    assert explore(2, 2)[1] == {
        "the entry of a run and its log say different things": [
            *("0 records", "0 saves", "1 settles", "1 loads and an agent keeps mine"),
        ]
    }


def test_it_finds_a_purge_that_gives_way(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync, "_belongs", lambda path, marks: True)
    assert "what was purged is back" in explore(2, 2)[1]
