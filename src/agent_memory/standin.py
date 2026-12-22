"""A memory that keeps nothing: for tests, and to build against.  Its search only counts words."""

from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager

from agent_memory.api import Entry
from agent_memory.files import cited
from agent_memory.policy import Policy
from agent_memory.store import Refused, Store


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

    @contextmanager
    def use(self) -> Iterator[None]:
        if self.broken:
            raise Refused("the store can't be read")
        yield

    def get(self, id: str) -> Entry | None:
        return self.entries.get(id)

    def with_key(self, key: str) -> list[Entry]:
        return [entry for entry in self.entries.values() if entry.key == key]

    def local_only(self) -> list[str]:
        return [entry.id for entry in self.entries.values() if entry.local_only]

    def citing(self, ids: Collection[str]) -> set[str]:
        found = set(ids)
        while more := {id for id, entry in self.entries.items() if cites(entry, found)} - found:
            found |= more
        return found

    def save(self, entries: Iterable[Entry]) -> None:
        self.entries |= {entry.id: entry for entry in entries}


def cites(entry: Entry, ids: Collection[str]) -> bool:
    return any(cited(source.resource) in ids for source in entry.sources)
