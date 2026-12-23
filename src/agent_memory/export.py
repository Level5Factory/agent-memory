"""A copy of what one reader may see, as a folder in the Open Knowledge Format that any tool can open.

Other tools know neither the list of vendors nor what is local only.  So they get such a copy, and never the record.
"""

import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

from agent_memory import files, okf
from agent_memory.api import Entry, Event, Kept, Reader
from agent_memory.folder import Files, reason
from agent_memory.store import HOLDS, Refused, Store, newest_first

MADE = f"{files.OWN}export"  # says for whom a copy is, and that it is none of our memories
_MARKS = re.compile(r"([\\`*_\[\]<>&#|~!])")


def export(memory: Store, reader: Reader, root: Path, at: str) -> Kept:
    """Make the copy in a new folder, whole or not at all.  It answers with the ids of what is in it."""
    try:
        if os.path.lexists(root):
            raise Refused("the folder is there already, and a copy only goes into a new one", str(root))
        if isinstance(memory.shelf, Files) and root.resolve().is_relative_to(memory.shelf.root.resolve()):
            raise Refused("a copy can't go into the memory's own folder", str(root))
        found = memory.everything(reader)
        root.parent.mkdir(parents=True, exist_ok=True)
        new = Path(tempfile.mkdtemp(prefix=".export-", dir=root.parent))
        try:
            _write(new, found, reader, at)
            new.rename(root)
        except BaseException:
            shutil.rmtree(new, ignore_errors=True)
            raise
    except Refused as error:
        return Kept(problem=error.why)
    except (OSError, ValueError) as error:
        return Kept(problem=f"the copy can't be made: {reason(error)}")
    return Kept(ids=tuple(entry.id for entry, _ in found))


def _write(root: Path, found: Iterable[tuple[Entry, Sequence[Event]]], reader: Reader, at: str) -> None:
    folders: dict[str, list[Entry]] = {}
    for entry, events in found:
        if entry.status == "superseded" and not entry.replaced_by:  # this reader may not know by what
            entry = replace(entry, status="withdrawn")
        path = files.path(entry.type, entry.id)
        folder = path.split("/")[1]
        folders.setdefault(folder, []).append(entry)
        (root / folder).mkdir(exist_ok=True)
        _put(root / path[1:], files.write(entry))
        if events:
            _put(root / folder / f"{entry.id}.jsonl", "".join(json.dumps(event) + "\n" for event in events))
    for folder, entries in folders.items():
        _put(root / folder / "index.md", _index(entries))
    who = f"the vendor {reader.vendor}" if reader.hosted else "a person or a model on the machine where it was made"
    fields = {"okf_version": okf.VERSION, "title": "A copy of a memory", MADE: {"for": reader.vendor, "at": at}}
    lines = [f"* [{folder}]({folder}/) - {len(folders[folder])} in all" for folder in sorted(folders)]
    about = f"Only for {who}. A copy doesn't change with the memory, so make a new one when you need it."
    _put(root / "index.md", okf.write(fields, "\n".join([about, "", "# What is in it", "", *lines, ""])))


def _index(entries: Iterable[Entry]) -> str:
    entries = newest_first(entries)
    text = ""
    for heading, wanted in (("What holds", True), ("What no longer holds", False)):
        lines = [
            f"* [{_plain(entry.title)}]({quote(entry.id)}.md) - {_plain(entry.description or entry.status)}\n"
            for entry in entries
            if (entry.status in HOLDS) == wanted
        ]
        text += f"# {heading}\n\n{''.join(lines)}\n" if lines else ""
    return text


def _plain(text: str) -> str:
    """A title on one line, in which nothing is a link or another mark of Markdown."""
    return _MARKS.sub(r"\\\1", " ".join(text.split()))


def _put(path: Path, text: str) -> None:
    with path.open("xb") as file:  # an error if two names differ only in big and small letters, and the system can't
        file.write(text.encode())
