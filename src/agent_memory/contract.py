"""Tests that say whether a store keeps the promises of `agent_memory.api`.  They need no test runner.

    from agent_memory import contract

    def make(vendors, *, broken=False):
        return MyStore(...)  # empty, for a project that allows these vendors; None if it has no list

    assert contract.failures(make) == {}

With pytest, `@pytest.mark.parametrize("case", contract.CASES, ids=lambda case: case.name)` and `case.run(make)` give
one test for each promise.  With `broken`, the store has to be one that can't be read.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from typing import Any, Protocol

from agent_memory.api import (
    HERE,
    Author,
    Confirmation,
    Entry,
    Memory,
    Reader,
    Source,
)

ALLOWED = "Example Labs"
AGENT = Author(name="example-agent/1.0", vendor=ALLOWED, model="example-1")
PERSON = "human:jo.example"
CHECK = "process:tests"
HOSTED = Reader(vendor=ALLOWED)
AT = "2026-03-02T09:00:00Z"
LATER = "2026-03-09T09:00:00Z"


class Make(Protocol):
    def __call__(self, vendors: Collection[str] | None, *, broken: bool = False) -> Memory: ...


class Broken(AssertionError):
    """The store does not keep a promise."""


@dataclass(frozen=True)
class Case:
    name: str
    promise: str
    run: Callable[[Make], None]


CASES: list[Case] = []


def failures(make: Make) -> dict[str, str]:
    """The promises that the store doesn't keep, by name, with what went wrong."""
    found = {}
    for case in CASES:
        try:
            case.run(make)
        except Exception as error:  # whatever a store raises, it breaks the promise
            found[case.name] = f"{case.promise} {type(error).__name__}: {error}"
    return found


def promise(run: Callable[[Make], None]) -> Callable[[Make], None]:
    CASES.append(Case(run.__name__, " ".join((run.__doc__ or "").split()), run))
    return run


def must(holds: object, otherwise: str) -> None:
    if not holds:
        raise Broken(otherwise)


def entry(id: str, **values: Any) -> Entry:
    """A suggestion with everything that it needs."""
    given: dict[str, Any] = {
        "type": "Decision",
        "title": f"About {id}",
        "author": AGENT,
        "written_at": AT,
        "sources": (Source(resource="https://example.com/notes", kind="outside"),),
    }
    return Entry(id=id, **(given | values))


def propose(memory: Memory, *entries: Entry) -> None:
    for each in entries:
        kept = memory.propose(each)
        must(kept.ids == (each.id,) and not kept.problem, f"a sound suggestion was refused: {kept}")


def confirm(memory: Memory, id: str, by: str = PERSON, at: str = AT) -> None:
    kept = memory.settle(id, "confirmed", by, at=at)
    must(id in kept.ids and not kept.problem, f"{by} could not confirm {id}: {kept}")


@promise
def a_name_that_fits_in_no_file_is_refused(make: Make) -> None:
    """Whoever gives no name, or one with half a character in it, gets an answer with a problem, and not an error."""
    memory = make(None)
    propose(memory, entry("d-1"))
    half = "\ud800"
    for name in ("", half):
        must(memory.settle("d-1", "disputed", name, at=AT).problem, f"{name!r} could dispute")
    must(memory.settle("d-1", "confirmed", f"human:{half}", at=AT).problem, "somebody without a name could confirm")
    must(_status(memory, "d-1") == "assumed", "a refused call changed something")
    must(not memory.explain(half, HERE).entry, "it shows an entry for half a character")
    must(not memory.get(half, HERE).entries, "it knows a key with half a character")


@promise
def nothing_found_is_not_a_failure(make: Make) -> None:
    """Finding nothing is an answer without a problem, and not being able to look is one with a problem."""
    empty = make(None)
    for answer in (empty.get("unicorn", HERE), empty.explain("unicorn", HERE)):
        must(not answer.problem, f"an empty store said {answer.problem}")
    broken = make(None, broken=True)
    answers = {
        "get": broken.get("unicorn", HERE),
        "explain": broken.explain("unicorn", HERE),
        "propose": broken.propose(entry("d-1")),
        "settle": broken.settle("d-1", "confirmed", PERSON, at=AT),
    }
    silent = [name for name, answer in answers.items() if not answer.problem]
    must(not silent, f"a broken store said nothing about it in {', '.join(silent)}")


@promise
def get_finds_exactly_the_key(make: Make) -> None:
    """Only the same key counts, what holds now comes first, and the order is always the same."""
    memory = make(None)
    propose(memory, entry("d-1", key="uploads.retry"), entry("d-9", key="uploads.retry.limit"))
    confirm(memory, "d-1")
    propose(memory, entry("d-2", key="uploads.retry", written_at=LATER, replaces=("d-1",)))
    confirm(memory, "d-2", at=LATER)
    propose(memory, entry("d-3", key="uploads.retry", written_at="2026-04-01"))
    for _ in range(3):
        found = [(each.id, each.status) for each in memory.get("uploads.retry", HERE).entries]
        expected = [("d-2", "confirmed"), ("d-3", "assumed"), ("d-1", "superseded")]
        must(found == expected, f"it answered {found}")
    must(not memory.get("uploads", HERE).entries, "part of a key was enough")


@promise
def propose_needs_a_source(make: Make) -> None:
    """A suggestion is refused and not kept if it lacks a source, a time or a sound name, or calls itself confirmed."""
    memory = make(None)
    sure = entry("d-2")
    for wrong in (
        entry("d-1", sources=()),
        entry("d-1", sources=(Source(resource="../decisions/d-9.md", kind="tool"),)),
        replace(sure, status="confirmed", confirmed=(Confirmation(by=PERSON, at=AT),)),
        replace(sure, settled_by=PERSON),
        entry("d-3", title=" "),
        entry("d-3", written_at=""),
        entry("D-3"),
        entry("d-4", replaces=("nobody",)),
        entry("d-5", other={"on": 1}),
    ):
        kept = memory.propose(wrong)
        must(kept.problem and not kept.ids, f"it took {wrong}")
        must(not memory.explain(wrong.id, HERE).entry, f"it refused {wrong.id} and kept it")
    propose(memory, sure)
    must(memory.propose(entry("d-2", title="Another")).problem, "an id was used twice")


@promise
def a_secret_is_never_kept(make: Make) -> None:
    """An entry that holds what looks like a password or a key is refused."""
    memory = make(None)
    key = "ghp_" + "a1" * 20  # in two parts, so that no scan takes this file for a leak
    for field in ("title", "body", "words", "key"):
        must(memory.propose(entry("d-1", **{field: f"mink {key}"})).problem, f"it took a key in the {field}")
        must(not memory.explain("d-1", HERE).entry, "it refused it and kept it")


@promise
def replacing_keeps_the_history(make: Make) -> None:
    """What was replaced says by what and when, and the history leads from the first to the last."""
    memory = make(None)
    propose(memory, entry("d-1"))
    confirm(memory, "d-1")
    propose(memory, entry("d-2", replaces=("d-1",)))
    must(memory.explain("d-1", HERE).entry == memory.explain("d-2", HERE).history[0], "the history is not the entries")
    must(_status(memory, "d-1") == "confirmed", "a mere suggestion replaced a decision")
    confirm(memory, "d-2", at=LATER)
    old = memory.explain("d-1", HERE)
    must(old.entry and old.entry.status == "superseded", "the old entry still holds")
    said = old.entry and (old.entry.replaced_by, old.entry.dropped_at)
    must(said == ("d-2", LATER), f"it doesn't say by what or when: {said}")
    for id in ("d-1", "d-2"):
        ids = [each.id for each in memory.explain(id, HERE).history]
        must(ids == ["d-1", "d-2"], f"the history of {id} is {ids}")


@promise
def one_entry_holds_for_a_key(make: Make) -> None:
    """A second one for the same key and time is confirmed only if it says what it replaces."""
    memory = make(None)
    propose(
        memory,
        entry("d-1", key="tea", true_from="2026-01-01"),
        entry("d-2", key="tea", true_from="2026-02-01"),
        entry("d-3", key="tea", true_from="2025-01-01", true_until="2026-01-01"),
    )
    confirm(memory, "d-1")
    must(memory.settle("d-2", "confirmed", PERSON, at=AT).problem, "two answers hold for one key")
    must(_status(memory, "d-2") == "assumed", "it was refused and confirmed all the same")
    confirm(memory, "d-3")


@promise
def an_agent_confirms_nothing(make: Make) -> None:
    """An agent can dispute what is assumed, and can neither confirm nor withdraw."""
    memory = make(None)
    propose(memory, entry("d-1"))
    for by in (AGENT.name, "human:", "process:", "", "team:all"):
        for status in ("confirmed", "withdrawn"):
            must(memory.settle("d-1", status, by, at=AT).problem, f"{by!r} could make it {status}")
    must(_status(memory, "d-1") == "assumed", "a refused call changed it")
    must(not memory.settle("d-1", "disputed", AGENT.name, at=AT).problem, "an agent could not dispute it")
    must(_status(memory, "d-1") == "disputed", "it is not disputed")


@promise
def who_has_less_weight_changes_nothing(make: Make) -> None:
    """What a person settled, only a person changes, and what a check settled, only a check or a person."""
    memory = make(None)
    propose(memory, entry("by-person", key="tea"), entry("by-check"), entry("dropped"))
    confirm(memory, "by-person")
    confirm(memory, "by-check", CHECK)
    memory.settle("dropped", "withdrawn", PERSON, at=AT)
    propose(memory, entry("better", key="tea", replaces=("by-person",)))
    for id, status, by in (
        ("by-person", "disputed", AGENT.name),
        ("by-person", "disputed", CHECK),
        ("by-person", "withdrawn", CHECK),
        ("by-check", "disputed", AGENT.name),
        ("dropped", "confirmed", CHECK),
        ("dropped", "disputed", AGENT.name),
        ("better", "confirmed", CHECK),
    ):
        must(memory.settle(id, status, by, at=LATER).problem, f"{by} could make {id} {status}")  # type: ignore[arg-type]
    now = [_status(memory, id) for id in ("by-person", "by-check", "dropped", "better")]
    must(now == ["confirmed", "confirmed", "withdrawn", "assumed"], f"a refused call changed something: {now}")
    confirm(memory, "better", PERSON, LATER)


@promise
def an_unlisted_vendor_gets_nothing(make: Make) -> None:
    """A vendor that is not on the project's list gets nothing from any call, and nobody hosted does without a list."""
    for vendors, vendor in ((None, ALLOWED), ((), ALLOWED), ((ALLOWED,), "Other Labs"), ((ALLOWED,), "")):
        memory = make(vendors)
        propose(memory, entry("d-1", title="Heron", key="heron"))
        reader = Reader(vendor=vendor)
        get, explain = memory.get("heron", reader), memory.explain("d-1", reader)
        must(not get.entries, f"{vendor} got entries")
        must(not explain.entry and not explain.history, f"{vendor} got entries")
        must(all(answer.problem for answer in (get, explain)), f"{vendor} was not told why")
        must(memory.get("heron", HERE).entries, "a reader on this machine got nothing")
    must(memory.get("heron", Reader(vendor=ALLOWED.upper())).entries, "a listed vendor got nothing")


@promise
def local_only_stays_here(make: Make) -> None:
    """A hosted model gets nothing that is marked local only or cites it, and learns only that there is something."""
    memory = make((ALLOWED,))
    must(not memory.get("lynx", HOSTED).partial, "it hides something in an empty store")
    propose(memory, entry("d-1", title="Lynx", key="lynx", local_only=True))
    propose(memory, entry("d-2", title="Lynx two", key="lynx", replaces=("d-1",)))
    cites = (Source(resource="/decisions/d-1.md", kind="model"),)
    propose(memory, entry("d-3", title="Lynx three", key="lynx", sources=cites))
    cites_that = (Source(resource="/decisions/d-3.md", kind="model"),)
    propose(memory, entry("d-4", title="Lynx four", key="lynx", sources=cites_that))
    get = memory.get("lynx", HOSTED)
    must([each.id for each in get.entries] == ["d-2"], f"it got {get}")
    must("d-1" not in repr((get, memory.explain("d-2", HOSTED))), "the id of a hidden entry is shown")
    no, none = (memory.explain(id, HOSTED) for id in ("d-1", "d-0"))
    must(not no.entry and no.problem.replace("d-1", "d-0") == none.problem, f"{no.problem} is not {none.problem}")
    must([each.id for each in memory.explain("d-2", HOSTED).history] == ["d-2"], "it is in a history")
    other = memory.get("nothing like it", HOSTED)
    answers = (get, other, no, none, memory.explain("d-2", HOSTED))
    must(all(answer.partial for answer in answers), "it doesn't say that it hides something")
    must(len(memory.get("lynx", HERE).entries) == 4, "a reader on this machine doesn't get everything")


def _status(memory: Memory, id: str) -> str:
    found = memory.explain(id, HERE).entry
    return found.status if found else "gone"
