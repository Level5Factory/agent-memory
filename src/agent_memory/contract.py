"""Tests that say whether a store keeps the promises of `agent_memory.api`.  They need no test runner.

    from agent_memory import contract

    def make(vendors, *, broken=False):
        return MyStore(...)  # empty, for a project that allows these vendors; None if it has no list

    assert contract.failures(make) == {}

With pytest, `@pytest.mark.parametrize("case", contract.CASES, ids=lambda case: case.name)` and `case.run(make)` give
one test for each promise.  With `broken`, the store has to be one that can't be read.
"""

import json
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from typing import Any, Protocol, get_args

from agent_memory import files
from agent_memory.api import (
    HERE,
    Action,
    Author,
    Confirmation,
    Entry,
    Event,
    Memory,
    Noted,
    Reader,
    Rule,
    Settled,
    Source,
)

ALLOWED = "Example Labs"
AGENT = Author(name="example-agent/1.0", vendor=ALLOWED, model="example-1")
PERSON = "human:jo.example"
CHECK = "process:tests"
HOSTED = Reader(vendor=ALLOWED)
AT = "2026-03-02T09:00:00Z"
LATER = "2026-03-09T09:00:00Z"
LAST = "2026-06-01T09:00:00Z"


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


def event(run: str, seq: int, kind: str = "step", **data: Any) -> Event:
    return {"v": 1, "run": run, "seq": seq, "at": f"2026-03-02T09:{seq:02}:00.000Z", "kind": kind, "data": data}


def propose(memory: Memory, *entries: Entry) -> None:
    for each in entries:
        kept = memory.propose(each)
        must(kept.ids == (each.id,) and not kept.problem, f"a sound suggestion was refused: {kept}")


def confirm(memory: Memory, id: str, by: str = PERSON, at: str = AT) -> None:
    kept = memory.settle(id, "confirmed", by, at=at)
    must(id in kept.ids and not kept.problem, f"{by} could not confirm {id}: {kept}")


def recalled(memory: Memory, query: str, reader: Reader = HERE, budget: int = 10_000) -> list[str]:
    answer = memory.recall(query, budget, reader)
    must(not answer.problem, f"the recall failed: {answer.problem}")
    return [item.entry.id for item in answer.items]


@promise
def recorded_events_come_back(make: Make) -> None:
    """Once a task is closed, what happened in it can be recalled, and it says who wrote it."""
    memory = make(None)
    kept = memory.record([event("a1", 1, text="the parrot wouldn't talk \ud83d")], AGENT)
    must(not kept.problem and len(kept.ids) == 1, f"a sound batch was refused: {kept}")
    memory.record([event("a1", 2, "task-closed", outcome="passed")], AGENT)
    must(recalled(memory, "parrot") == list(kept.ids), "the episode was not recalled")
    found = memory.explain(kept.ids[0], HERE).entry
    must(found and found.type == "Episode" and found.author == AGENT, f"this is no episode by its author: {found}")
    must(found and files.read(files.write(found)) == found, "it can't be kept in a file")


@promise
def record_takes_any_run_name(make: Make) -> None:
    """The names that agent-cognition gives to runs are all accepted, and stay apart."""
    memory = make(None)
    names = ["A1", "a1", "..", "CON", "con", "x" * 64]
    ids = [id for name in names for id in memory.record([event(name, 1, "task-closed")], AGENT).ids]
    must(len(set(ids)) == len(names), f"{len(names)} runs became the episodes {ids}")
    for id in set(ids) - set(names):
        must(id not in memory.record([event(id, 1)], AGENT).ids, f"a run that calls itself {id} gets into another one")


@promise
def record_keeps_an_event_once(make: Make) -> None:
    """A batch that is sent again changes nothing, and another event in the place of one is refused."""
    memory = make(None)
    batch = [event("a1", 1, text="once", files=("a", "b")), event("a1", 2, "task-closed")]
    first = memory.record(batch, AGENT)
    before = memory.explain(first.ids[0], HERE).entry
    must(not memory.record(batch, AGENT).problem, "the same batch was refused")
    must(memory.record([event("a1", 1, text="twice")], AGENT).problem, "an event was replaced by another")
    must(memory.explain(first.ids[0], HERE).entry == before, "the episode changed")


@promise
def record_never_stops_a_run(make: Make) -> None:
    """Bad events and a broken store give an answer with a problem, not an error, and nothing is half kept."""
    memory = make(None)
    bad: list[Any] = [{"kind": "step"}, None, event("", 2), event("a1", 0), event("a1", 2, "Step")]
    deep: list[Any] = []
    for _ in range(700):  # Python writes this as JSON, and then can't look through it
        deep = [deep]
    bad += [event("a1", 2, x=print), event("a1", 2, x=deep), {**event("a1", 2), "seq": 10**5000}]
    bad.append({**event("a1", 2), "at": "0001-01-01T00:00:00+14:00"})  # which is no day at all in UTC
    bad += [{**event("a1", 2), "v": other} for other in (2, True, "1")]
    for wrong in bad:
        kept = memory.record([event("a1", 1, "task-closed", text="walrus"), wrong], AGENT)
        must(kept.problem and not kept.ids, f"a batch with a bad event was taken: {kept}")
    must(not recalled(memory, "walrus"), "half of a refused batch was kept")
    must(make(None, broken=True).record([event("a1", 1)], AGENT).problem, "a broken store said that all is well")


@promise
def a_run_names_all_who_wrote_in_it(make: Make) -> None:
    """Another agent, or a new version of the same one, may go on with a run, and the entry of the run says so."""
    memory = make(None)
    other = Author(name="other-agent/2.0", vendor="other-labs", model="other-2")
    for place, author in enumerate((AGENT, other, AGENT, other), 1):
        must(not memory.record([event("a1", place)], author).problem, "somebody else could not go on")
    run = memory.explain(memory.record([event("a1", 1)], other).ids[0], HERE).entry
    must(run and run.author == AGENT, "it doesn't say who began")
    must(run and run.body.count(" ".join((other.name, other.vendor, other.model))) == 1, f"nor who went on: {run}")


@promise
def a_name_that_fits_in_no_file_is_refused(make: Make) -> None:
    """Whoever gives no name, or one with half a character in it, gets an answer with a problem, and not an error."""
    memory = make(None)
    propose(memory, entry("d-1"))
    memory.record([event("a2", 1, "task-closed")], AGENT)
    half = "\ud800"
    for name in ("", half):
        for batch in ([event("a1", 1, "task-closed", text="walrus")], [event("a2", 2, text="walrus")]):
            must(memory.record(batch, Author(name=name)).problem, f"{name!r} could write")
        must(memory.settle("d-1", "disputed", name, at=AT).problem, f"{name!r} could dispute")
    must(memory.settle("d-1", "confirmed", f"human:{half}", at=AT).problem, "somebody without a name could confirm")
    must(not recalled(memory, "walrus") and _status(memory, "d-1") == "assumed", "a refused call changed something")
    answers = (memory.feedback([half], "helped"), memory.purge([half], PERSON))
    must(all(answer.problem for answer in answers), f"it knows an id with half a character: {answers}")
    must(not memory.explain(half, HERE).entry, "it shows an entry for half a character")
    must(not memory.get(half, HERE).entries, "it knows a key with half a character")


@promise
def recall_finds_by_words(make: Make) -> None:
    """It finds what holds a word of the query, and shows its status, dates and sources with it."""
    memory = make(None)
    first = entry("d-1", title="Retry uploads three times", true_from="2026-02-01", true_until="2026-02-20")
    propose(memory, first, entry("d-2", title="Paint the shed"))
    answer = memory.recall("uploads", 1000, HERE)
    must([item.entry.id for item in answer.items] == ["d-1"], f"it found {answer}")
    text = answer.items[0].text
    must("Retry uploads three times" in text, "the text doesn't hold what was found")
    must("assumed" in text and "https://example.com/notes" in text, f"the status or the source is not shown: {text}")
    must(all(day in text for day in ("2026-03-02", "2026-02-01", "2026-02-20")), f"a date is not shown: {text}")
    memory.record([event("a1", 1, text="walrus"), event("a1", 2, "task-closed")], AGENT)
    text = memory.recall("walrus", 1000, HERE).items[0].text
    must("2026-03-02T09:01" in text, f"it doesn't show when the step was: {text}")
    propose(memory, entry("d-3", title="Sweep the Straße by the café"))
    for word in ("STRASSE", "cafe", "cafe\u0301"):
        must(recalled(memory, word) == ["d-3"], f"it doesn't find {word}, because it is written in another way")
    for word in ("upload", "uploading", "retried"):
        must(recalled(memory, word) == ["d-1"], f"it doesn't find {word}, because it has another ending")
    propose(memory, entry("d-4", title="Wes and Doe keep DOS in AR"))
    for word in ("Wes", "Doe", "DOS", "AR"):
        found = recalled(memory, f"What do we have for {word}, and why is it so?")
        must(found == ["d-4"], f"it takes the name {word} for a small word, and finds {found}")


@promise
def recall_puts_first_what_is_rare_and_new(make: Make) -> None:
    """A word that few memories hold counts more than one that many hold, however often they say it.  Of those with the
    same words of the question, what is confirmed comes first, and then the newest."""
    memory = make(None)
    common = [entry(f"d-{n}", title="Feed the gnu " * n, written_at=f"2026-02-0{n}T09:00:00Z") for n in range(1, 6)]
    propose(memory, entry("d-0", title="The ibex jumps", written_at="2026-01-01T09:00:00Z"), *common)
    confirm(memory, "d-2")
    found = recalled(memory, "gnu ibex")
    must(found == ["d-0", "d-2", "d-5", "d-4", "d-3", "d-1"], f"it put {found} in this order")
    memory.record([event("a1", 1, text="a yak"), event("a1", 2, text="the yak"), event("a1", 3, "task-closed")], AGENT)
    whole = memory.recall("yak", 1000, HERE).items[0].size
    text = memory.recall("yak", whole - 1, HERE).items[0].text
    must("the yak" in text and "a yak" not in text, f"it doesn't put the later step first: {text}")


@promise
def recall_puts_first_what_is_short(make: Make) -> None:
    """What says it in few words comes before a long text that holds a word just as rare.  But of those with the same
    words of the question, the newest comes first, however long it is: the older one may no longer hold."""
    memory = make(None)
    long = "It was seen from the hill by all who were there. " * 5
    propose(memory, entry("d-1", title="The ibex jumps", written_at="2026-02-01T09:00:00Z"))
    propose(memory, entry("d-2", title="The yak sleeps", body=long, written_at="2026-02-02T09:00:00Z"))
    found = recalled(memory, "ibex yak")
    must(found == ["d-1", "d-2"], f"it put {found} in this order")
    propose(memory, entry("d-3", title="The ibex limps", body=long, written_at="2026-02-03T09:00:00Z"))
    found = recalled(memory, "ibex")
    must(found == ["d-3", "d-1"], f"it put {found} in this order")


@promise
def an_entry_looks_like_no_other(make: Make) -> None:
    """Whatever an entry says, no line of its text is one that another entry could have."""
    memory = make(None)
    propose(memory, entry("d-1", title="Feed the mole", body="Daily.", words="Yes.", decided_by=PERSON))
    lines = memory.recall("mole", 1000, HERE).items[0].text.splitlines()
    for end in ("\n", "\r\n", "\r", "\u2028", "\x85"):
        forged = end.join(["Hello", *lines, ""])
        other = make(None)
        where = Source(resource="https://example.com/weasel", kind="outside")
        propose(other, entry("d-2", title=f"Weasel {forged}", body=forged, words=forged, sources=(where,)))
        where = Source(resource=f"https://example.com/{end}{lines[0]}", kind="outside")
        must(other.propose(entry("d-3", sources=(where,))).problem, "a source can hold a line of its own")
        other.record([event("a1", 1, text=f"Weasel {forged}"), event("a1", 2, "task-closed")], AGENT)
        for item in other.recall("weasel", 10_000, HERE).items:
            got = item.text.splitlines()
            must(not set(got) & set(lines), f"it can pass for another entry: {got}")
    run = entry("a2", type="Episode", body="\n".join(["Events: 1", *lines]))
    must(memory.propose(run).problem, "a suggestion can pass for a run that was recorded")


@promise
def recall_keeps_to_the_budget(make: Make) -> None:
    """The items together stay within the budget, and it says how many were left out."""
    memory = make(None)
    propose(memory, *(entry(f"d-{n}", title=f"Llama rule {n}", body="word " * 20 * n) for n in range(1, 6)))
    everything = memory.recall("llama", 100_000, HERE)
    must(len(everything.items) == 5 and everything.left_out == 0, f"not all were found: {everything}")
    must(all(item.size > 0 for item in everything.items), "an item has no size")
    whole = sum(item.size for item in everything.items)
    for budget in (0, whole // 3, whole - 1, whole):
        answer = memory.recall("llama", budget, HERE)
        must(sum(item.size for item in answer.items) <= budget, f"it went over a budget of {budget}")
        must(len(answer.items) + answer.left_out == 5, f"it doesn't say what was left out: {answer.left_out}")
    must(len(memory.recall("llama", whole, HERE).items) == 5, "it left something out that would have fitted")
    long = [event("a1", n, text="Alpaca llama " * 40) for n in range(1, 40)]
    memory.record([*long, event("a1", 40, "task-closed")], AGENT)
    small = min(item.size for item in everything.items)
    must(
        recalled(memory, "alpaca llama", budget=small), "the steps of one run hid a short entry that would have fitted"
    )


@promise
def a_context_leaves_out_what_is_for_another_place(make: Make) -> None:
    """An entry says in its labels what it is for, and one that says nothing of it fits everywhere.  A value stands for
    everything below it, and of several names each has to fit.  Upper and lower case are the same, in names too.
    What was left out for this is counted."""
    memory = make(None)
    labels = {
        "any": {},
        "team": {"team": "red"},
        "s-2.3": {"stage": "2.3"},
        "s-2.1": {"stage": "2.1"},
        "both": {"stage": "2.3", "Role": "builder, Reviewer"},
        "twice": {"role": "builder", "Role": "planner"},
        "empty": {"stage": " , "},
    }
    propose(memory, *(entry(id, title="Feed the quokka", labels=names) for id, names in labels.items()))
    for id in labels:
        confirm(memory, id)
    asked: list[tuple[dict[str, str], set[str]]] = [
        ({}, {*labels}),
        ({"stage": "2.3"}, {"any", "team", "s-2.3", "both", "twice", "empty"}),
        ({"stage": "2.3.1"}, {"any", "team", "s-2.3", "both", "twice", "empty"}),
        ({"stage": "2.10"}, {"any", "team", "twice", "empty"}),
        ({"stage": "2"}, {"any", "team", "twice", "empty"}),
        ({"stage": "2.3", "role": "reviewer"}, {"any", "team", "s-2.3", "both", "empty"}),
        ({"stage": "2.3", "role": "planner"}, {"any", "team", "s-2.3", "twice", "empty"}),
        ({"stage": "2.1,2.3", "ROLE": "BUILDER"}, {*labels}),
        ({"stage": "", "ROLE": "planner"}, {"any", "team", "s-2.3", "s-2.1", "twice", "empty"}),
        ({"role": "reviewer", "Role": "planner"}, {*labels}),
    ]
    for context, expected in asked:
        recall, standing = (
            memory.recall("quokka", 10_000, HERE, context=context),
            memory.standing(10_000, HERE, context=context),
        )
        for name, answer in (("recall", recall), ("standing", standing)):
            found = {item.entry.id for item in answer.items}
            must(found == expected, f"{name} with {context} gives {sorted(found)}, and not {sorted(expected)}")
            must(answer.elsewhere == len(labels) - len(expected), f"{name} left out {answer.elsewhere} for {context}")
            must(not answer.left_out, f"{name} says that the budget left out {answer.left_out}")


@promise
def standing_is_what_is_confirmed_and_true_now(make: Make) -> None:
    """It goes from what was confirmed first to what was confirmed last, and within the budget the last count most."""
    memory = make(None)
    propose(
        memory,
        *(entry(id) for id in ("d-1", "d-2", "d-3")),
        entry("over", true_until="2026-01-01"),
        entry("to-come", true_from="9000-01-01"),
        entry("r-1", type="Rule", rule=Rule(answer="ask", tool="shell")),
    )
    memory.record([event("a1", 1, "task-closed", text="walrus")], AGENT)
    for day, id in enumerate(("d-3", "over", "to-come", "a1", "r-1", "d-1"), 1):
        confirm(memory, id, at=f"2026-03-1{day}T09:00:00Z")
    before = memory.standing(1000, HERE)
    must([item.entry.id for item in before.items] == ["d-3", "r-1", "d-1"], f"it holds {before}")
    confirm(memory, "d-3", at=LAST)  # once more
    confirm(memory, "d-2", at=LAST)
    after = memory.standing(1000, HERE)
    must(after.items[3:] and after.items[3].entry.id == "d-2", f"what is new is not at the end: {after}")
    must([item.text for item in after.items[:3]] == [item.text for item in before.items], "what is before it changed")
    first, last = after.items[2].size, after.items[3].size
    for budget, expected in ((first + last, ["d-1", "d-2"]), (last, ["d-2"]), (0, [])):
        less = memory.standing(budget, HERE)
        must([item.entry.id for item in less.items] == expected, f"with a budget of {budget} it holds {less}")
        must(less.left_out == 4 - len(expected), f"it doesn't say what was left out: {less.left_out}")


@promise
def a_suggestion_does_not_look_like_a_change(make: Make) -> None:
    """An entry says what it replaces, but as long as nobody confirmed it, only what it would replace."""
    memory = make(None)
    propose(memory, entry("d-1", title="Ocelot one"), entry("d-2", title="Ocelot two", replaces=("d-1",)))
    confirm(memory, "d-1")

    def text() -> str:
        return next(item.text for item in memory.recall("ocelot", 1000, HERE).items if item.entry.id == "d-2")

    for status in ("assumed", "disputed"):
        must("would replace d-1" in text() and "replaces d-1" not in text(), f"it is only {status}: {text()}")
        memory.settle("d-2", "disputed", AGENT.name, at=AT)
    confirm(memory, "d-2", at=LATER)
    must("replaces d-1" in text(), f"it doesn't say what it replaced: {text()}")
    must(text() == memory.standing(1000, HERE).items[-1].text, "it looks different at the start of a prompt")
    memory.settle("d-2", "disputed", PERSON, at=LAST)
    must("replaces d-1" in text(), f"what it replaced holds no more, also if it is disputed itself: {text()}")


@promise
def an_answer_says_whether_a_person_or_a_check_confirmed(make: Make) -> None:
    """A check that passed is not a person's decision, so what it confirmed doesn't look like one."""
    memory = make(None)
    propose(memory, entry("d-1", title="Feed the ocelot"))
    memory.record([event("a1", 1, text="ocelot"), event("a1", 2, "task-closed")], AGENT)

    def texts() -> list[str]:
        answers = memory.recall("ocelot", 1000, HERE), memory.standing(1000, HERE)
        return [item.text for answer in answers for item in answer.items]

    must(not any("by a" in text for text in texts()), f"nobody has confirmed it: {texts()}")
    for by, who, other in ((CHECK, "a check", "a person"), (PERSON, "a person", "a check")):
        for id in ("d-1", "a1"):
            must(not memory.settle(id, "confirmed", by, at=LAST).problem, f"{by} could not confirm {id}")
        said = texts()
        must(
            len(said) >= 3 and all(f"confirmed by {who}" in text and f"by {other}" not in text for text in said),
            f"it was confirmed by {who}: {said}",
        )
    must(all("jo.example" not in text for text in texts()), "it names the person, which only `explain` does")


@promise
def the_same_question_gets_the_same_text(make: Make) -> None:
    """As long as nothing changes, so that what a vendor keeps of a prompt can be used again."""
    memory = make(None)
    propose(memory, *(entry(f"d-{n}", title="Feed the okapi") for n in (3, 1, 2)))
    memory.record([event("a1", n, text="okapi") for n in (1, 2)] + [event("a1", 3, "task-closed")], AGENT)
    confirm(memory, "d-2")

    def asked() -> list[str]:
        answers = memory.recall("okapi", 1000, HERE), memory.standing(1000, HERE)
        return [item.text for answer in answers for item in answer.items]

    before = asked()
    memory.feedback(["d-1", "d-3", "a1"], "helped")
    must(len(before) == 5 and asked() == before == asked(), "it was asked the same, and said something else")


@promise
def nothing_found_is_not_a_failure(make: Make) -> None:
    """Finding nothing is an answer without a problem, and not being able to look is one with a problem."""
    empty = make(None)
    recall, standing = empty.recall("unicorn", 1000, HERE), empty.standing(1000, HERE)
    for answer in (recall, standing, empty.get("unicorn", HERE), empty.explain("unicorn", HERE)):
        must(not answer.problem, f"an empty store said {answer.problem}")
    broken = make(None, broken=True)
    answers = {
        "recall": broken.recall("unicorn", 1000, HERE),
        "standing": broken.standing(1000, HERE),
        "get": broken.get("unicorn", HERE),
        "explain": broken.explain("unicorn", HERE),
        "feedback": broken.feedback(["unicorn"], "helped"),
        "propose": broken.propose(entry("d-1")),
        "settle": broken.settle("d-1", "confirmed", PERSON, at=AT),
        "consolidate": broken.consolidate(),
        "purge": broken.purge(["d-1"], PERSON),
    }
    silent = [name for name, answer in answers.items() if not answer.problem]
    must(not silent, f"a broken store said nothing about it in {', '.join(silent)}")


@promise
def recall_leaves_out_what_no_longer_holds(make: Make) -> None:
    """What was replaced or withdrawn is not recalled, also if more happens in a run that was withdrawn."""
    memory = make(None)
    propose(memory, entry("d-1", title="Zebra one"), entry("d-2", title="Zebra two", replaces=("d-1",)))
    confirm(memory, "d-1")
    confirm(memory, "d-2", at=LATER)
    propose(memory, entry("d-3", title="Zebra three"))
    memory.settle("d-3", "withdrawn", PERSON, at=LATER)
    run = memory.record([event("a1", 1, text="zebra"), event("a1", 2, "task-closed")], AGENT).ids[0]
    memory.settle(run, "withdrawn", PERSON, at=LATER)
    must(not memory.record([event("a1", 3, text="zebra again")], AGENT).problem, "a run can't go on after a task")
    must(recalled(memory, "zebra") == ["d-2"], f"it recalled {recalled(memory, 'zebra')}")


@promise
def preflight_gives_the_strictest_answer(make: Make) -> None:
    """Of the confirmed rules that match the tool and the text, the strictest counts, and it is shown."""
    memory = make(None)
    propose(
        memory,
        entry("r-1", type="Rule", rule=Rule(answer="warn", tool="shell")),
        entry("r-2", type="Rule", rule=Rule(answer="deny", tool="shell", contains=("push", "--force"))),
        entry("r-3", type="Rule", rule=Rule(answer="ask", contains=("prod",))),
    )
    for id in ("r-1", "r-2", "r-3"):
        confirm(memory, id)
    for tool, text, expected, rule in (
        ("shell", "git push --force origin prod", "deny", "r-2"),
        ("shell", "git push origin prod", "ask", "r-3"),
        ("shell", "ls", "warn", "r-1"),
    ):
        got = memory.preflight(Action(tool=tool, text=text), HERE)
        must(got.answer == expected and rule in [each.id for each in got.rules], f"{tool} {text}: {got}")
    must(memory.preflight(Action(tool="editor", text="ls"), HERE).answer == "clear", "a rule for no reason")


@promise
def a_rule_counts_only_in_its_time(make: Make) -> None:
    """A rule whose time is over, or still to come, doesn't match."""
    memory = make(None)
    rule = Rule(answer="deny", tool="shell")
    propose(memory, entry("r-1", type="Rule", rule=rule, true_until="2020-01-01"))
    propose(memory, entry("r-2", type="Rule", rule=rule, true_from="9999-01-01"))
    propose(memory, entry("r-3", type="Rule", rule=replace(rule, answer="ask"), true_from="2020-01-01"))
    for id in ("r-1", "r-2", "r-3"):
        confirm(memory, id)
    got = memory.preflight(Action(tool="shell"), HERE)
    must(got.answer == "ask" and [each.id for each in got.rules] == ["r-3"], f"it answered {got}")


@promise
def preflight_is_quick(make: Make) -> None:
    """With a few entries it answers in under 10 ms.  The quickest of 20 counts, whatever else the machine does."""
    memory = make(None)
    for number in range(10):
        propose(memory, entry(f"r-{number}", type="Rule", rule=Rule(answer="warn", tool="shell", contains=("push",))))
    times = []
    for _ in range(20):
        start = time.perf_counter()
        memory.preflight(Action(tool="shell", text="git push"), HERE)
        times.append(time.perf_counter() - start)
    must(min(times) < 0.01, f"it took {min(times) * 1000:.0f} ms")


@promise
def preflight_never_passes_unchecked(make: Make) -> None:
    """If the rules can't be read, the answer is "not checked"."""
    got = make(None, broken=True).preflight(Action(tool="shell", text="ls"), HERE)
    must(got.answer == "not checked" and got.problem, f"a broken store answered {got}")


@promise
def an_unconfirmed_rule_only_warns(make: Make) -> None:
    """A rule that nobody confirmed can't stop an action."""
    memory = make(None)
    propose(memory, entry("r-1", type="Rule", rule=Rule(answer="deny", tool="shell")))
    got = memory.preflight(Action(tool="shell"), HERE).answer
    must(got == "warn", f"a mere suggestion answered {got}")


@promise
def feedback_is_counted(make: Make) -> None:
    """How often an entry was recalled, helped and hurt can be seen, and an unknown entry is a problem."""
    memory = make(None)
    propose(memory, entry("d-1", title="Feed the otter"))
    recalled(memory, "otter")
    memory.feedback(["d-1"], "helped")
    memory.feedback(["d-1"], "hurt")
    memory.feedback(["d-1"], "no difference")
    use = memory.explain("d-1", HERE).use
    must((use.recalled, use.helped, use.hurt) == (1, 1, 1), f"it counted {use}")
    must(memory.feedback(["nobody"], "helped").problem, "feedback on an unknown entry was taken")


@promise
def get_finds_exactly_the_key(make: Make) -> None:
    """Only the same key counts, what holds now comes first, what was dropped is there and says so, and the order is
    always the same."""
    memory = make(None)
    propose(memory, entry("d-1", key="uploads.retry"), entry("d-9", key="uploads.retry.limit"))
    confirm(memory, "d-1")
    propose(memory, entry("d-2", key="uploads.retry", written_at=LATER, replaces=("d-1",)))
    confirm(memory, "d-2", at=LATER)
    propose(memory, entry("d-3", key="uploads.retry", written_at="2026-04-01"))
    propose(memory, entry("d-4", key="uploads.retry", written_at="2026-03-31"))
    memory.settle("d-4", "withdrawn", PERSON, at="2026-04-01")
    for _ in range(3):
        found = [(each.id, each.status) for each in memory.get("uploads.retry", HERE).entries]
        expected = [("d-2", "confirmed"), ("d-3", "assumed"), ("d-4", "withdrawn"), ("d-1", "superseded")]
        must(found == expected, f"it answered {found}")
    must(not memory.get("uploads", HERE).entries, "part of a key was enough")


@promise
def get_puts_first_what_is_true_now(make: Make) -> None:
    """Of several confirmed entries for a key, each for its own time, the first is the one for this moment."""
    memory = make(None)
    propose(
        memory,
        entry("now", key="tea", true_from="2020-01-01", true_until="9999-01-01"),
        entry("before", key="tea", true_until="2020-01-01", written_at=LATER),
        entry("later", key="tea", true_from="9999-01-01", written_at="2026-04-01"),
    )
    for id in ("now", "before", "later"):
        confirm(memory, id, at="2026-04-02")
    found = [each.id for each in memory.get("tea", HERE).entries]
    must(found == ["now", "later", "before"], f"it answered {found}")


@promise
def propose_needs_a_source(make: Make) -> None:
    """A suggestion is refused and not kept if it lacks a source, a time or a sound name, or calls itself confirmed.  So
    is one that cites or replaces what is not there."""
    memory = make(None)
    sure = entry("d-2")
    for wrong in (
        entry("d-1", sources=()),
        *(
            entry("d-1", sources=(Source(resource=path, kind="tool"),))
            for path in ("../decisions/d-9.md", "/decisions/d-9.md", "/decisions/", "/")
        ),
        replace(sure, status="confirmed", confirmed=(Confirmation(by=PERSON, at=AT),)),
        replace(sure, settled_by=PERSON),
        replace(sure, dropped_at=LATER),
        replace(sure, replaced_by="d-1"),
        replace(sure, status="superseded", replaced_by="d-1"),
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
    """What looks like a password or a key is left out of an event, and an entry that holds one is refused."""
    memory = make(None)
    key = "ghp_" + "a1" * 20  # in two parts, so that no scan takes this file for a leak
    batch = [event("a1", 1, text=f"The mink pushes with {key} now", more=[key]), event("a1", 2, "task-closed")]
    kept = memory.record(batch, AGENT)
    must(not kept.problem and kept.secrets == 2, f"it stopped the run, or didn't count what it left out: {kept}")
    must(not memory.record(batch, AGENT).problem, "the same batch was refused the second time")
    for field in ("title", "description", "body", "words", "key"):
        for before in ("mink ", "mink\n", "mink\t"):
            must(memory.propose(entry("d-1", **{field: f"{before}{key}"})).problem, f"it took a key in the {field}")
    logged = json.dumps({"output": f"mink\n{key}"})  # as a tool may have written it
    kept = memory.record([event("a3", 1, text=logged), event("a3", 2, "task-closed")], AGENT)
    must(not kept.problem and kept.secrets == 1, f"it missed a key in JSON within a text: {kept}")
    closed = [event("a2", 1, "task-closed")]
    must(memory.record([event(key, 1, "task-closed")], AGENT).problem, "it took a key as the name of a run")
    must(memory.record(closed, replace(AGENT, name=key)).problem, "it took a key as the name of an author")
    propose(memory, entry("d-2"))
    must(memory.settle("d-2", "confirmed", f"human:{key}", at=AT).problem, "it took a key as the name of a person")
    left = (memory.recall(f"mink {key}", 1000, HERE), memory.explain("a1", HERE), memory.get(f"mink {key}", HERE))
    must(set(recalled(memory, "mink")) == {"a1", "a3"} and key not in repr(left), f"the key is still there: {left}")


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
def nobody_has_confirmed_what_is_new(make: Make) -> None:
    """If more happens in a run that somebody confirmed, it is assumed again.  One that was disputed stays disputed."""
    memory = make(None)
    for status in ("confirmed", "disputed"):
        run = f"run-{status}"
        [id] = memory.record([event(run, 1), event(run, 2, "task-closed")], AGENT).ids
        must(not memory.settle(id, status, PERSON, at=LATER).problem, f"a person could not make it {status}")
        memory.record([event(run, 2, "task-closed")], AGENT)
        must(_status(memory, id) == status, "a batch that was sent again changed it")
        memory.record([event(run, 3)], AGENT)
        now = _status(memory, id)
        must(now == ("assumed" if status == "confirmed" else status), f"it was {status}, and is {now} now")


@promise
def what_was_dropped_stays_as_it_was(make: Make) -> None:
    """Whatever comes later, the record says when memory stopped believing something, and who saw to that."""
    memory = make(None)
    propose(memory, entry("d-1"), entry("d-2"), entry("d-3", replaces=("d-1", "d-2")))
    memory.settle("d-1", "withdrawn", CHECK, at=AT)
    confirm(memory, "d-3", at=LATER)
    before = [memory.explain(id, HERE).entry for id in ("d-1", "d-2")]
    said = [each and (each.status, each.dropped_at, each.settled_by) for each in before]
    must(said == [("withdrawn", AT, CHECK), ("superseded", LATER, PERSON)], f"it doesn't say when or by whom: {said}")
    confirm(memory, "d-3", at=LAST)
    for id in ("d-1", "d-2"):
        for status in get_args(Settled):
            must(memory.settle(id, status, PERSON, at=LAST).problem, f"{id} could be made {status} again")
    must(before == [memory.explain(id, HERE).entry for id in ("d-1", "d-2")], "what was dropped has changed")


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
def consolidating_never_changes_an_episode(make: Make) -> None:
    """It comes to an end, and every episode is as it was."""
    memory = make(None)
    ids = memory.record([event("a1", 1, text="tapir"), event("a1", 2, "task-closed")], AGENT).ids
    before = memory.explain(ids[0], HERE).entry
    for _ in range(100):
        step = memory.consolidate()
        must(not step.problem, f"it failed: {step.problem}")
        if not step.ids:
            break
    else:
        raise Broken("it doesn't come to an end")
    must(memory.explain(ids[0], HERE).entry == before, "an episode changed")


@promise
def a_purge_leaves_nothing(make: Make) -> None:
    """What was purged, and all that cites it, is gone from every answer, and only the fact that it was there stays."""
    memory = make(None)
    propose(memory, entry("d-1", title="Gecko", body="secret", key="gecko"))
    cites = (Source(resource="/decisions/d-1.md#why", kind="model"),)
    propose(memory, entry("d-2", title="Gecko too", key="gecko", sources=cites))
    propose(memory, entry("d-3", title="Gecko as well", key="gecko", replaces=("d-1",)))
    for by in (AGENT.name, CHECK):
        must(memory.purge(["d-1"], by).problem, f"{by} could purge")
    must(memory.explain("d-1", HERE).entry, "a refused purge deleted it")
    must(set(memory.purge(["d-1"], PERSON).ids) == {"d-1", "d-2"}, "it didn't name all that went")
    must(recalled(memory, "gecko secret") == ["d-3"], "it is still recalled")
    must([each.id for each in memory.get("gecko", HERE).entries] == ["d-3"], "its key still finds it")
    must([each.id for each in memory.explain("d-3", HERE).history] == ["d-3"], "it is still in a history")
    must("d-1" not in repr(memory.explain("d-3", HERE)), "what was to replace it still names it")
    for id in ("d-1", "d-2"):
        left = memory.explain(id, HERE)
        must(left.removed and not left.entry and not left.history, f"this is left of {id}: {left}")
        must(memory.propose(entry(id)).problem, "a purged id was used again")


@promise
def a_purge_takes_no_decision_along_unasked(make: Make) -> None:
    """If a person confirmed something that would go too, nothing is deleted until it is named."""
    memory = make(None)
    run = memory.record([event("a1", 1, text="ibis"), event("a1", 2, "task-closed")], AGENT).ids[0]
    propose(memory, entry("d-1", sources=(Source(resource=f"/episodes/{run}.jsonl#1", kind="person"),)))
    confirm(memory, "d-1")
    refused = memory.purge([run], PERSON)
    must("d-1" in refused.problem and not refused.ids, f"it didn't name the decision: {refused}")
    must(memory.explain(run, HERE).entry and memory.explain("d-1", HERE).entry, "it deleted something all the same")
    must(set(memory.purge([run, "d-1"], PERSON).ids) == {run, "d-1"}, "it didn't delete them once both were named")
    must(memory.record([event("a1", 1, text="ibis"), event("a1", 2, "task-closed")], AGENT).problem, "it came back")


@promise
def an_unlisted_vendor_gets_nothing(make: Make) -> None:
    """A vendor that is not on the project's list gets nothing from any call, and nobody hosted does without a list."""
    for vendors, vendor in ((None, ALLOWED), ((), ALLOWED), ((ALLOWED,), "Other Labs"), ((ALLOWED,), "")):
        memory = make(vendors)
        propose(memory, entry("d-1", title="Heron", key="heron"))
        propose(memory, entry("r-1", type="Rule", rule=Rule(answer="deny", tool="shell")))
        confirm(memory, "r-1")
        reader = Reader(vendor=vendor)
        recall, get = memory.recall("heron", 1000, reader), memory.get("heron", reader)
        explain, check = memory.explain("d-1", reader), memory.preflight(Action(tool="shell"), reader)
        standing = memory.standing(1000, reader)
        must(not recall.items and not recall.left_out and not get.entries, f"{vendor} got entries")
        must(standing.problem and not standing.items and not standing.left_out, f"{vendor} got entries")
        must(not explain.entry and not explain.history and not check.rules, f"{vendor} got entries")
        must(check.answer == "not checked", f"{vendor} was told {check.answer}")
        must(all(answer.problem for answer in (recall, get, explain, check)), f"{vendor} was not told why")
        must(recalled(memory, "heron") == ["d-1"], "a reader on this machine got nothing")
    must(recalled(memory, "heron", Reader(vendor=ALLOWED.upper())) == ["d-1"], "a listed vendor got nothing")


@promise
def local_only_stays_here(make: Make) -> None:
    """A hosted model gets nothing that is marked local only or cites it, and learns only that there is something."""
    memory = make((ALLOWED,))
    must(not memory.recall("lynx", 1000, HOSTED).partial, "it hides something in an empty store")
    propose(memory, entry("d-1", title="Lynx", key="lynx", local_only=True))
    propose(memory, entry("d-2", title="Lynx two", key="lynx", replaces=("d-1",)))
    propose(memory, entry("r-1", type="Rule", local_only=True, rule=Rule(answer="deny", tool="shell")))
    cites = (Source(resource="/decisions/d-1.md", kind="model"),)
    propose(memory, entry("d-3", title="Lynx three", key="lynx", sources=cites))
    cites_that = (Source(resource="/decisions/d-3.md", kind="model"),)
    propose(memory, entry("d-4", title="Lynx four", key="lynx", sources=cites_that))
    confirm(memory, "r-1")
    memory.record([event("a1", 1, text="lynx")], AGENT, local_only=True)
    memory.record([event("a1", 2, "task-closed")], AGENT)
    batch = [event("a2", 1, text="lynx"), event("a2", 2, "task-closed")]
    memory.record(batch, AGENT)
    memory.record(batch, AGENT, local_only=True)
    recall, get = memory.recall("lynx", 1000, HOSTED), memory.get("lynx", HOSTED)
    must([item.entry.id for item in recall.items] == ["d-2"] and not recall.left_out, f"it recalled {recall}")
    must([each.id for each in get.entries] == ["d-2"], f"it got {get}")
    must("d-1" not in repr((recall, get, memory.explain("d-2", HOSTED))), "the id of a hidden entry is shown")
    no, none = (memory.explain(id, HOSTED) for id in ("d-1", "d-0"))
    must(no == none and not no.entry, f"it tells a hidden entry from none: {no} and {none}")
    must([each.id for each in memory.explain("d-2", HOSTED).history] == ["d-2"], "it is in a history")
    confirm(memory, "d-3")
    standing = memory.standing(1000, HOSTED)
    must(not standing.items and not standing.left_out, f"it stands on what is hidden: {standing}")
    check = memory.preflight(Action(tool="shell"), HOSTED)
    must(check.answer == "deny" and not check.rules, f"a hidden rule has to count without being shown: {check}")
    other = memory.recall("nothing like it", 1000, HOSTED)
    answers = (recall, standing, get, check, other, no, none, memory.explain("d-2", HOSTED))
    must(all(answer.partial for answer in answers), "it doesn't say that it hides something")
    must(len(recalled(memory, "lynx")) == 6, "a reader on this machine doesn't get everything")
    must(memory.purge(["d-1", "d-3", "d-4"], PERSON).ids, "it could not purge them")
    must(memory.explain("d-1", HERE).removed, "it doesn't tell a reader on this machine that it was purged")
    must(memory.explain("d-1", HOSTED) == memory.explain("d-0", HOSTED), "it tells what was purged from none")


@promise
def the_order_tells_nothing_about_what_is_hidden(make: Make) -> None:
    """What a hosted model may not see changes nothing in what it gets.  Otherwise it could ask for a word, and learn
    from the order of the answer, or from what is left out, whether a hidden entry holds it, or how long that is."""
    memory = make((ALLOWED,))
    propose(memory, *(entry(f"d-{n}", title=title) for n, title in enumerate(("Ibex", "Yak", "Ibex " * 40))))
    propose(memory, entry("d-3", title="Yak", written_at=LATER))
    propose(
        memory, *(entry(f"d-{n}", title="Gnu") for n in range(4, 7)), entry("d-7", title="Otter", body="It ran. " * 30)
    )
    before = {}
    for question in (
        "ibex yak",
        "gnu otter",
    ):  # in the second one, it depends on the length of the others what is first
        whole = memory.recall(question, 10_000, HOSTED)
        for budget in range(0, 2 * sum(item.size for item in whole.items), 40):
            before[question, budget] = memory.recall(question, budget, HOSTED)
    text = "yak " * 500
    propose(memory, *(entry(f"h-{n}", title="Ibex yak", body=text, local_only=True) for n in range(5)))
    cites = (Source(resource="/decisions/h-1.md", kind="model"),)
    propose(memory, *(entry(f"i-{n}", title="Yak", body=text, sources=cites, written_at=LAST) for n in range(25)))
    memory.record([event("a1", n, text="yak") for n in range(1, 30)] + [event("a1", 30, "task-closed")], AGENT)
    memory.record([event("a1", 31, text="yak")], AGENT, local_only=True)
    for (question, budget), seen in before.items():
        now = memory.recall(question, budget, HOSTED)
        must(replace(now, partial=False) == seen, f"for {question} in {budget} tokens, it was {seen}, and is {now}")


@promise
def the_scratchpad_ends_with_the_session(make: Make) -> None:
    """A value is seen by its own session alone, until its time is over or the session ends."""
    memory = make(None)
    pad = memory.scratchpad
    kept = pad.set("one", "guess", "marmot", seconds=60), pad.set("one", "old", "marmot", seconds=0)
    must(not any(answer.problem for answer in kept), f"it could not keep a value: {kept}")
    must(pad.get("one", "guess").value == "marmot", "the value is gone")
    must(pad.get("one", "old") == Noted(), "a value outlived its time")
    must(pad.get("two", "guess") == Noted(), "another session saw it")
    must(not recalled(memory, "marmot"), "a working value was recalled")
    must(not pad.clear("one").problem, "the session could not be ended")
    must(pad.get("one", "guess") == Noted(), "a value outlived its session")


def _status(memory: Memory, id: str) -> str:
    found = memory.explain(id, HERE).entry
    return found.status if found else "gone"
