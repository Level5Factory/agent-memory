"""A memory that keeps nothing: for tests, and to build against."""

import threading
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager

from agent_memory.api import Entry, Event, Use
from agent_memory.files import cited, successor
from agent_memory.policy import Policy
from agent_memory.store import EPISODE, HOLDS, Hit, Refused, Store, newest_first, pieces, rarity, words


class InMemory(Store):
    def __init__(self, vendors: Collection[str] | None = None, *, broken: bool = False) -> None:
        """With `broken`, every call finds that the store can't be read, as after a disk failure."""
        self.shelf: Dicts
        super().__init__(Dicts(broken), Policy(vendors))


class Dicts:
    """A shelf that forgets everything when the program ends."""

    def __init__(self, broken: bool = False) -> None:
        self.broken = broken
        self.entries: dict[str, Entry] = {}
        self.logs: dict[str, dict[int, Event]] = {}
        self.uses: dict[str, Use] = {}
        self.gone: set[str] = set()
        self._lock = threading.RLock()

    @contextmanager
    def use(self) -> Iterator[None]:
        if self.broken:
            raise Refused("the store can't be read")
        with self._lock:
            yield

    def get(self, id: str) -> Entry | None:
        return self.entries.get(id)

    def log(self, id: str) -> Mapping[int, Event]:
        return self.logs.get(id, {})

    def is_gone(self, id: str) -> bool:
        return id in self.gone

    def ids(self) -> Collection[str]:
        return self.entries.keys()

    def with_key(self, key: str) -> list[Entry]:
        return [entry for entry in self.entries.values() if entry.key == key]

    def rules(self) -> list[Entry]:
        return [entry for entry in self.entries.values() if entry.rule]

    def confirmed(self) -> list[Entry]:
        return [entry for entry in self.entries.values() if entry.status == "confirmed" and entry.type != EPISODE]

    def tied(self, ids: Collection[str]) -> list[Entry]:
        return [entry for entry in self.entries.values() if {successor(entry), *entry.replaces} & set(ids)]

    def local_only(self) -> list[str]:
        return [entry.id for entry in self.entries.values() if entry.local_only]

    def citing(self, ids: Collection[str]) -> set[str]:
        found = set(ids)
        while more := {id for id, entry in self.entries.items() if cites(entry, found)} - found:
            found |= more
        return found

    def search(self, words_: Collection[str], needed: Collection[str], hidden: Collection[str]) -> list[Hit]:
        newest = [
            (entry, place, text, set(words(text)) & set(words_))
            for entry in newest_first(entry for entry in self.entries.values() if entry.id not in hidden)
            for place, text in sorted(pieces(entry, self.log(entry.id)).items(), reverse=True)
        ]
        worth = {word: rarity(sum(word in held for *_, held in newest), len(newest)) for word in words_}
        found = [each for each in newest if each[-1] & set(needed)]
        found.sort(key=lambda each: (-sum(worth[word] for word in each[-1]), HOLDS.index(each[0].status)))
        return [Hit(entry.id, entry.type, place, text) for entry, place, text, _ in found]

    def labels(self) -> dict[str, Mapping[str, str]]:
        return {entry.id: entry.labels for entry in self.entries.values() if entry.labels}

    def save(
        self,
        entries: Iterable[Entry] = (),
        events: Mapping[str, Sequence[Event]] | None = None,
        gone: Collection[str] = (),
    ) -> None:
        self.entries |= {entry.id: entry for entry in entries}
        for id, added in (events or {}).items():
            self.logs.setdefault(id, {}).update((event["seq"], event) for event in added)
        for id in gone:
            for kept in (self.entries, self.logs, self.uses):
                kept.pop(id, None)
        self.gone |= set(gone)

    def used(self, id: str) -> Use:
        return self.uses.get(id, Use())

    def count(self, uses: Mapping[str, Use]) -> None:
        self.uses |= uses

    def unread(self) -> dict[str, str]:
        return {}


def cites(entry: Entry, ids: Collection[str]) -> bool:
    return any(cited(source.resource) in ids for source in entry.sources)
