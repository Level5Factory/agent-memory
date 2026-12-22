"""Which vendors may receive what is in memory."""

from collections.abc import Collection
from dataclasses import dataclass

from agent_memory.api import Reader


@dataclass(frozen=True)
class Policy:
    """The vendors that a project allows to receive its memory.  None means that nobody has made the list yet."""

    vendors: Collection[str] | None = None

    def refusal(self, reader: Reader) -> str:
        """Why this reader gets nothing, or nothing if it may ask."""
        if reader.vendor is None:
            return ""
        if self.vendors is None:
            return "this project has no list of the AI vendors that may receive its memory, so none does"
        name = reader.vendor.strip().casefold()
        if not name or name not in {vendor.strip().casefold() for vendor in self.vendors}:
            vendor = reader.vendor.strip() or "a vendor without a name"
            return f"{vendor} is not on this project's list of AI vendors that may receive its memory"
        return ""
