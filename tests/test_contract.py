"""The in-memory store keeps every promise, and each case catches a store that breaks its promise."""

from collections.abc import Callable, Collection
from dataclasses import replace
from typing import Any

import pytest

from agent_memory import contract
from agent_memory.api import HERE
from agent_memory.entry import Author, Entry
from agent_memory.policy import Policy
from agent_memory.standin import InMemory
from agent_memory.store import newest_first


@pytest.mark.parametrize("case", contract.CASES, ids=lambda case: case.name)
def test_the_store_in_memory(case: contract.Case) -> None:
    make: Any = InMemory  # it doesn't have all calls yet
    case.run(make)


def test_what_another_tool_wrote() -> None:
    """It may not say when it was written, and it may name an entry of another type as its replacement."""
    memory = InMemory([contract.ALLOWED])
    hidden = contract.entry("r-1", type="Record", key="otter", local_only=True)
    old = contract.entry("Old one", key="otter", author=Author(name=""), written_at="", status="superseded")
    old = replace(old, replaced_by="/other/r-1.md")
    memory.shelf.save([old, hidden, contract.entry("d-1", key="otter")])
    assert [each.id for each in memory.get("otter", HERE).entries] == ["d-1", "r-1", "Old one"]
    assert [each.id for each in memory.explain("Old one", HERE).history] == ["Old one", "r-1"]
    assert "r-1" not in repr(memory.explain("Old one", contract.HOSTED))


def test_every_case_says_what_it_promises() -> None:
    assert all(case.promise for case in contract.CASES)


Change = Callable[[InMemory], None]
FAULTS: dict[str, list[Change]] = {}


def breaks(*names: str) -> Callable[[Change], Change]:
    def add(change: Change) -> Change:
        for name in names:
            FAULTS.setdefault(name, []).append(change)
        return change

    return add


def after(memory: InMemory, call: str, change: Callable[..., Any]) -> None:
    """Let a call answer with what `change` makes of its answer and its arguments."""
    original = getattr(memory, call)
    setattr(memory, call, lambda *args, **more: change(original(*args, **more), *args, **more))


def then(memory: InMemory, call: str, act: Callable[[], object]) -> None:
    """Do something more after a call, and let its answer stand."""

    def keep(answer: Any, *args: Any, **more: Any) -> Any:
        act()
        return answer

    after(memory, call, keep)


def without(memory: InMemory, call: str, **values: Any) -> None:
    after(memory, call, lambda answer, *args, **more: replace(answer, **values))


@breaks("a_name_that_fits_in_no_file_is_refused")
def keeps_whatever_a_call_made(memory: InMemory) -> None:
    memory._keep = memory.shelf.save  # type: ignore[method-assign]


@breaks("a_name_that_fits_in_no_file_is_refused")
def lets_nobody_dispute(memory: InMemory) -> None:
    original = memory._unsettled
    memory._unsettled = lambda *args: "" if not args[3] else original(*args)  # type: ignore[method-assign]


@breaks("nothing_found_is_not_a_failure")
def says_that_nothing_was_found_when_broken(memory: InMemory) -> None:
    without(memory, "get", problem="")


@breaks("nothing_found_is_not_a_failure")
def calls_an_empty_answer_a_failure(memory: InMemory) -> None:
    after(memory, "get", lambda answer, *args: answer if answer.entries else replace(answer, problem="nothing found"))


@breaks("nothing_found_is_not_a_failure")
def calls_an_unknown_id_a_failure(memory: InMemory) -> None:
    after(memory, "explain", lambda answer, *args: answer if answer.entry else replace(answer, problem="no such id"))


@breaks("get_finds_exactly_the_key")
def takes_part_of_a_key(memory: InMemory) -> None:
    def loose(found: Any, key: str, reader: Any) -> Any:
        more = [entry for entry in memory.shelf.entries.values() if entry.key.startswith(key)]
        more = [entry for entry in more if entry not in found.entries]
        return replace(found, entries=(*found.entries, *more))

    after(memory, "get", loose)


@breaks("get_finds_exactly_the_key")
def puts_the_newest_first(memory: InMemory) -> None:
    def newest(found: Any, *args: Any) -> Any:
        return replace(found, entries=tuple(sorted(found.entries, key=newest_first(found.entries).index)))

    after(memory, "get", newest)


@breaks("propose_needs_a_source")
def believes_a_claim_that_a_person_settled_it(memory: InMemory) -> None:
    original = memory.propose
    memory.propose = lambda entry: original(replace(entry, settled_by=""))  # type: ignore[method-assign]


@breaks("propose_needs_a_source")
def keeps_what_it_refuses(memory: InMemory) -> None:
    after(memory, "propose", lambda kept, entry: (memory.shelf.entries.setdefault(entry.id, entry), kept)[1])


@breaks("replacing_keeps_the_history")
def replaces_on_a_mere_suggestion(memory: InMemory) -> None:
    def eager(kept: Any, entry: Entry) -> Any:
        for id in entry.replaces if kept.ids else ():
            memory.shelf.entries[id] = replace(memory.shelf.entries[id], status="superseded", replaced_by=entry.id)
        return kept

    after(memory, "propose", eager)


@breaks("one_entry_holds_for_a_key")
def lets_two_hold(memory: InMemory) -> None:
    def force(kept: Any, id: str, status: Any, by: str, *, at: str) -> Any:
        if kept.problem and id in memory.shelf.entries and by == contract.PERSON:
            memory.shelf.entries[id] = replace(memory.shelf.entries[id], status=status)
            return replace(kept, problem="", ids=(id,))
        return kept

    after(memory, "settle", force)


@breaks("an_agent_confirms_nothing", "who_has_less_weight_changes_nothing")
def takes_anybody_for_a_person(memory: InMemory) -> None:
    original = memory.settle
    memory.settle = lambda id, status, by, *, at: original(id, status, "human:x", at=at)  # type: ignore[method-assign]


@breaks("an_unlisted_vendor_gets_nothing")
def serves_every_vendor(memory: InMemory) -> None:
    memory.policy = Policy(("Example Labs", "Other Labs"))


@breaks("a_secret_is_never_kept")
def keeps_secrets_in_entries(memory: InMemory) -> None:
    after(memory, "propose", lambda kept, entry: (memory.shelf.entries.setdefault(entry.id, entry), kept)[1])


@breaks("local_only_stays_here")
def shows_local_entries(memory: InMemory) -> None:
    memory._hidden = lambda reader: set()  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def shows_what_cites_a_local_entry(memory: InMemory) -> None:
    def marked(reader: Any) -> set[str]:
        return {id for id, entry in memory.shelf.entries.items() if entry.local_only and reader.hosted}

    memory._hidden = marked  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def shows_the_ids_of_local_entries(memory: InMemory) -> None:
    memory._view = lambda entry, hidden: entry  # type: ignore[method-assign]


def test_every_case_has_a_fault() -> None:
    assert set(FAULTS) == {case.name for case in contract.CASES}


@pytest.mark.parametrize(("name", "change"), [(name, change) for name, all in FAULTS.items() for change in all])
def test_a_fault_is_caught(name: str, change: Change) -> None:
    def make(vendors: Collection[str] | None, *, broken: bool = False) -> Any:  # it doesn't have all calls yet
        memory = InMemory(vendors, broken=broken)
        change(memory)
        return memory

    assert name in contract.failures(make)
