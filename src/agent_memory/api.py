"""What can be asked of memory.  A project that uses only this module works with any store that keeps its promises.

The promises are in the text of each call, and `agent_memory.contract` tests them.  No call raises an error because
memory is slow, broken or missing: each answer has a `problem`, which is empty if all went well.  So "nothing was
found" and "nobody could look" are never the same answer.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict

from agent_memory.entry import (
    Author,
    Confirmation,
    Entry,
    Rule,
    RuleAnswer,
    Scope,
    Source,
    SourceKind,
    Status,
)

INTERFACE = "0.6"  # changes when a call or a promise does, and not with every version of the package

Outcome = Literal["helped", "no difference", "hurt"]
Settled = Literal["confirmed", "disputed", "withdrawn"]
Context = Mapping[str, str]  # a place in the work, such as {"stage": "2.3", "role": "reviewer"}

__all__ = [
    "HERE",
    "INTERFACE",
    "Action",
    "Answer",
    "Author",
    "Confirmation",
    "Context",
    "Entry",
    "Event",
    "Explained",
    "Found",
    "Item",
    "Kept",
    "Memory",
    "Noted",
    "Outcome",
    "Preflight",
    "Reader",
    "Recalled",
    "Rule",
    "RuleAnswer",
    "Scope",
    "Scratchpad",
    "Settled",
    "Source",
    "SourceKind",
    "Status",
    "Use",
    "size",
]


class Event(TypedDict):
    """Something that happened in a run, in the form in which agent-cognition logs it.  Any program can write one."""

    v: Literal[1]
    run: str  # 1 to 64 letters, digits, dots, underscores and dashes
    seq: int  # 1, 2, 3 and so on within the run
    at: str
    kind: str  # small letters, digits and dashes, such as task-closed, which ends a task
    data: Mapping[str, Any]


@dataclass(frozen=True, kw_only=True)
class Reader:
    """Who will read the answer.  For a handoff, that is the agent that receives it, not the one that asks."""

    vendor: str | None  # of the hosted model that reads it; None if nothing leaves this machine

    @property
    def hosted(self) -> bool:
        return self.vendor is not None


HERE = Reader(vendor=None)  # a person, or a model that runs on this machine


@dataclass(frozen=True, kw_only=True)
class Action:
    """What an agent is about to do."""

    tool: str
    text: str = ""  # its arguments, as plain text


@dataclass(frozen=True, kw_only=True)
class Answer:
    problem: str = ""  # why the call could not be done, or could only be done in part


@dataclass(frozen=True, kw_only=True)
class Kept(Answer):
    """What a call wrote, changed or removed.  With a problem it is empty: a call is done whole or not at all."""

    ids: tuple[str, ...] = ()
    secrets: int = 0  # how many passwords and keys were left out of the events


@dataclass(frozen=True, kw_only=True)
class Found(Answer):
    entries: tuple[Entry, ...] = ()
    partial: bool = False  # this reader may not see all entries; it says so whatever was asked, to leak nothing


@dataclass(frozen=True, kw_only=True)
class Item:
    entry: Entry
    text: str  # what to show to the model, with the status and the sources in it
    size: int  # in tokens, as `size` estimates them


@dataclass(frozen=True, kw_only=True)
class Recalled(Answer):
    items: tuple[Item, ...] = ()  # of `recall`, the most useful first
    left_out: int = 0  # how many more were found but did not fit
    elsewhere: int = 0  # how many more were found that are for another place in the work
    partial: bool = False


@dataclass(frozen=True, kw_only=True)
class Preflight(Answer):
    answer: Literal["clear", "warn", "ask", "deny", "not checked"]
    rules: tuple[Entry, ...] = ()  # those behind the answer that the reader may see
    partial: bool = False


@dataclass(frozen=True, kw_only=True)
class Use:
    recalled: int = 0
    helped: int = 0
    hurt: int = 0


@dataclass(frozen=True, kw_only=True)
class Explained(Answer):
    entry: Entry | None = None  # its status says whether it was withdrawn or replaced
    history: tuple[Entry, ...] = ()  # what it replaced, itself, and what replaced it, the oldest first
    use: Use = Use()
    removed: bool = False  # it was purged, and this is all that is left; a hosted reader is not told
    partial: bool = False


@dataclass(frozen=True, kw_only=True)
class Noted(Answer):
    value: str | None = None  # None without a problem means that there is none, or that its time is over


class Scratchpad(Protocol):
    """The working values of a session.  They end with it, and no other session and no recall ever sees them."""

    def get(self, session: str, name: str) -> Noted: ...

    def set(self, session: str, name: str, value: str, *, seconds: float) -> Answer:
        """Keep a value for this long at most."""

    def clear(self, session: str) -> Answer:
        """The session has ended."""


class Memory(Protocol):
    @property
    def scratchpad(self) -> Scratchpad: ...

    def record(self, events: Sequence[Event], author: Author, *, local_only: bool = False) -> Kept:
        """Add what happened to the episodes, and answer with their ids.

        It never raises an error, so it can't stop a run.  An event that is there already is kept once, so a batch can
        be sent again.  Once a `task-closed` event is in, the episode can be recalled.  What looks like a password or a
        key is left out of the data of the events before they are written, and refused in a name.
        """

    def recall(self, query: str, budget: int, reader: Reader, *, context: Context | None = None) -> Recalled:
        """The most useful entries for a query, which together stay within the budget in tokens.

        With a context, only those whose labels fit it: what is for stage 2.3 comes with 2.3.1 too, and with several
        names all have to fit.  An entry without a label of such a name comes with every context.

        Of an episode, the text shows only the events that fit the query.

        Nothing that was superseded, withdrawn or archived.  What was true only for a time is there, with its dates.
        As long as nothing changes, the same question gets the same texts in the same order.  Each text shows the
        entry's status, dates and sources, whether a person or a check confirmed it, and which entries it replaces, or
        would replace if somebody confirmed it.
        Nothing that it says can look like another entry.

        This holds for every call with a reader: a hosted one gets nothing at all if its vendor is not on the project's
        list, and never an entry that is marked local only or cites one that is, nor its id.  The same holds for what is
        named and can't be read, for example because its file is gone.
        """

    def standing(self, budget: int, reader: Reader, *, context: Context | None = None) -> Recalled:
        """All that is confirmed and true now, but for episodes: the memory that every prompt can start with.
        A context narrows it as it does `recall`.

        It goes from what was confirmed first to what was confirmed last, so that a new entry comes after all others
        and a vendor's cache can use again what is before it.  If not all of it fits into the budget, what was confirmed
        last counts most, and `recall` finds the rest.  Being here doesn't count as being recalled.
        """

    def preflight(self, action: Action, reader: Reader) -> Preflight:
        """The strictest answer of the rules that match an action.

        Local, without a model or a network, and in under 10 ms as long as there are not thousands of entries.  A rule
        that nobody confirmed can only warn, and one with a time counts only within it.  If the rules can't be read, the
        answer is "not checked", which is no permission, and neither is "clear".
        """

    def feedback(self, ids: Sequence[str], outcome: Outcome) -> Kept:
        """Whether the recalled entries helped."""

    def get(self, key: str, reader: Reader) -> Found:
        """Every entry with exactly this key: the one that holds now first, then the others from new to old.

        If none is confirmed and true at this moment, the first one says so with its status or its dates.
        """

    def propose(self, entry: Entry) -> Kept:
        """Suggest an entry.  It has to name a source and hold no password or key, and stays assumed until `settle`.
        A source that is a path has to lead to another entry of this memory.

        It can't be an episode, because only `record` makes one.
        """

    def settle(self, id: str, status: Settled, by: str, *, at: str) -> Kept:
        """Confirm, dispute or withdraw an entry.  Confirming one that replaces others makes those superseded.

        What was withdrawn or superseded stays so, with the day on which that happened.  A new entry can replace it.

        `by` is `human:` and a name for a person, `process:` and a name for a check that passed, or the name of an
        agent.  What a person settled, only a person can change, and what a check settled, only a check or a person.  An
        agent can dispute what is only assumed, and for the rest it proposes a better entry.  Memory can't prove who
        calls: whoever gives an agent this call has to see to that.
        """

    def explain(self, id: str, reader: Reader) -> Explained:
        """An entry with its sources, its history and its use, also if it no longer holds.

        Without an entry and without a problem there is none with this id.  If the answer is `partial`, there may be one
        that this reader may not see.  A hosted reader gets the same answer for what is hidden, purged or never was.
        """

    def consolidate(self) -> Kept:
        """Work through closed episodes, for as long as one step takes.  Call it again until it answers with no ids.

        It never changes an episode.
        """

    def purge(self, ids: Sequence[str], by: str) -> Kept:
        """Really delete entries and all that cites them, for a secret or for personal data.  Only a person may.

        If that would take along something else that a person confirmed, nothing is deleted, and the problem names it.
        """


def size(text: str) -> int:
    """How many tokens a text has at most, roughly.  Vendors count differently, so whoever asks makes the last cut."""
    return -(-len(text.encode("utf-8", "replace")) // 3)
