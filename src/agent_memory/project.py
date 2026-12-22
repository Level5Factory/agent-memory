"""A project's memory, as its two settings files say.

memory.toml says where the memory is, and which parts are on.  A part that is not named is off:

    folder = "../orchard-memory"    # a path from this file
    parts = ["decisions", "runs"]
    checks = ["process:tests"]      # that may confirm an entry without a person

agent-policy.toml, beside it, says which AI vendors may receive private data of the project, and on which day a person
checked the terms of the account.  agent-cognition reads the same file:

    [vendors.anthropic]
    checked = 2026-12-22

A mistake in a settings file never opens anything.  The files are looked for in this folder and in those above it in the
same Git repository.  What is around the repository can be another project's, or anybody's.
"""

import os
import re
import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from agent_memory.entry import CHECK, weight
from agent_memory.folder import Files, reason
from agent_memory.policy import PARTS, Policy
from agent_memory.store import Refused, Store

SETTINGS = "memory.toml"
VENDORS = "agent-policy.toml"
SWITCH = "AGENT_MEMORY"  # set to off, for example for a reviewer that has to judge without memory
SHARING = ("private", "sealed")
_VENDOR = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*", re.ASCII)


def memory(start: str | os.PathLike[str] = ".") -> Store:
    """The memory of the project that a folder belongs to.

    It never raises an error.  If there is no memory here, every call answers why.
    """
    try:
        if os.environ.get(SWITCH, "on").strip().casefold() != "on":  # so a misspelt word switches it off, or none
            raise Refused(f"memory is switched off here, with {SWITCH}")
        settings = find(Path(start))
        root, policy = _settings(settings)
        return Store(Files(root), _policy(settings.with_name(VENDORS), policy))
    except Refused as error:
        return Store(_Closed(error.why, error.about), Policy())  # with all parts, so that none seems switched off
    except (OSError, RuntimeError, ValueError) as error:  # RuntimeError is for the home of an unknown user
        return Store(_Closed(f"{SETTINGS} can't be used: {reason(error)}", str(error)), Policy())


def find(start: Path) -> Path:
    """The nearest settings file, in this folder or above it, up to the top of the Git repository.

    Outside of a repository nothing says where the project ends, so only this folder counts.
    """
    folders = [start.resolve(), *start.resolve().parents]
    top = next((place for place, folder in enumerate(folders) if (folder / ".git").exists()), None)
    for folder in folders[: (top or 0) + 1]:
        if (folder / SETTINGS).is_file():
            return folder / SETTINGS
    where = "and no Git repository around it" if top is None else "or above it in this repository"
    raise Refused(f"there is no {SETTINGS} in this folder, {where}", str(folders[0]))


def vendors(text: str, today: date) -> tuple[str, ...]:
    """The vendors that a policy file allows.  A ValueError, and so nobody, if anything in it is not understood."""
    found = _toml(text)
    _known(found, ("vendors",), "the file")
    tables = found.get("vendors", {})
    if not isinstance(tables, dict):
        raise ValueError("vendors is no table")
    allowed = []
    for name, table in tables.items():
        if not _VENDOR.fullmatch(name):
            raise ValueError(f"the vendor {name!r} is not in small letters")
        if not isinstance(table, dict):
            raise ValueError(f"the vendor {name} is no table")
        _known(table, ("checked", "paths"), f"the vendor {name}")  # paths is for agent-cognition alone
        checked = table.get("checked")
        if checked is None:
            continue
        if not isinstance(checked, date) or isinstance(checked, datetime):
            raise ValueError(f"the day on which the vendor {name} was checked is no date, such as 2026-12-22")
        if checked > today + timedelta(days=1):  # it may be tomorrow already where the person is
            raise ValueError(f"the vendor {name} was checked on {checked}, which is still to come")
        allowed.append(name)
    return tuple(allowed)


class _Closed(Files):
    """The shelf of a project without a memory."""

    def __init__(self, why: str, about: str) -> None:
        super().__init__(Path())
        self._why = why, about

    @contextmanager
    def use(self) -> Iterator[None]:
        raise Refused(*self._why)
        yield


def _settings(path: Path) -> tuple[Path, Policy]:
    try:
        found = _toml(path.read_text("utf-8"))
        _known(found, ("folder", "parts", "checks", "sharing"), "the file")
        folder, parts, sharing = found.get("folder"), found.get("parts", []), found.get("sharing", SHARING[0])
        if not isinstance(folder, str) or not folder:
            raise ValueError("it doesn't say in which folder the memory is")
        if not isinstance(parts, list) or not all(isinstance(part, str) and part in PARTS for part in parts):
            raise ValueError(f"parts can only name {', '.join(PARTS)}")
        checks = found.get("checks", [])
        if not isinstance(checks, list) or not all(isinstance(by, str) and weight(by) == 1 for by in checks):
            raise ValueError(f"checks can only name checks, such as {CHECK}tests")
        if sharing not in SHARING:
            raise ValueError(f"sharing can only be {' or '.join(SHARING)}")
    except ValueError as error:
        raise Refused(f"{path.name}: {error}", str(path)) from None
    policy = Policy(parts=tuple(parts), checks=tuple(checks), sealed=sharing == "sealed")
    return path.parent / Path(folder).expanduser(), policy


def _policy(path: Path, policy: Policy) -> Policy:
    """The policy with the list of vendors, or with the reason why there is none."""
    try:
        return replace(policy, vendors=vendors(path.read_text("utf-8"), datetime.now(UTC).date()))
    except FileNotFoundError:
        return replace(policy, why=f"there is no {path.name} beside {SETTINGS}")
    except (OSError, ValueError) as error:
        return replace(policy, why=f"{path.name}: {reason(error)}")


def _toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except RecursionError:
        raise ValueError("it has too many brackets within each other") from None


def _known(found: Mapping[str, Any], names: tuple[str, ...], where: str) -> None:
    if more := sorted(found.keys() - set(names)):
        raise ValueError(f"{where} has the unknown name {', '.join(more)}")
