"""Files that somebody else wrote, put together by chance, and texts that are made to be slow.  The seeds are fixed."""

import contextlib
import random
import time
from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any
from urllib.parse import quote, urljoin

import pytest

from agent_memory import entry, export, files, okf, project, wire

TRUST = {"unverified": 0, "machine-confirmed": 1, "human-reviewed": 2}
TIMES = (
    "2026-01-01",
    "2026-01-02T00:00:00Z",
    "2026-01-02T23:59:59+05:30",
    "2026-01-03T10:00:00.5Z",
    "2026-13-01",
    None,
)
WHO = ("human:jo", "process:ci", "bot/1", "human: ", "", None, "Human:jo")
LINKS: tuple[str, ...] = (
    "/a.md",
    "../b.md",
    "/decisions/d-1.md",
    "https://e.x/a?b#c",
    "#p",
    "/a%20b/c%2Fd.md",
    "/%2e%2e/x",
    "",
    "//x/y",
)
LINKS += (
    "/x/",
    "/episodes/a1.jsonl#3",
    "C:\\x",
    "./z.md",
    "/facts/x%2dy.md",
    "/facts/x-y.md",
    "all queries in X",
    "../t/",
)
STATUS = ("draft", "stable", "deprecated", "x", None, "")
NOTHING: tuple[Any, ...] = (None, "", [], {})
STATUS_OF_ITS_OWN = ("status", "x-agent-memory-status")  # which says less if nobody has confirmed it
OWN = ("assumed", "confirmed", "disputed", "superseded", "withdrawn", "archived", "zzz", None)


def anything(dice: random.Random) -> dict[str, Any]:
    """The fields of a file, some of which make sense."""

    def some(**ways: Callable[[], Any]) -> dict[str, Any]:
        return {name.replace("__", "-"): way() for name, way in ways.items() if dice.random() < 0.6}

    def signed() -> dict[str, Any]:
        return some(by=lambda: dice.choice(WHO), at=lambda: dice.choice(TIMES))

    def source() -> dict[str, Any]:
        return some(resource=lambda: dice.choice(LINKS), title=lambda: dice.choice((None, "t", "")))

    def several(way: Callable[[], Any]) -> Any:
        return way() if dice.random() < 0.3 else [way() for _ in range(dice.randrange(3))]

    return {"type": dice.choice(("Decision", "Fact", "Q&A", "Rule", "playbook"))} | some(
        title=lambda: dice.choice(("T", None, "", "a: b")),
        status=lambda: dice.choice(STATUS),
        superseded_by=lambda: dice.choice(LINKS),
        generated=signed,
        verified=lambda: several(signed),
        sources=lambda: several(source),
        tags=lambda: dice.choice(("a", ["a", "b"], [], None, [1])),
        stale_after=lambda: dice.choice(TIMES),
        x__agent__memory__status=lambda: dice.choice(OWN),
        x__foo=lambda: dice.choice((None, "", [], 0, False, {"a": [None]})),
    )


def said(value: Any, at: str) -> Any:
    """What a field says, however it is written: nothing in it that is empty, and one thing alone is no list."""
    if isinstance(value, dict):
        value = {name: each for name, each in value.items() if name != "x-agent-memory-kind"}  # which is added
        for name in {"resource", "superseded_by"} & value.keys():  # which may start from where the file is
            value[name] = urljoin(quote(at), value[name]) if value[name] else None
        return {name: found for name, each in value.items() if (found := said(each, at)) not in NOTHING}
    if isinstance(value, list):
        full = [found for each in value if (found := said(each, at)) not in NOTHING]
        return full[0] if len(full) == 1 else full
    return value


def test_a_file_from_elsewhere_is_refused_or_kept_as_it_is() -> None:
    """Nobody is trusted more or less than before, and nothing is lost.  What can be read can be written again."""
    dice, seen = random.Random(5), Counter[str]()
    for _ in range(6000):
        fields, at = anything(dice), dice.choice(("/other/x-y.md", "/decisions/d-1.md", "/play books/Read me.md"))
        text = okf.write(fields, body := dice.choice(("", "x\ny", "\n\nq\n", "---\n")))
        try:
            found = files.read(text, at)
        except okf.NotRead:
            seen["refused"] += 1
            continue
        again = files.write(found, at)
        assert files.read(again, at) == found, text
        after, body_after = okf.read(again)
        assert TRUST[okf.tier(after)] == TRUST[okf.tier(fields)], (text, again)
        assert found.status != "confirmed" or TRUST[okf.tier(after)], text
        before, now = said(fields, at), said(after, at)
        gone = {name for name in before if name not in STATUS_OF_ITS_OWN and now.get(name) != before[name]}
        assert not gone and body_after.strip("\n") == body.strip("\n"), (gone, text, again)
        assert not before.keys() - now.keys(), (text, again)
        seen[found.status] += 1
    assert min(seen["refused"], seen["confirmed"], seen["withdrawn"], seen["superseded"]) >= 5, seen


PARTS: tuple[str, ...] = (
    *' \t\n-"\\[{:#`*|=T0/<!&é\u3000\x00_a',
    "- ",
    "a-",
    "a.",
    '","',
    "[{",
    ": ",
    "a: ",
    'a="',
    "--a-",
    "0.",
    "://",
    "a@",
    "../",
)
PARTS += ("\n- ", '\\"', "key=", "A1", "x-")
AROUND: tuple[tuple[str, str], ...] = (
    ("", ""),
    ("---\ntype: ", "!\n---\n"),
    ("---\ntype:", "!\n"),
    ("---\ntype: A\n", ": 1\n---\n"),
)
AROUND += (
    ("---\ntype: A\ntitle: ", "!\n---\n"),
    ('---\ntype: A\ntitle: "', "\n---\n"),
    ("---\ntype: A\nsources: ", "\n"),
)
AROUND += (("---\ntype: A\nx-agent-memory-", "!: 1\n---\n"), ("---\ntype: A\n---\n", "!"), ('{"a": "', "!"))
READERS: dict[str, Callable[[str], Any]] = {
    "a file": lambda text: files.read(text, "/a.md"),
    "JSON": wire.loads,
    "a title": lambda text: wire.named(text, "x"),
    "what is copied": export._plain,
    "the list of vendors": lambda text: project.vendors(text, date(2026, 12, 22)),
    "an id": entry.is_id,
    "a time": okf.moment,
}


@pytest.mark.parametrize("reader", READERS)
def test_no_text_takes_long(reader: str) -> None:
    """A text of others is read with every call, and one that takes a minute would stop all of them."""
    slowest = (0.0, "")
    for part in PARTS:
        for before, after in AROUND:
            text = before + part * (100_000 // len(part)) + after
            start = time.perf_counter()
            with contextlib.suppress(ValueError):
                READERS[reader](text)
            slowest = max(slowest, (time.perf_counter() - start, text[:40]))
    assert slowest[0] < 2, slowest
