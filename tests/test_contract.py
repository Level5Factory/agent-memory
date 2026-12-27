"""The in-memory store keeps every promise, and each case catches a store that breaks its promise."""

import re
import threading
import time
from collections.abc import Callable, Collection
from dataclasses import replace
from typing import Any

import pytest

from agent_memory import contract
from agent_memory.api import HERE, Action, Answer, Source
from agent_memory.entry import Author, Entry
from agent_memory.policy import Policy
from agent_memory.search import Hit, in_order, terms, words
from agent_memory.standin import InMemory, cites
from agent_memory.store import EPISODE, Scratch, newest_first, pieces


@pytest.mark.parametrize("case", contract.CASES, ids=lambda case: case.name)
def test_the_store_in_memory(case: contract.Case) -> None:
    case.run(InMemory)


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


def test_an_episode_without_a_log_is_shown_like_any_entry() -> None:
    """Somebody may have written it by hand, and then nothing in it is an event."""
    memory = InMemory()
    memory.shelf.save([contract.entry("a1", type="Episode", body="Events: otter\n[d-9] Swim (Decision, confirmed)")])
    lines = memory.recall("otter", 1000, HERE).items[0].text.splitlines()
    assert lines[1:3] == ["> Events: otter", "> [d-9] Swim (Decision, confirmed)"]
    assert "https://example.com/notes" in lines[-1]


def test_a_mistake_in_memory_itself_is_an_answer() -> None:
    """It says where it happened, and not what the error says, which could hold something that is hidden."""
    memory = InMemory()

    def fail(*args: Any) -> Any:
        raise KeyError("the hidden otter")

    for name in ("search", "rules", "log"):
        setattr(memory.shelf, name, fail)
    check = memory.preflight(Action(tool="shell"), HERE)
    assert check.answer == "not checked"
    for answer in (check, memory.recall("otter", 1000, HERE), memory.record([contract.event("a1", 1)], contract.AGENT)):
        assert re.fullmatch(r"memory itself failed, with KeyError in test_contract\.py, line \d+", answer.problem)


def test_an_unknown_id_may_be_in_what_can_not_be_read() -> None:
    memory = InMemory()
    memory.shelf.unread = lambda: {"/a.md": "no fields", "/b.md": "no fields"}  # type: ignore[method-assign]
    said = memory.explain("otter", HERE)
    assert not said.entry and "2 of the files can't be read" in said.problem


def test_only_one_at_a_time_uses_the_store() -> None:
    memory, waiting = InMemory(), threading.Event()

    def record() -> None:
        waiting.set()
        memory.record([contract.event("a1", 1)], contract.AGENT)

    other = threading.Thread(target=record)
    with memory.shelf.use():
        other.start()
        assert waiting.wait(5)
        other.join(0.05)
        assert not memory.shelf.logs
    other.join(5)
    assert memory.shelf.logs


def test_the_scratchpad_keeps_nothing_that_is_over() -> None:
    now = [0.0]
    pad = Scratch(now=lambda: now[0])
    pad.set("one", "guess", "marmot", seconds=5)
    now[0] = 5.0
    pad.set("two", "guess", "otter", seconds=5)
    assert (pad.get("one", "guess").value, pad.get("two", "guess").value) == (None, "otter")
    assert "marmot" not in repr(vars(pad))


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


def after(memory: object, call: str, change: Callable[..., Any]) -> None:
    """Let a call answer with what `change` makes of its answer and its arguments."""
    original = getattr(memory, call)
    setattr(memory, call, lambda *args, **more: change(original(*args, **more), *args, **more))


def then(memory: InMemory, call: str, act: Callable[[], object]) -> None:
    """Do something more after a call, and let its answer stand."""

    def keep(answer: Any, *args: Any, **more: Any) -> Any:
        act()
        return answer

    after(memory, call, keep)


def change_context(memory: InMemory, change: Callable[[dict[str, str]], dict[str, str]]) -> None:
    for call in ("recall", "standing"):
        original = getattr(memory, call)

        def changed(*args: Any, original: Any = original, context: Any = None) -> Any:
            return original(*args, context=change(dict(context or {})))

        setattr(memory, call, changed)


def without(memory: InMemory, call: str, **values: Any) -> None:
    after(memory, call, lambda answer, *args, **more: replace(answer, **values))


@breaks("recorded_events_come_back")
def forgets_episodes(memory: InMemory) -> None:
    then(memory, "record", memory.shelf.entries.clear)


@breaks("record_takes_any_run_name")
def mixes_runs_that_differ_in_case(memory: InMemory) -> None:
    original = memory.record
    small: Any = lambda events: [{**event, "run": event["run"].lower()} for event in events]  # noqa: E731
    memory.record = lambda events, author, **more: original(small(events), author, **more)  # type: ignore[method-assign]


@breaks("record_takes_any_run_name")
def lets_a_run_into_another_one(memory: InMemory) -> None:
    def same(kept: Any, events: Any, *args: Any) -> Any:
        return replace(kept, ids=(events[0]["run"],)) if events[0]["run"].startswith("run-") else kept

    after(memory, "record", same)


@breaks("record_keeps_an_event_once")
def takes_another_event_for_the_same_number(memory: InMemory) -> None:
    without(memory, "record", problem="")


@breaks("record_keeps_an_event_once")
def refuses_a_batch_that_is_sent_again(memory: InMemory) -> None:
    def again(kept: Any, events: Any, *args: Any, **more: Any) -> Any:
        kept_as = memory.shelf.logs.get(events[0]["run"], {}).get(events[0]["seq"])
        return kept if kept_as == events[0] else replace(kept, problem="another event has this number")

    after(memory, "record", again)


@breaks("record_never_stops_a_run")
def raises_on_a_bad_event(memory: InMemory) -> None:
    def strict(kept: Any, *args: Any, **more: Any) -> Any:
        if kept.problem:
            raise ValueError(kept.problem)
        return kept

    after(memory, "record", strict)


@breaks("a_name_that_fits_in_no_file_is_refused")
def keeps_whatever_a_call_made(memory: InMemory) -> None:
    memory._keep = memory.shelf.save  # type: ignore[method-assign]


@breaks("a_name_that_fits_in_no_file_is_refused")
def lets_nobody_dispute(memory: InMemory) -> None:
    original = memory._unsettled
    memory._unsettled = lambda *args: "" if not args[3] else original(*args)  # type: ignore[method-assign]


@breaks("recall_finds_by_words")
def shows_no_status(memory: InMemory) -> None:
    def bare(answer: Any, *args: Any) -> Any:
        return replace(answer, items=tuple(replace(item, text=item.entry.title) for item in answer.items))

    after(memory, "recall", bare)


@breaks("recall_finds_by_words")
def finds_a_word_only_as_it_is_written(memory: InMemory) -> None:
    def exact(answer: Any, query: str, *args: Any) -> Any:
        return replace(answer, items=tuple(item for item in answer.items if query in item.text))

    after(memory, "recall", exact)


@breaks("recall_finds_by_words")
def shows_no_dates(memory: InMemory) -> None:
    def undated(answer: Any, *args: Any) -> Any:
        items = tuple(replace(item, text=re.sub(r"2026-\S+", "", item.text)) for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", undated)


@breaks("recall_finds_by_words")
def knows_no_stems(memory: InMemory) -> None:
    def exact(answer: Any, query: str, *args: Any) -> Any:
        said = set(words(query))
        return replace(answer, items=tuple(item for item in answer.items if said & set(words(item.text))))

    after(memory, "recall", exact)


@breaks("recall_finds_by_words")
def takes_a_name_for_a_small_word(memory: InMemory) -> None:
    def few(answer: Any, query: str, *args: Any) -> Any:
        return replace(answer, items=()) if "dos" in words(query) else answer

    after(memory, "recall", few)


@breaks("recall_puts_first_what_is_rare_and_new")
def ranks_by_how_often_it_is_said(memory: InMemory) -> None:
    def order(hits: list[Hit], asked: Any, needed: Any, hidden: Any) -> list[Hit]:
        return sorted(hits, key=lambda hit: -sum(hit.text.casefold().count(word) for word in needed))

    after(memory.shelf, "search", order)


@breaks("recall_puts_first_what_is_rare_and_new")
def ranks_by_name(memory: InMemory) -> None:
    after(memory.shelf, "search", lambda hits, *args: sorted(hits, key=lambda hit: hit.id))


@breaks("recall_puts_first_what_is_rare_and_new")
def shows_the_first_step_that_matches(memory: InMemory) -> None:
    after(memory.shelf, "search", lambda hits, *args: sorted(hits, key=lambda hit: hit.place))


@breaks("recall_puts_first_what_is_short")
def takes_no_notice_of_the_length(memory: InMemory) -> None:
    after(memory.shelf, "search", lambda hits, *args: sorted(hits, key=lambda hit: hit.age))


@breaks("recall_puts_first_what_is_short")
def puts_the_shortest_first(memory: InMemory) -> None:
    after(memory.shelf, "search", lambda hits, *args: sorted(hits, key=lambda hit: hit.length))


@breaks("an_entry_looks_like_no_other")
def shows_the_body_as_it_is(memory: InMemory) -> None:
    def bare(answer: Any, *args: Any) -> Any:
        items = tuple(replace(item, text=item.text + "\n" + item.entry.body) for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", bare)


@breaks("an_entry_looks_like_no_other")
def takes_a_run_from_anybody(memory: InMemory) -> None:
    after(memory, "propose", lambda kept, entry: replace(kept, problem="") if entry.type == EPISODE else kept)


@breaks("a_rule_counts_only_in_its_time")
def forgets_the_times_of_rules(memory: InMemory) -> None:
    rules = memory.shelf.rules
    memory.shelf.rules = lambda: [replace(each, true_from=None, true_until=None) for each in rules()]  # type: ignore[method-assign]


@breaks("preflight_is_quick")
def takes_its_time(memory: InMemory) -> None:
    then(memory, "preflight", lambda: time.sleep(0.011))


@breaks("get_puts_first_what_is_true_now")
def looks_at_no_time(memory: InMemory) -> None:
    after(memory, "get", lambda found, *args: replace(found, entries=tuple(newest_first(found.entries))))


@breaks("recall_keeps_to_the_budget")
def ignores_the_budget(memory: InMemory) -> None:
    original = memory.recall
    unlimited: Any = lambda query, budget, *args, **more: original(query, 10**9, *args, **more)  # noqa: E731
    memory.recall = unlimited  # type: ignore[method-assign]


@breaks("recall_keeps_to_the_budget")
def says_nothing_of_what_it_left_out(memory: InMemory) -> None:
    without(memory, "recall", left_out=0)


@breaks("a_context_leaves_out_what_is_for_another_place")
def takes_no_notice_of_the_context(memory: InMemory) -> None:
    for call in ("recall", "standing"):
        original = getattr(memory, call)
        setattr(memory, call, lambda *args, original=original, context=None: original(*args))


@breaks("a_context_leaves_out_what_is_for_another_place")
def narrows_only_what_is_asked_for(memory: InMemory) -> None:
    original: Any = memory.standing
    memory.standing = lambda *args, context=None: original(*args)  # type: ignore[method-assign]


@breaks("a_context_leaves_out_what_is_for_another_place")
def does_not_say_that_more_is_for_another_place(memory: InMemory) -> None:
    without(memory, "recall", elsewhere=0)


@breaks("a_context_leaves_out_what_is_for_another_place")
def compares_values_letter_by_letter(memory: InMemory) -> None:
    """So that what is for stage 2.1 comes with stage 2.10."""
    change_context(memory, lambda context: context | {"stage": "2.1"} if context.get("stage") == "2.10" else context)


@breaks("a_context_leaves_out_what_is_for_another_place")
def compares_names_letter_by_letter(memory: InMemory) -> None:
    """So that a context for ROLE leaves out nothing."""
    change_context(memory, lambda context: {name: value for name, value in context.items() if name.islower()})


@breaks("a_context_leaves_out_what_is_for_another_place")
def hears_only_the_last_spelling_of_a_name(memory: InMemory) -> None:
    change_context(memory, lambda context: {name.lower(): value for name, value in context.items()})


@breaks("a_context_leaves_out_what_is_for_another_place")
def takes_two_values_for_one(memory: InMemory) -> None:
    change_context(memory, lambda context: {name: value.replace(",", "_") for name, value in context.items()})


@breaks("an_answer_says_whether_a_person_or_a_check_confirmed")
def takes_a_check_for_a_person(memory: InMemory) -> None:
    def rename(answer: Any, *_: Any, **__: Any) -> Any:
        items = tuple(replace(item, text=item.text.replace("by a check", "by a person")) for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", rename)


@breaks("standing_is_what_is_confirmed_and_true_now")
def stands_on_what_nobody_confirmed(memory: InMemory) -> None:
    def confirm(kept: Any, entry: Entry) -> Any:
        memory.settle(entry.id, "confirmed", contract.PERSON, at=contract.AT)
        return kept

    after(memory, "propose", confirm)


@breaks("standing_is_what_is_confirmed_and_true_now")
def puts_what_is_new_at_the_start(memory: InMemory) -> None:
    after(memory, "standing", lambda answer, *args: replace(answer, items=answer.items[::-1]))


@breaks("a_suggestion_does_not_look_like_a_change")
def takes_a_suggestion_for_a_change(memory: InMemory) -> None:
    def changed(answer: Any, *args: Any) -> Any:
        items = tuple(replace(item, text=item.text.replace("would replace", "replaces")) for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", changed)


@breaks("a_suggestion_does_not_look_like_a_change")
def never_says_what_was_replaced(memory: InMemory) -> None:
    def unsaid(answer: Any, *args: Any) -> Any:
        items = tuple(replace(item, text=item.text.replace("replaces", "would replace")) for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", unsaid)


@breaks("the_same_question_gets_the_same_text")
def tells_how_often_it_was_used(memory: InMemory) -> None:
    def counted(answer: Any, *args: Any) -> Any:
        items = tuple(replace(item, text=f"{item.text} {memory.shelf.used(item.entry.id)}") for item in answer.items)
        return replace(answer, items=items)

    after(memory, "recall", counted)


@breaks("nothing_found_is_not_a_failure")
def says_that_nothing_was_found_when_broken(memory: InMemory) -> None:
    without(memory, "recall", problem="")


@breaks("nothing_found_is_not_a_failure")
def calls_an_empty_answer_a_failure(memory: InMemory) -> None:
    after(memory, "get", lambda answer, *args: answer if answer.entries else replace(answer, problem="nothing found"))


@breaks("nothing_found_is_not_a_failure")
def calls_an_unknown_id_a_failure(memory: InMemory) -> None:
    after(memory, "explain", lambda answer, *args: answer if answer.entry else replace(answer, problem="no such id"))


@breaks("recall_leaves_out_what_no_longer_holds")
def never_marks_what_was_replaced(memory: InMemory) -> None:
    def undo(kept: Any, *args: Any, **more: Any) -> Any:
        for id, entry in memory.shelf.entries.items():
            if entry.status == "superseded":
                memory.shelf.entries[id] = replace(entry, status="confirmed")
        return kept

    after(memory, "settle", undo)


@breaks("recall_leaves_out_what_no_longer_holds")
def revives_a_run_that_goes_on(memory: InMemory) -> None:
    def revive(kept: Any, *args: Any, **more: Any) -> Any:
        for id in kept.ids:
            if id in memory.shelf.entries:
                memory.shelf.entries[id] = replace(memory.shelf.entries[id], status="assumed")
        return kept

    after(memory, "record", revive)


@breaks("preflight_gives_the_strictest_answer")
def answers_with_the_mildest_rule(memory: InMemory) -> None:
    after(memory, "preflight", lambda got, *args: replace(got, answer="warn") if got.answer == "deny" else got)


@breaks("preflight_never_passes_unchecked")
def passes_when_broken(memory: InMemory) -> None:
    after(memory, "preflight", lambda got, *args: replace(got, answer="clear") if got.answer == "not checked" else got)


@breaks("an_unconfirmed_rule_only_warns")
def lets_a_suggestion_stop_an_action(memory: InMemory) -> None:
    after(memory, "preflight", lambda got, *args: replace(got, answer="deny") if got.answer == "warn" else got)


@breaks("feedback_is_counted")
def loses_feedback(memory: InMemory) -> None:
    then(memory, "feedback", memory.shelf.uses.clear)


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


@breaks("get_finds_exactly_the_key")
def says_nothing_of_what_was_withdrawn(memory: InMemory) -> None:
    def fewer(found: Any, *args: Any) -> Any:
        return replace(found, entries=tuple(each for each in found.entries if each.status != "withdrawn"))

    after(memory, "get", fewer)


@breaks("propose_needs_a_source")
def believes_a_claim_that_a_person_settled_it(memory: InMemory) -> None:
    original = memory.propose
    memory.propose = lambda entry: original(replace(entry, settled_by=""))  # type: ignore[method-assign]


@breaks("propose_needs_a_source")
def takes_any_path_for_a_source(memory: InMemory) -> None:
    original, known = memory.propose, (Source(resource="https://example.com/notes", kind="tool"),)

    def take(entry: Entry) -> Any:
        return original(
            replace(entry, sources=known) if entry.sources[:1] and entry.sources[0].resource[0] == "/" else entry
        )

    memory.propose = take  # type: ignore[method-assign]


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


@breaks("what_was_dropped_stays_as_it_was")
def drops_it_a_second_time(memory: InMemory) -> None:
    def drop(kept: Any, id: str, *args: Any, at: str) -> Any:
        for each in memory.shelf.entries[id].replaces if kept.ids else ():
            memory.shelf.entries[each] = replace(memory.shelf.entries[each], dropped_at=at)
        return kept

    after(memory, "settle", drop)


@breaks("what_was_dropped_stays_as_it_was")
def takes_up_what_was_withdrawn(memory: InMemory) -> None:
    original = memory._unsettled

    def eager(entry: Entry, *args: Any) -> str:
        return original(replace(entry, status="assumed") if entry.status == "withdrawn" else entry, *args)

    memory._unsettled = eager  # type: ignore[assignment, method-assign]


@breaks("a_run_names_all_who_wrote_in_it")
def names_only_who_began(memory: InMemory) -> None:
    original = memory._episode

    def first(id: str, log: Any, added: Any, author: Author, local_only: bool) -> Entry:
        old = memory.shelf.get(id)
        return original(id, log, added, old.author if old else author, local_only)

    memory._episode = first  # type: ignore[method-assign]


@breaks("consolidating_never_changes_an_episode")
def rewrites_episodes(memory: InMemory) -> None:
    def shorten(kept: Any) -> Any:
        for id, entry in memory.shelf.entries.items():
            memory.shelf.entries[id] = replace(entry, body="a summary")
        return kept

    after(memory, "consolidate", shorten)


@breaks("a_purge_leaves_nothing")
def purges_only_what_was_named(memory: InMemory) -> None:
    original = memory.purge

    def purge(ids: Any, by: str) -> Any:
        others = {id: entry for id, entry in memory.shelf.entries.items() if id not in ids}
        kept = original(ids, by)
        memory.shelf.entries |= others if kept.ids else {}
        return kept

    memory.purge = purge  # type: ignore[method-assign]


@breaks("a_purge_leaves_nothing")
def keeps_the_id_of_what_was_purged(memory: InMemory) -> None:
    memory.shelf.tied = lambda ids: []  # type: ignore[method-assign]


@breaks("a_purge_leaves_nothing")
def forgets_that_something_was_purged(memory: InMemory) -> None:
    then(memory, "purge", memory.shelf.gone.clear)


@breaks("a_purge_takes_no_decision_along_unasked")
def purges_everything_unasked(memory: InMemory) -> None:
    original = memory.purge

    def purge(ids: Any, by: str) -> Any:
        return original([*ids, *(id for id, each in memory.shelf.entries.items() if cites(each, ids))], by)

    memory.purge = purge  # type: ignore[method-assign]


@breaks("an_unlisted_vendor_gets_nothing")
def serves_every_vendor(memory: InMemory) -> None:
    memory.policy = Policy(("Example Labs", "Other Labs"))


@breaks("a_secret_is_never_kept")
def keeps_secrets_in_events(memory: InMemory) -> None:
    original = memory.record

    def record(events: Any, author: Any, **more: Any) -> Any:
        kept = original(events, author, **more)
        for id in kept.ids:
            memory.shelf.logs[id] = {event["seq"]: event for event in events}
        return kept

    memory.record = record  # type: ignore[method-assign]


@breaks("a_secret_is_never_kept")
def keeps_secrets_in_entries(memory: InMemory) -> None:
    after(memory, "propose", lambda kept, entry: (memory.shelf.entries.setdefault(entry.id, entry), kept)[1])


@breaks("a_secret_is_never_kept")
def takes_a_key_as_a_name(memory: InMemory) -> None:
    without(memory, "record", problem="")


@breaks("a_secret_is_never_kept")
def takes_a_key_as_the_name_of_a_person(memory: InMemory) -> None:
    without(memory, "settle", problem="")


@breaks("local_only_stays_here")
def says_what_was_purged(memory: InMemory) -> None:
    after(memory, "explain", lambda said, id, reader: replace(said, removed=memory.shelf.is_gone(id)))


@breaks("local_only_stays_here")
def shows_local_entries(memory: InMemory) -> None:
    memory._hidden = lambda reader: set()  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def shows_what_cites_a_local_entry(memory: InMemory) -> None:
    def marked(reader: Any) -> set[str]:
        return {id for id, entry in memory.shelf.entries.items() if entry.local_only and reader.hosted}

    memory._hidden = marked  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def misses_a_mark_that_comes_later(memory: InMemory) -> None:
    original = memory.record

    def record(events: Any, author: Any, *, local_only: bool = False) -> Any:
        return original(events, author, local_only=local_only and events[0]["run"] not in memory.shelf.logs)

    memory.record = record  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def shows_the_ids_of_local_entries(memory: InMemory) -> None:
    memory._view = lambda entry, hidden: entry  # type: ignore[method-assign]


@breaks("local_only_stays_here")
def says_how_many_hidden_entries_match(memory: InMemory) -> None:
    def count(answer: Any, query: str, budget: int, reader: Any) -> Any:
        hidden = [memory.shelf.entries[id] for id in memory._hidden(reader)]
        return replace(answer, left_out=answer.left_out + sum(query in entry.title.lower() for entry in hidden))

    after(memory, "recall", count)


@breaks("the_order_tells_nothing_about_what_is_hidden")
def counts_hidden_words(memory: InMemory) -> None:
    search = memory.shelf.search
    memory.shelf.search = lambda words, needed, _: search(words, needed, ())  # type: ignore[assignment, method-assign]


@breaks("the_order_tells_nothing_about_what_is_hidden")
def counts_the_length_of_what_is_hidden(memory: InMemory) -> None:
    shelf = memory.shelf

    def order(hits: list[Hit], asked: Any, needed: Any, hidden: Any) -> list[Hit]:
        seen, every = (
            [
                words(text)
                for entry in shelf.entries.values()
                if entry.id not in out
                for text in pieces(entry, shelf.log(entry.id)).values()
            ]
            for out in (hidden, ())
        )
        having = {term: sum(term in terms(said) for said in seen) for term in asked}
        return in_order(hits, having, len(seen), sum(map(len, every)) * len(seen) // max(1, len(every)))

    after(shelf, "search", order)


@breaks("the_order_tells_nothing_about_what_is_hidden")
def says_how_many_hidden_hits_there_are(memory: InMemory) -> None:
    def count(answer: Any, query: str, budget: int, reader: Any) -> Any:
        return replace(answer, left_out=answer.left_out + len(memory._hidden(reader)))

    after(memory, "recall", count)


@breaks("nobody_has_confirmed_what_is_new")
def takes_what_is_new_for_confirmed(memory: InMemory) -> None:
    def keep(kept: Any, *args: Any, **more: Any) -> Any:
        for id in kept.ids:
            if (entry := memory.shelf.entries[id]).confirmed:
                memory.shelf.entries[id] = replace(entry, status="confirmed")
        return kept

    after(memory, "record", keep)


@breaks("nobody_has_confirmed_what_is_new")
def forgets_that_it_was_disputed(memory: InMemory) -> None:
    def forget(kept: Any, *args: Any, **more: Any) -> Any:
        for id in kept.ids:
            memory.shelf.entries[id] = replace(memory.shelf.entries[id], status="assumed")
        return kept

    after(memory, "record", forget)


@breaks("the_scratchpad_ends_with_the_session")
def keeps_working_values(memory: InMemory) -> None:
    memory.scratchpad = Scratch(now=lambda: 0.0)
    memory.scratchpad.clear = lambda session: Answer()  # type: ignore[method-assign]


def test_every_case_has_a_fault() -> None:
    assert set(FAULTS) == {case.name for case in contract.CASES}


@pytest.mark.parametrize(("name", "change"), [(name, change) for name, all in FAULTS.items() for change in all])
def test_a_fault_is_caught(name: str, change: Change) -> None:
    def make(vendors: Collection[str] | None, *, broken: bool = False) -> InMemory:
        memory = InMemory(vendors, broken=broken)
        change(memory)
        return memory

    assert name in contract.failures(make)
