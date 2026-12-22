"""Only a vendor that somebody has listed gets anything."""

from collections.abc import Collection

import pytest

from agent_memory.api import HERE, Reader
from agent_memory.policy import Policy


@pytest.mark.parametrize(
    ("vendors", "vendor", "why"),
    [
        (["Example Labs"], "Example Labs", ""),
        (["Example Labs"], "example labs", ""),
        (["Example Labs"], "Other Labs", "Other Labs is not on"),
        (["Example Labs"], "", "a vendor without a name is not on"),
        (["Example Labs"], "Example", "Example is not on"),
        ([""], "", "a vendor without a name is not on"),
        ([" "], " ", "a vendor without a name is not on"),
        ([], "Example Labs", "Example Labs is not on"),
        (None, "Example Labs", "has no list"),
    ],
)
def test_who_gets_anything(vendors: Collection[str] | None, vendor: str, why: str) -> None:
    refusal = Policy(vendors).refusal(Reader(vendor=vendor))
    assert why in refusal and bool(refusal) == bool(why)


def test_a_reader_on_this_machine_always_may() -> None:
    assert not Policy().refusal(HERE) and not Policy([]).refusal(HERE)
