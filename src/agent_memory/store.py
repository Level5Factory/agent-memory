"""What may happen to entries, and what a reader gets to see.  Every store is this one, on a shelf of its own.

A shelf only keeps and finds things.  All rules are here, so that they are written once.
"""

import contextlib
import functools
import hashlib
import json
import re
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Concatenate, ParamSpec, Protocol, TypeVar, get_args

from agent_memory import __version__, files, scan
from agent_memory.api import (
    Action,
    Answer,
    Author,
    Confirmation,
    Context,
    Entry,
    Event,
    Explained,
    Found,
    Item,
    Kept,
    Noted,
    Outcome,
    Preflight,
    Reader,
    Recalled,
    Settled,
    Source,
    Use,
    size,
)
from agent_memory.entry import CHECK, fits, is_id, is_true, missing, overlap, problems, texts, weight
from agent_memory.files import cited, successor
from agent_memory.okf import moment
from agent_memory.policy import PARTS, Policy, part_of
from agent_memory.search import Hit, asked

HOLDS = ("confirmed", "assumed", "disputed")
STRICTEST = ("deny", "ask", "warn")
CLOSED = "task-closed"
EPISODE = "Episode"
LONG = 600  # letters of an event that are shown in one piece
ENOUGH = 20  # entries in a row that don't fit, before the search for smaller ones ends
SOME = 3  # pieces of one entry in a row that don't fit, before the rest of them is passed over
DEEP = 100  # how far the data of an event may nest; what is deeper could break whoever reads it
MOST = 2**53  # the number of an event; many programs read no larger one exactly
DAY = len("2026-12-22")
WHOLE = 0  # the place of an entry that is one piece; the events of an episode start at 1
_RUN = re.compile(r"[A-Za-z0-9._-]{1,64}", re.ASCII)
_HASHED = re.compile(r"run-[0-9a-f]{20}")  # the id of an episode whose run can't be the name of a file
_KIND = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*", re.ASCII)
# What nobody sees, but a model reads: what controls a terminal, what can end a line, and what Unicode calls "default
# ignorable", such as signs without a width, and those that turn the direction of a text.  A single one stays if
# it is needed: a joiner between two letters or emoji, and the sign that makes an emoji of the one before it.
_IGNORED = (
    "\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f"
    "\ufeff\uffa0\ufff0-\ufff8\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff"
)
_SEEN = f"[^\x00-\x9f{_IGNORED}]"  # and not in ASCII, where nobody needs one of these
UNSEEN = re.compile(
    f"(?!(?:(?<={_SEEN})|(?<=\ufe0f))[\u200c\u200d]{_SEEN})(?!(?<={_SEEN})[\ufe0e\ufe0f])(?!(?<=[#*0-9])\ufe0f\u20e3)"
    f"[\x00-\x08\x0b-\x1f\x7f-\x9f{_IGNORED}]"
)

P = ParamSpec("P")
A = TypeVar("A", bound=Answer)
Gate = Callable[[Sequence[Entry], Mapping[str, Sequence[Event]]], str]


class Refused(Exception):
    """Why a call could not be done.

    `about` says more, such as the name of a file, or where the memory is.  No answer has it, because a name can say a
    lot: about an entry that a reader may not see, about a person, or about another project.
    """

    def __init__(self, why: str, about: str = "") -> None:
        super().__init__(f"{why}: {about}" if about else why)
        self.why, self.about = why, about


class Shelf(Protocol):
    """Where entries, and the logs of runs, are kept.  A method that can't do its work raises Refused."""

    def use(self) -> AbstractContextManager[None]:
        """Nobody else changes anything as long as this lasts.  Everything below happens within it."""

    def get(self, id: str) -> Entry | None: ...

    def log(self, id: str) -> Mapping[int, Event]:
        """The events of an episode by their number."""

    def is_gone(self, id: str) -> bool:
        """It was purged."""

    def ids(self) -> Collection[str]:
        """Of all entries, also of those that can't be read."""

    def with_key(self, key: str) -> Iterable[Entry]: ...

    def rules(self) -> Iterable[Entry]:
        """Every entry with a rule.  Refused if one of them can't be read."""

    def confirmed(self) -> Iterable[Entry]:
        """Every entry with this status, but for episodes."""

    def tied(self, ids: Collection[str]) -> Iterable[Entry]:
        """The entries that name one of these as what they replace, or as what replaced them."""

    def local_only(self) -> Collection[str]:
        """The ids of the entries that are marked local only, and of those that others name and nobody can read."""

    def citing(self, ids: Collection[str]) -> set[str]:
        """These ids, and those of all that cites one of them, directly or through others."""

    def search(self, terms: Collection[str], needed: Collection[str], hidden: Collection[str]) -> Iterable[Hit]:
        """The pieces that hold one of the terms in `needed`, by the order that `search.in_order` gives them.

        The entries with the ids in `hidden` count for nothing, also not for how rare a term or how long a text is, or
        the order would tell what they say.
        """

    def labels(self) -> Mapping[str, Mapping[str, str]]:
        """The labels of each entry that has some, by its id."""

    def save(
        self,
        entries: Iterable[Entry] = (),
        events: Mapping[str, Sequence[Event]] | None = None,
        gone: Collection[str] = (),
    ) -> None:
        """Keep these entries, add these events to their logs, and purge these ids.  All of it is done, or nothing."""

    def used(self, id: str) -> Use: ...

    def count(self, uses: Mapping[str, Use]) -> None:
        """Keep how often entries were used."""

    def fine(self, name: str) -> None:
        """Keep that a text without a secret has this name, until something is purged."""

    def is_fine(self, name: str) -> bool:
        """Whether a text with this name was found to be without a secret.  In doubt it was not."""

    def unread(self) -> Mapping[str, str]:
        """The files that can't be read, so that they are missing in every answer, and why."""


def call(failed: Callable[[str], A]) -> Callable[[Callable[Concatenate[Any, P], A]], Callable[Concatenate[Any, P], A]]:
    """A call has the shelf for itself, and answers with the problem if it is refused."""

    def wrap(act: Callable[Concatenate[Any, P], A]) -> Callable[Concatenate[Any, P], A]:
        @functools.wraps(act)
        def safe(self: Any, /, *args: P.args, **more: P.kwargs) -> A:
            try:
                with self.shelf.use():
                    return act(self, *args, **more)
            except Refused as error:
                return failed(error.why)
            except UnicodeEncodeError:
                return failed("half a character can't be looked up")
            except Exception as error:  # its text could hold what a reader may not see
                return failed(failure(error))

        return safe

    return wrap


def failure(error: Exception) -> str:
    """What failed and where, which says nothing about what is in memory."""
    last = traceback.extract_tb(error.__traceback__)[-1]
    return f"memory itself failed, with {type(error).__name__} in {Path(last.filename).name}, line {last.lineno}"


class Store:
    def __init__(self, shelf: Shelf, policy: Policy, gate: Gate | None = None) -> None:
        """The gate sees all that is about to be written, but for what a purge leaves, and says why it may not be."""
        self.shelf = shelf
        self.policy = policy
        self._gate = gate
        self.scratchpad = Scratch()

    @call(lambda problem: Kept(problem=problem))
    def record(self, events: Sequence[Event], author: Author, *, local_only: bool = False) -> Kept:
        self._need("runs")
        new: dict[str, dict[int, Event]] = {}
        logs: dict[str, Mapping[int, Event]] = {}
        secrets = 0
        for place, event in enumerate(events, 1):
            wrong = event_problem(event)
            if not wrong:
                _no_secret(event["run"], event["kind"], author.name, author.vendor, author.model)
                id, seq = episode_id(event["run"]), event["seq"]
                ours: Event = json.loads(json.dumps(event))  # a copy, whatever happens to theirs
                ours["data"], count = scan.cleaned(ours["data"])
                secrets += count
                if id not in logs:
                    logs[id] = self.shelf.log(id)
                before = logs[id].get(seq) or new.get(id, {}).get(seq)
                if before and before != ours:
                    wrong = f"run {event['run']} has another event with the number {seq}"
                elif self.shelf.is_gone(id):
                    wrong = f"run {event['run']} was purged"
                elif not logs[id] and self.shelf.get(id):
                    wrong = f"another entry has the id {id}"
                new.setdefault(id, {})[seq] = ours
            if wrong:
                raise Refused(f"event {place} of the batch: {wrong}")
        entries = [self._episode(id, logs[id], added, author, local_only) for id, added in new.items()]
        more = {id: [added[seq] for seq in sorted(added) if seq not in logs[id]] for id, added in new.items()}
        self._keep(entries, {id: added for id, added in more.items() if added})
        return Kept(ids=tuple(new), secrets=secrets)

    @call(lambda problem: Recalled(problem=problem))
    def recall(self, query: str, budget: int, reader: Reader, *, context: Context | None = None) -> Recalled:
        self._admit(reader)
        self._need(*PARTS)
        hidden = self._hidden(reader)
        found = self.shelf.search(*asked(query), hidden)
        away = {id for id, labels in self.shelf.labels().items() if not fits(labels, context)} if context else set()
        every = [hit for hit in found if hit.id not in hidden and self._is_on(hit.type)]
        hits = [hit for hit in every if hit.id not in away]
        entries: dict[str, Entry] = {}
        chosen: dict[str, dict[int, str]] = {}
        items: dict[str, Item] = {}
        left = budget
        misses = Counter[str]()  # since the last piece that did fit
        held = set[str]()
        for hit in hits:
            if len(misses) == ENOUGH:
                break
            if misses[hit.id] == SOME or hit.id in held:
                continue
            if hit.id not in entries:
                entries[hit.id] = self._entry(hit.id)
                if self._holds_a_secret(entries[hit.id]):
                    held.add(hit.id)
                    continue
                entries[hit.id] = self._view(entries[hit.id], hidden)
            if hit.place != WHOLE and self._holds_a_secret(hit.text):
                held.add(hit.id)
                continue
            pieces = chosen.get(hit.id, {}) | {hit.place: hit.text}
            text = shown(entries[hit.id], [pieces[place] for place in sorted(pieces) if place != WHOLE])
            need = size(text + "\n\n") - (items[hit.id].size if hit.id in items else 0)
            if need > left:
                misses[hit.id] += 1
                continue
            left -= need
            misses.clear()
            chosen[hit.id] = pieces
            items[hit.id] = Item(entry=entries[hit.id], text=text, size=size(text + "\n\n"))
        uses = {id: self.shelf.used(id) for id in items}
        self.shelf.count({id: replace(use, recalled=use.recalled + 1) for id, use in uses.items()})
        return Recalled(
            items=tuple(items.values()),
            left_out=len({hit.id for hit in hits} - held - items.keys()),
            elsewhere=len({hit.id for hit in every} & away),
            partial=bool(hidden),
            problem=self._missing(held),
        )

    @call(lambda problem: Recalled(problem=problem))
    def standing(self, budget: int, reader: Reader, *, context: Context | None = None) -> Recalled:
        self._admit(reader)
        self._need("decisions", "rules")
        hidden = self._hidden(reader)
        now = datetime.now(UTC)
        every = [
            self._view(entry, hidden)
            for entry in self.shelf.confirmed()
            if entry.id not in hidden and self._is_on(entry.type) and is_true(entry, now)
        ]
        entries = [entry for entry in every if fits(entry.labels, context or {})]
        entries.sort(key=lambda entry: (min(moment(each.at) for each in entry.confirmed), entry.id))
        items: list[Item] = []
        held = set[str]()
        for entry in reversed(entries):
            text = shown(entry, ())
            need = size(text + "\n\n")
            if need <= budget and self._holds_a_secret(entry):
                held.add(entry.id)
            elif need <= budget:
                budget -= need
                items.append(Item(entry=entry, text=text, size=need))
        return Recalled(
            items=tuple(reversed(items)),
            left_out=len(entries) - len(items) - len(held),
            elsewhere=len(every) - len(entries),
            partial=bool(hidden),
            problem=self._missing(held),
        )

    @call(lambda problem: Preflight(answer="not checked", problem=problem))
    def preflight(self, action: Action, reader: Reader) -> Preflight:
        self._admit(reader)
        self._need("rules")
        now = datetime.now(UTC)
        matching = [
            (entry.rule.answer if entry.status == "confirmed" else "warn", entry)
            for entry in newest_first(self.shelf.rules())
            if entry.rule
            and entry.status in HOLDS
            and is_true(entry, now)
            and entry.rule.tool in ("", action.tool)
            and all(text in action.text for text in entry.rule.contains)
        ]
        hidden = self._hidden(reader)
        answer = next((each for each in STRICTEST if any(each == given for given, _ in matching)), "clear")
        behind = [entry for given, entry in matching if given == answer and entry.id not in hidden]
        told = [entry for entry in behind if not self._holds_a_secret(entry)]  # the others count, and nobody sees them
        return Preflight(
            answer=answer,  # type: ignore[arg-type]  # one of STRICTEST, or clear
            rules=tuple(self._view(entry, hidden) for entry in told),
            partial=bool(hidden) or len(told) < len(behind),
        )

    @call(lambda problem: Kept(problem=problem))
    def feedback(self, ids: Sequence[str], outcome: Outcome) -> Kept:
        if outcome not in get_args(Outcome):
            raise Refused(f"the outcome is {outcome!r}, and not one of {', '.join(get_args(Outcome))}")
        for part in sorted({part_of(self._entry(id).type) for id in ids}):
            self._need(part)
        uses = {id: self.shelf.used(id) for id in ids}
        more = {"helped": Use(helped=1), "hurt": Use(hurt=1)}.get(outcome, Use())
        self.shelf.count(
            {id: replace(use, helped=use.helped + more.helped, hurt=use.hurt + more.hurt) for id, use in uses.items()}
        )
        return Kept(ids=tuple(uses))

    @call(lambda problem: Found(problem=problem))
    def get(self, key: str, reader: Reader) -> Found:
        self._admit(reader)
        self._need("decisions", "rules")
        hidden = self._hidden(reader)
        entries = newest_first(self.shelf.with_key(key) if key else ())
        entries = [entry for entry in entries if entry.id not in hidden and self._is_on(entry.type)]
        now = datetime.now(UTC)
        entries.sort(key=lambda entry: not (entry.status == "confirmed" and is_true(entry, now)))
        held = {entry.id for entry in entries if self._holds_a_secret(entry)}
        found = tuple(self._view(entry, hidden) for entry in entries if entry.id not in held)
        return Found(entries=found, partial=bool(hidden), problem=self._missing(held))

    @call(lambda problem: Kept(problem=problem))
    def propose(self, entry: Entry) -> Kept:
        self._need(part_of(entry.type))
        wrong = problems(entry) or missing(entry)
        if entry.type == EPISODE:
            wrong.append("an episode is what happened in a run, so only record makes one")
        if not entry.sources:
            wrong.append("it names no source")
        if entry.status != "assumed" or entry.confirmed or entry.settled_by or entry.dropped_at:
            wrong.append("a suggestion is assumed until settle confirms it")
        if not wrong:
            try:
                files.write(entry)
                wrong += [f"it seems to hold {secret}" for secret in _secrets(entry)]
            except ValueError as error:
                wrong.append(f"it can't be written to a file: {error}")
        if not wrong and (self.shelf.is_gone(entry.id) or self.shelf.get(entry.id)):
            wrong.append(f"the id {entry.id} is taken")
        for source in entry.sources if not wrong else ():
            if (id := cited(source.resource)) and not self.shelf.get(id):
                wrong.append(f"it cites {id}, which is not there")
        for id in entry.replaces if not wrong else ():
            old = self.shelf.get(id)
            if not old:
                wrong.append(f"it replaces {id}, which is not there")
            elif old.type != entry.type:
                wrong.append(f"it replaces {id}, which has another type")
        if wrong:
            raise Refused("; ".join(wrong))
        self._keep([replace(entry, learned_at=entry.learned_at or entry.written_at)])
        return Kept(ids=(entry.id,))

    @call(lambda problem: Kept(problem=problem))
    def settle(self, id: str, status: Settled, by: str, *, at: str) -> Kept:
        entry = self._entry(id)
        self._need(part_of(entry.type))
        _no_secret(by)
        old = [each for each in map(self.shelf.get, entry.replaces) if each]
        if problem := self._unsettled(entry, old, status, by, at):
            raise Refused(problem)
        changed = [replace(entry, status=status, settled_by=by, dropped_at=at if status == "withdrawn" else None)]
        if status == "confirmed":
            changed = [replace(changed[0], confirmed=(*entry.confirmed, Confirmation(by=by, at=at)))]
            for each in old:
                if each.status in HOLDS:  # what was dropped before keeps its day, and who dropped it
                    ended = replace(each, replaced_by=id, dropped_at=at, settled_by=by)
                    changed.append(replace(ended, status="superseded"))
        self._keep(changed)
        return Kept(ids=tuple(each.id for each in changed))

    @call(lambda problem: Explained(problem=problem))
    def explain(self, id: str, reader: Reader) -> Explained:
        self._admit(reader)
        if self.shelf.is_gone(id) and not reader.hosted:  # it may have been local only, and nobody knows any more
            return Explained(removed=True)
        hidden = self._hidden(reader)
        entry = None if id in hidden else self.shelf.get(id)
        if not entry:
            return Explained(partial=bool(hidden), problem=self._missing())
        self._need(part_of(entry.type))
        chain = [each for each in self._chain(entry) if each.id not in hidden]
        held = {each.id for each in chain if self._holds_a_secret(each)}
        if id in held:
            return Explained(partial=bool(hidden), problem=self._missing({id}))
        history = tuple(self._view(each, hidden) for each in chain if each.id not in held)
        use, partial = self.shelf.used(id), bool(hidden or held)
        return Explained(entry=self._view(entry, hidden), history=history, use=use, partial=partial)

    @call(lambda problem: Kept(problem=problem))
    def consolidate(self) -> Kept:
        return Kept()  # there is nothing to derive yet

    @call(lambda problem: Kept(problem=problem))
    def purge(self, ids: Sequence[str], by: str) -> Kept:
        if weight(by) < 2:
            raise Refused("only a person may purge")
        for id in ids:
            self._entry(id)
        gone = self.shelf.citing(ids)
        if kept := sorted(id for id in gone - set(ids) if self._entry(id).weight == 2):
            raise Refused(f"a person confirmed {', '.join(kept)}, which would go too: name them as well")
        left = []
        for each in self.shelf.tied(gone):
            if each.id not in gone:  # an id can say a lot, so none stays
                each = replace(each, replaces=tuple(id for id in each.replaces if id not in gone))
                if successor(each) in gone:  # that is gone, but this doesn't make the entry true again
                    each = replace(each, status="withdrawn", replaced_by="")
                left.append(each)
        self.shelf.save(left, gone=gone)
        return Kept(ids=tuple(sorted(gone)), problem=self._missing())  # one that can't be read may cite them too

    def going(self, ids: Sequence[str]) -> list[Entry]:
        """What a purge of these would delete: them, and all that cites them.  This is for the person who decides."""
        with self.shelf.use():
            return [self._entry(id) for id in sorted({*ids, *self.shelf.citing(ids)})]

    def problems(self) -> dict[str, str]:
        """The files that can't be read or that no answer shows, because they seem to hold a password or a key, and
        entries that contradict each other, as after two people's work was merged.

        This is for whoever puts them right, and not for a hosted model.
        """
        with self.shelf.use():
            found = dict(self.shelf.unread())
            confirmed: dict[str, list[Entry]] = {}
            for id in sorted(self.shelf.ids()):
                with contextlib.suppress(Refused):  # it is among the files that can't be read
                    entry = self._entry(id)
                    others = confirmed.setdefault(entry.key, []) if entry.key and entry.status == "confirmed" else []
                    if both := [other.id for other in others if overlap(entry, other)]:
                        found[files.path(entry.type, id)] = f"{both[0]} is confirmed for the key {entry.key} too"
                    others.append(entry)
                    if held := _secrets(entry) or _in_events(self.shelf.log(id).values()):
                        found[files.path(entry.type, id)] = f"it seems to hold {' and '.join(held)}, so nobody gets it"
            return found

    def everything(self, reader: Reader) -> list[tuple[Entry, list[Event]]]:
        """All that this reader may see, with the events of each run, for a copy that leaves the memory.

        Refused, if the project is sealed, or if something can't be read, because the copy would not say what it lacks.
        """
        with self.shelf.use():
            self._admit(reader)
            if self.policy.sealed:
                raise Refused("this project is sealed, so no copy of its memory is made")
            if missing := self._missing():
                raise Refused(missing)
            hidden = self._hidden(reader)
            found = []
            for id in sorted(self.shelf.ids()):
                if id not in hidden and self._is_on((entry := self._entry(id)).type):
                    log = self.shelf.log(id)
                    if self._holds_a_secret(entry) or _in_events(log.values()):
                        raise Refused(self._missing({id}))
                    found.append((self._view(entry, hidden), [log[seq] for seq in sorted(log)]))
            return found

    def _keep(self, entries: Sequence[Entry], events: Mapping[str, Sequence[Event]] | None = None) -> None:
        if wrong := [problem for entry in entries for problem in problems(entry)]:
            raise Refused("; ".join(wrong))
        if self._gate and (why := self._gate(entries, events or {})):
            raise Refused(why)
        self.shelf.save(entries, events)

    def _admit(self, reader: Reader) -> None:
        if problem := self.policy.refusal(reader):
            raise Refused(problem)

    def _need(self, *parts: str) -> None:
        """Refused if none of these parts is on, because an empty answer would say that there is nothing."""
        if not any(part in self.policy.parts for part in parts):
            raise Refused(f"switched off in this project: {', '.join(parts)}")

    def _is_on(self, type: str) -> bool:
        return part_of(type) in self.policy.parts

    def _entry(self, id: str) -> Entry:
        if entry := self.shelf.get(id):
            return entry
        raise Refused(f"there is no entry {id}")

    def _hidden(self, reader: Reader) -> set[str]:
        """The ids that this reader may not see: those marked local only, and all that cites one of them."""
        return self.shelf.citing(self.shelf.local_only()) if reader.hosted else set()

    def _view(self, entry: Entry, hidden: set[str]) -> Entry:
        """The entry without the ids of hidden ones, because an id can say a lot."""
        replaces = tuple(id for id in entry.replaces if id not in hidden)
        return replace(entry, replaces=replaces, replaced_by="" if successor(entry) in hidden else entry.replaced_by)

    def _missing(self, held: Collection[str] = ()) -> str:
        """What an answer lacks, without the names, and `held` are the entries that seem to hold a secret."""
        count = len(self.shelf.unread())
        said = [f"{count} of the files can't be read, so what is in them is missing here"] if count else []
        if held:
            why = "because it seems to hold a password or a key, and `problems` says where"
            said.append(f"what {len(held)} of the entries say is missing here, {why}")
        return "; ".join(said)

    def _holds_a_secret(self, given: Entry | str) -> bool:
        """Whether nobody may get it.  A person or another program may have written it into the file.

        Most of the time that this takes is for the first text in a process, so the shelf keeps which ones are fine.
        """
        text = f"{__version__} {given!r}"  # because the next version may know more secrets
        name = hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()
        if self.shelf.is_fine(name):
            return False
        if _secrets(given) if isinstance(given, Entry) else scan.found(given):
            return True
        self.shelf.fine(name)
        return False

    def _episode(
        self, id: str, log: Mapping[int, Event], added: Mapping[int, Event], author: Author, local_only: bool
    ) -> Entry:
        """The entry of a run, once these events are in its log.  It lasts from its first event to its last one, and as
        long as no task was closed, it has no end.
        """
        events = {**log, **added}
        times = sorted((each["at"] for each in events.values()), key=moment)
        tasks = sum(each["kind"] == CLOSED for each in events.values())
        old = self.shelf.get(id)
        entry = old or Entry(
            id=id,
            type=EPISODE,
            title=f"Run {next(iter(events.values()))['run']}",
            author=author,
            written_at=times[-1],
            sources=(Source(resource=f"/episodes/{id}.jsonl", kind="tool"),),
        )
        if wrong := problems(replace(entry, author=author)):
            raise Refused("; ".join(wrong))
        entry = replace(entry, local_only=entry.local_only or local_only)
        if added.keys() <= log.keys():
            return entry
        more = entry.body.split("\n")[1:]  # who else wrote in it, and what a person may have added
        also = f"* Also written by {' '.join(f'{author.name} {author.vendor} {author.model}'.split())}"
        if author != entry.author and also not in more:
            more += [also] if more else ["", also]
        return replace(
            entry,
            body="\n".join([f"Events: {len(events)}. Tasks closed: {tasks}.", *more]),
            # What somebody settled stays, but nobody has confirmed what is new.
            status="assumed" if entry.status == "confirmed" else entry.status,
            written_at=times[-1],
            learned_at=times[0],
            true_from=times[0],
            true_until=times[-1] if tasks else None,
        )

    def _unsettled(self, entry: Entry, old: Sequence[Entry], status: str, by: str, at: str) -> str:
        """Why the entry can't be settled like this."""
        try:
            moment(at)
        except ValueError as error:
            return str(error)
        if status not in get_args(Settled):
            return f"the status is {status!r}, and not one of {', '.join(get_args(Settled))}"
        if not by.strip():
            return "it doesn't say who settles it"
        if entry.status == "superseded":
            return f"{entry.id} was replaced, and stays so"  # by what, only explain says, to those who may see it
        if entry.status not in HOLDS:  # or nobody could say any more when it was believed
            return f"{entry.id} is {entry.status}, and stays so: suggest a new entry that replaces it"
        if by.startswith(CHECK) and self.policy.checks is not None and by not in self.policy.checks:
            return f"{by} is none of the checks that this project names in its settings"
        if status != "disputed" and not weight(by):
            return "only a person or a check that passed can confirm or withdraw"
        for each in (entry, *old) if status == "confirmed" else (entry,):
            if weight(by) < each.weight:
                return f"{each.id} was settled by a {('check', 'person')[each.weight - 1]}, and {by} has less weight"
        if status != "confirmed":
            return ""
        for each in old:
            if each.replaced_by and successor(each) != entry.id:
                return f"{each.id} was replaced by {each.replaced_by} already"
        for other in self.shelf.with_key(entry.key) if entry.key else ():
            if other.status == "confirmed" and other.id not in (entry.id, *entry.replaces) and overlap(entry, other):
                return f"{other.id} is confirmed for the key {entry.key} too: say that this one replaces it"
        return ""

    def _chain(self, entry: Entry) -> list[Entry]:
        """What the entry replaced, itself, and what replaced it."""
        before: dict[str, Entry] = {}
        waiting = list(entry.replaces)
        while waiting:
            id = waiting.pop()
            if id not in before and (old := self.shelf.get(id)):
                before[id] = old
                waiting += old.replaces
        after = [entry]
        while (id := successor(after[-1])) and (new := self.shelf.get(id)) and new not in after:
            after.append(new)
        return [*reversed(newest_first(before.values())), *after]


class Scratch:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._values: dict[tuple[str, str], tuple[str, float]] = {}  # by session and name, with the time of its end

    def get(self, session: str, name: str) -> Noted:
        value, until = self._values.get((session, name), (None, 0.0))
        return Noted(value=value if self._now() < until else None)

    def set(self, session: str, name: str, value: str, *, seconds: float) -> Answer:
        """What is over is deleted here, because a session may end without a word."""
        with self._lock:
            now = self._now()
            self._values = {key: kept for key, kept in self._values.items() if now < kept[1]}
            self._values[session, name] = (value, now + seconds)
        return Answer()

    def clear(self, session: str) -> Answer:
        with self._lock:
            self._values = {key: kept for key, kept in self._values.items() if key[0] != session}
        return Answer()


def age(entry: Entry) -> int:
    """The larger, the older.  One of which nobody knows when it was written counts as the oldest."""
    return -int(moment(entry.written_at or "0001-01-02").timestamp() * 1000)


def rank(entry: Entry) -> int:
    """The smaller, the better is its status."""
    return HOLDS.index(entry.status) if entry.status in HOLDS else len(HOLDS)


def newest_first(entries: Iterable[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda entry: (age(entry), entry.id))


def pieces(entry: Entry, log: Mapping[int, Event]) -> dict[int, str]:
    """What a search looks through, by its place.  It is empty as long as the entry can't be recalled."""
    if entry.status not in HOLDS or (log and entry.true_until is None):
        return {}
    if log:
        return dict(enumerate((part for seq in sorted(log) for part in _told(log[seq])), WHOLE + 1))
    return {WHOLE: "\n".join((entry.title, entry.description, entry.body, entry.words, entry.key, *entry.tags))}


def shown(entry: Entry, events: Sequence[str]) -> str:
    """The entry as a model gets to see it.  What it says is information, so its status, dates and sources come too.

    Of an episode with a log, only the events that were found are shown.  The log, its only source, has the same name.
    A model pays for every sign, so there is no more than it needs: `explain` has all the rest.  A person may read it
    in a terminal before saying yes, so what would hide something from them is shown as another sign.
    """
    status = f"{entry.status} by {_line(entry.replaced_by)}" if entry.replaced_by else entry.status
    if entry.status == "confirmed":  # a check is no person, and says less
        status += " by a person" if entry.is_confirmed_by_a_person else " by a check"
    if events:
        days = [""] + [event[:DAY] for event in events]  # each is told once
        lines = [event.removeprefix(before + "T") for event, before in zip(events, days, strict=False)]
        return plain("\n".join([f"[{entry.id}] Episode, {status}", *(f"> {line}" for line in lines)]))
    dates = {"written": _day(entry.written_at), "true from": entry.true_from, "true until": entry.true_until}
    about = [entry.type, status, *(f"{name} {at}" for name, at in dates.items() if at)]
    # A suggestion must not read as if the old entry held no longer.
    does = "replaces" if any(weight(event.by) for event in entry.confirmed) else "would replace"
    about += [f"{does} {id}" for id in entry.replaces]
    lines = [f"[{entry.id}] {_line(entry.title)} ({', '.join(about)})"]
    if entry.words:
        lines.append(f'{_line(entry.decided_by)} said: "{_line(entry.words)}"')
    lines += [f"> {line}" for line in entry.body.strip().splitlines()]  # so that it can't look like another entry
    sources = ", ".join(f"{_line(source.resource)} ({source.kind})" for source in entry.sources)
    lines.append(f"Sources: {sources or 'none'}")
    return plain("\n".join(lines))


def episode_id(run: str) -> str:
    """The id of a run's episode: the run itself if it can be the name of a file everywhere.  No two runs share one."""
    if is_id(run) and not _HASHED.fullmatch(run):
        return run
    return "run-" + hashlib.sha256(run.encode()).hexdigest()[:20]


def event_problem(event: Any) -> str:
    """Why something is no event, or nothing if it is one."""
    if not isinstance(event, Mapping) or set(event) != {"v", "run", "seq", "at", "kind", "data"}:
        return "an event has the fields v, run, seq, at, kind and data"
    if event["v"] != 1 or event["v"] is True:
        return "only version 1 is known"
    if not isinstance(event["run"], str) or not _RUN.fullmatch(event["run"]):
        return "the run is no name that can be kept"
    if not isinstance(event["seq"], int) or isinstance(event["seq"], bool) or not 1 <= event["seq"] <= MOST:
        return f"the number is not from 1 to {MOST}"
    if not isinstance(event["kind"], str) or not _KIND.fullmatch(event["kind"]):
        return "the kind is not in small letters and dashes"
    if not isinstance(event["data"], Mapping):
        return "the data is no object"
    try:
        moment(event["at"])
    except (TypeError, ValueError):
        return "the time is not a date and time"
    try:
        json.dumps(event["data"], allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return "the data can't be written as JSON"
    return f"the data nests more than {DEEP} deep" if _nests_deeper(event["data"], DEEP) else ""


def _nests_deeper(value: Any, limit: int) -> bool:
    """Looks at one level after the other, so that it can't itself go too deep."""
    level = [value]
    for _ in range(limit):
        level = [
            inner
            for each in level
            if isinstance(each, Mapping | list | tuple)
            for inner in (each.values() if isinstance(each, Mapping) else each)
        ]
        if not level:
            return False
    return any(isinstance(each, Mapping | list | tuple) for each in level)


def _secrets(entry: Entry) -> list[str]:
    held = {kind for text in texts(entry) for kind in scan.found(text)}
    with contextlib.suppress(ValueError):  # the file shows which field has which name, if the entry fits into one
        held.update(scan.found(files.write(entry)))
    if scan.cleaned([entry.labels, entry.other])[1]:
        held.add("a password")
    return sorted(held)


def _in_events(events: Iterable[Event]) -> list[str]:
    return scan.found(b"".join(map(as_line, events)).decode())


def _no_secret(*names: str) -> None:
    """A name can't be shortened like the data of an event, because it says who or which run it is."""
    if held := scan.found("\n".join(map(str, names))):
        raise Refused(f"a name seems to hold {', '.join(held)}")


def _told(event: Event) -> Iterable[str]:
    """What an event says, on one line, and on several if it is long."""
    data = event["data"]
    text = data["text"] if data.keys() == {"text"} and isinstance(data["text"], str) else None
    text = json.dumps(data, ensure_ascii=False) if text is None else text
    text = _line(text.encode("utf-8", "backslashreplace").decode())  # half a character fits in no file
    head = f"{moment(event['at']):%Y-%m-%dT%H:%MZ} {event['kind']}:"
    while len(text) > LONG:
        cut = text.rfind(" ", LONG // 2, LONG)
        cut = cut if cut > 0 else LONG
        yield f"{head} {text[:cut]}"
        text = text[cut:].lstrip()
    yield f"{head} {text}"


def _day(at: str) -> str:
    return moment(at).date().isoformat() if at else ""


def as_json(given: Any, **how: Any) -> str:
    """JSON with its letters as they are, so whoever searches it for a name finds that.  What nobody sees is escaped."""
    return UNSEEN.sub(_escaped, json.dumps(given, ensure_ascii=False, **how))


def as_line(given: Any) -> bytes:
    """The same as a line of a file.  Half a character, which no file can hold, is escaped too."""
    return as_json(given).encode("utf-8", "backslashreplace") + b"\n"


def _escaped(sign: re.Match[str]) -> str:
    """As JSON writes it, which takes two of these for a sign with a number above ffff."""
    both = sign[0].encode("utf-16-be").hex()
    return "".join(f"\\u{both[at : at + 4]}" for at in range(0, len(both), 4))


def plain(text: str) -> str:
    """The text as a person sees it, with another sign for each one that they would not see."""
    return UNSEEN.sub("\ufffd", text)


def _line(text: str) -> str:
    return " ".join(text.split())
