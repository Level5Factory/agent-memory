"""A check of the project's own, which sees what is about to be written and can refuse it.

It is a command that gets JSON on its input, in which an entry has only the fields that say something:

    {"entries": [{"id": "graft-low", "type": "Decision", ...}], "events": {"run-7": [{"seq": 1, ...}]}}

Letters are as they are, in UTF-8, because a check may search all of it for a name without reading the JSON.

If it ends with 0, all of that is written.  With 1 nothing is, and what it prints says why.  Whatever else happens, such
as a command that isn't there, breaks or takes too long, nothing is written either.
"""

import os
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from agent_memory import wire
from agent_memory.api import Entry, Event
from agent_memory.store import Refused, as_line, plain

SECONDS = 10.0  # for one answer; another process that wants to use the memory waits for that long too
LONG = 300  # letters of a reason, which a model may get to read


class Command:
    def __init__(self, command: Sequence[str], folder: Path) -> None:
        """The command runs in the project's folder, and without a shell."""
        self._command = list(command)
        self._folder = folder

    def __call__(self, entries: Sequence[Entry], events: Mapping[str, Sequence[Event]]) -> str:
        """Why this may not be written, or nothing."""
        # No pipes: Windows would wait without end for a command that doesn't read, and whatever the command has started
        # could keep the other one open.
        with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as said:
            given.write(as_line({"entries": wire.data(entries), "events": wire.data(events)}))
            given.seek(0)
            try:
                done = subprocess.run(
                    self._command,
                    cwd=self._folder,
                    env=os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
                    stdin=given,
                    stdout=said,
                    stderr=subprocess.DEVNULL,
                    timeout=SECONDS,
                )
            except subprocess.TimeoutExpired:
                raise Refused(f"the project's own check took longer than {SECONDS:.0f} seconds") from None
            except (OSError, ValueError):
                raise Refused("the project's own check can't be started") from None
            said.seek(0)
            why = " ".join(said.read(8 * LONG).decode("utf-8", "replace").split())
        if done.returncode == 0:
            return ""
        if done.returncode != 1:
            raise Refused(f"the project's own check broke, with exit code {done.returncode}")
        return plain(why[:LONG]) or "the project's own check says no, and doesn't say why"
