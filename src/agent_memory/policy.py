"""Which vendors may receive what is in memory, and which parts of memory are switched on."""

from collections.abc import Collection
from dataclasses import dataclass

from agent_memory.api import Reader

PARTS = {
    "decisions": "entries that somebody writes: decisions, and whatever else has to be known",
    "runs": "what happened in each run",
    "rules": "checks before an action",
}


@dataclass(frozen=True)
class Policy:
    vendors: Collection[str] | None = None  # None means that nobody has made the list yet
    why: str = "this project has no list of the AI vendors that may receive its memory"  # there is no list
    parts: Collection[str] = tuple(PARTS)
    checks: Collection[str] | None = None  # that may settle an entry, such as process:tests; None means any
    sealed: bool = False  # no copy may leave the memory

    def refusal(self, reader: Reader) -> str:
        """Why this reader gets nothing, or nothing if it may ask."""
        if reader.vendor is None:
            return ""
        if self.vendors is None:
            return f"no hosted model gets anything: {self.why}"
        name = reader.vendor.strip().casefold()
        if not name or name not in {vendor.strip().casefold() for vendor in self.vendors}:
            vendor = reader.vendor.strip() or "a vendor without a name"
            return f"{vendor} is not on this project's list of AI vendors that may receive its memory"
        return ""


def part_of(type: str) -> str:
    """The part that an entry of this type belongs to."""
    return {"Episode": "runs", "Rule": "rules"}.get(type, "decisions")
