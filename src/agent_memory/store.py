"""What may happen to entries, and what a reader gets to see.  Every store is this one, on a shelf of its own.

A shelf only keeps and finds things.  All rules are here, so that they are written once.
"""

import functools
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from typing import Any, Concatenate, ParamSpec, Protocol, TypeVar, get_args

from agent_memory import files, scan
from agent_memory.api import (
    Answer,
    Confirmation,
    Entry,
    Explained,
    Found,
    Kept,
    Reader,
    Settled,
)
from agent_memory.entry import missing, overlap, problems, weight
from agent_memory.files import successor
from agent_memory.okf import moment
from agent_memory.policy import Policy

P = ParamSpec("P")
A = TypeVar("A", bound=Answer)


class Refused(Exception):
    """Why a call could not be done."""


class Shelf(Protocol):
    """Where entries are kept.  A method that can't do its work raises Refused."""

    def use(self) -> AbstractContextManager[None]:
        """Nobody else changes anything as long as this lasts.  Everything below happens within it."""

    def get(self, id: str) -> Entry | None: ...

    def with_key(self, key: str) -> Iterable[Entry]: ...

    def local_only(self) -> Collection[str]:
        """The ids of the entries that are marked local only."""

    def citing(self, ids: Collection[str]) -> set[str]:
        """These ids, and those of all that cites one of them, directly or through others."""

    def save(self, entries: Iterable[Entry]) -> None:
        """Keep these entries, all of them or none."""


def call(failed: Callable[[str], A]) -> Callable[[Callable[Concatenate[Any, P], A]], Callable[Concatenate[Any, P], A]]:
    """A call has the shelf for itself, and answers with the problem if it is refused."""

    def wrap(act: Callable[Concatenate[Any, P], A]) -> Callable[Concatenate[Any, P], A]:
        @functools.wraps(act)
        def safe(self: Any, /, *args: P.args, **more: P.kwargs) -> A:
            try:
                with self.shelf.use():
                    return act(self, *args, **more)
            except Refused as error:
                return failed(str(error))
            except UnicodeEncodeError:
                return failed("half a character can't be looked up")

        return safe

    return wrap


class Store:
    def __init__(self, shelf: Shelf, policy: Policy) -> None:
        self.shelf = shelf
        self.policy = policy

    @call(lambda problem: Found(problem=problem))
    def get(self, key: str, reader: Reader) -> Found:
        self._admit(reader)
        hidden = self._hidden(reader)
        entries = [entry for entry in newest_first(self.shelf.with_key(key) if key else ()) if entry.id not in hidden]
        entries.sort(key=lambda entry: entry.status != "confirmed")
        found = tuple(self._view(entry, hidden) for entry in entries)
        return Found(entries=found, partial=bool(hidden))

    @call(lambda problem: Kept(problem=problem))
    def propose(self, entry: Entry) -> Kept:
        wrong = problems(entry) or missing(entry)
        if not entry.sources:
            wrong.append("it names no source")
        if entry.status != "assumed" or entry.confirmed or entry.settled_by:
            wrong.append("a suggestion is assumed until settle confirms it")
        if not wrong:
            try:
                wrong += [f"it seems to hold {secret}" for secret in scan.found(files.write(entry))]
            except ValueError as error:
                wrong.append(f"it can't be written to a file: {error}")
        if not wrong and self.shelf.get(entry.id):
            wrong.append(f"the id {entry.id} is taken")
        for id in entry.replaces if not wrong else ():
            old = self.shelf.get(id)
            if not old:
                wrong.append(f"it replaces {id}, which is not there")
            elif old.type != entry.type:
                wrong.append(f"it replaces {id}, which has another type")
        if wrong:
            raise Refused("; ".join(wrong))
        self.shelf.save([replace(entry, learned_at=entry.learned_at or entry.written_at)])
        return Kept(ids=(entry.id,))

    @call(lambda problem: Kept(problem=problem))
    def settle(self, id: str, status: Settled, by: str, *, at: str) -> Kept:
        entry = self._entry(id)
        old = [each for each in map(self.shelf.get, entry.replaces) if each]
        if problem := self._unsettled(entry, old, status, by, at):
            raise Refused(problem)
        changed = [replace(entry, status=status, settled_by=by)]
        if status == "confirmed":
            confirmed = (*entry.confirmed, Confirmation(by=by, at=at))
            changed = [replace(changed[0], confirmed=confirmed, dropped_at=None)]
            for each in old:
                ended = replace(each, replaced_by=id, dropped_at=at, settled_by=by)
                changed.append(replace(ended, status="superseded"))
        elif status == "withdrawn":
            changed = [replace(changed[0], dropped_at=at)]
        self._keep(changed)
        return Kept(ids=tuple(each.id for each in changed))

    @call(lambda problem: Explained(problem=problem))
    def explain(self, id: str, reader: Reader) -> Explained:
        self._admit(reader)
        hidden = self._hidden(reader)
        entry = None if id in hidden else self.shelf.get(id)
        if not entry:
            return Explained(partial=bool(hidden))
        history = tuple(self._view(each, hidden) for each in self._chain(entry) if each.id not in hidden)
        return Explained(entry=self._view(entry, hidden), history=history, partial=bool(hidden))

    def _keep(self, entries: Sequence[Entry]) -> None:
        if wrong := [problem for entry in entries for problem in problems(entry)]:
            raise Refused("; ".join(wrong))
        self.shelf.save(entries)

    def _admit(self, reader: Reader) -> None:
        if problem := self.policy.refusal(reader):
            raise Refused(problem)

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
            return f"{entry.id} was replaced by {entry.replaced_by}"
        if status != "disputed" and not weight(by):
            return "only a person or a check that passed can confirm or withdraw"
        for each in (entry, *old) if status == "confirmed" else (entry,):
            if weight(by) < each.weight:
                return f"{each.id} was settled by a {('check', 'person')[each.weight - 1]}, and {by} has less weight"
        if status != "confirmed":
            return ""
        for each in old:
            if each.replaced_by not in ("", entry.id):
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


def newest_first(entries: Iterable[Entry]) -> list[Entry]:
    """Those of which nobody knows when they were written come last."""
    return sorted(entries, key=lambda entry: (-moment(entry.written_at or "0001-01-02").timestamp(), entry.id))
