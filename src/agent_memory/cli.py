"""The command line: every call of memory with JSON in and out, and the MCP server."""

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

from agent_memory import __version__, folder, project, wire
from agent_memory.api import HERE, Action, Answer, Author, Context, Outcome, Preflight, Reader, Settled, Use
from agent_memory.entry import CHECK, PERSON
from agent_memory.export import export
from agent_memory.policy import PARTS
from agent_memory.server import Server
from agent_memory.store import EPISODE, Refused, Store, plain
from agent_memory.sync import sync

DONE, STOP, NOT_DONE = 0, 1, 2
CODES = f"""\
Every answer is JSON, or with --text what a model needs of it, in fewer tokens.
The exit code {DONE} is done, and {NOT_DONE} is not done, or only in part: "problem" says why.
For check, {DONE} is clear, {STOP} is warn, ask or deny, and {NOT_DONE} is not checked. None of them is a permission."""
START = f"""\
Make a memory in a folder, and write {project.SETTINGS} here if there is none.
Put the folder outside of a public repository, because a project's memory is private."""


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    run: Callable[[argparse.Namespace], int] = arguments.run
    try:
        return run(arguments)
    except KeyboardInterrupt:
        return _fail("stopped")
    except (OSError, Refused, ValueError) as error:
        return _fail(str(error))


def _parser() -> argparse.ArgumentParser:
    raw = argparse.RawTextHelpFormatter
    about = "Memory for AI agents that outlives a session."
    parser = argparse.ArgumentParser(prog="agent-memory", description=about, epilog=CODES, formatter_class=raw)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    def add(name: str, run: Callable[[argparse.Namespace], int], help: str, more: str = "") -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=more or help, epilog=CODES, formatter_class=raw)
        command.set_defaults(run=run)
        if name != "init":
            command.add_argument("--project", type=Path, default=Path(), metavar="FOLDER", help="here, unless given")
        return command

    def read(command: argparse.ArgumentParser, text: bool = True) -> None:
        who = command.add_mutually_exclusive_group(required=True)
        who.add_argument("--vendor", help="the vendor of the hosted model that gets to see the answer")
        who.add_argument("--here", action="store_true", help="only a person or a model on this machine sees it")
        if text:
            command.add_argument("--text", action="store_true", help="give the text for a prompt")

    def place(command: argparse.ArgumentParser) -> None:
        about = "a place in the work, such as role=reviewer; can be repeated. Entries for another one stay out"
        command.add_argument(
            "-c", "--context", type=_named, action="append", default=[], metavar="NAME=VALUE", help=about
        )

    def write(command: argparse.ArgumentParser, always: bool = True) -> None:
        about = "the program that writes, such as example-agent/1.0"
        command.add_argument(
            "--author", required=always, default="", help=about if always else f"{about}; --write needs it"
        )
        command.add_argument("--author-vendor", default="", metavar="VENDOR", help="the vendor of its model")
        command.add_argument("--author-model", default="", metavar="MODEL", help="its model")

    command = add("init", _init, "make a new memory for this project", START)
    command.add_argument("folder", type=Path, help="where the memory goes")
    command.add_argument("--title", default="Memory", help="its name")

    command = add("recall", _recall, "find what fits a question or a task")
    command.add_argument("query", help="in plain words")
    command.add_argument("--budget", type=int, default=1000, metavar="TOKENS", help="for all texts together (1000)")
    place(command)
    read(command)

    command = add("standing", _standing, "get all that is confirmed and true now, for the start of every prompt")
    command.add_argument("--budget", type=int, default=2000, metavar="TOKENS", help="for all texts together (2000)")
    place(command)
    read(command)

    command = add("get", _get, "get the entries with an exact key, the one that holds now first")
    command.add_argument("key")
    read(command)

    command = add("explain", _explain, "show an entry with its sources, its history and its use")
    command.add_argument("id")
    read(command)

    command = add("check", _check, "ask whether a rule speaks against an action")
    command.add_argument("tool", help="that the agent is about to use")
    command.add_argument("arguments", nargs="?", help="its arguments; read from the input if it is -")
    read(command)

    command = add("record", _record, "add events to the log of a run; the input has one JSON object on each line")
    command.add_argument("--local-only", action="store_true", help="no hosted model may ever see them")
    write(command)

    fields = "\n".join(f"  {name:<12} {what}" for name, what in wire.GIVEN.items())
    more = f"Suggest an entry. The input is a JSON object with a type, a title, sources, and more if known:\n{fields}"
    write(add("propose", _propose, "suggest an entry, such as a decision", more))

    command = add("settle", _settle, "confirm, dispute or withdraw an entry")
    command.add_argument("id")
    command.add_argument("status", choices=get_args(Settled))
    command.add_argument("--by", required=True, help=f"{PERSON} or {CHECK} and a name, or an agent")

    command = add("feedback", _feedback, "say whether recalled entries helped")
    command.add_argument("outcome", choices=get_args(Outcome))
    command.add_argument("ids", nargs="+", metavar="ID")

    add("consolidate", _consolidate, "work through closed runs, one step at a time, until no ids come back")

    command = add("export", _export, "copy what one reader may see to a new folder, in the Open Knowledge Format")
    command.add_argument("folder", type=Path, help="that is not there yet, outside of a public repository")
    read(command)

    command = add("purge", _purge, "really delete entries and all that cites them; `sync --new-history` does so in Git")
    command.add_argument("ids", nargs="+", metavar="ID")
    command.add_argument("--by", required=True, help=f"{PERSON} and a name")

    command = add("mcp", _mcp, "serve agents over the Model Context Protocol, on the standard input and output")
    command.add_argument("--write", action="store_true", help="let them suggest and dispute entries, and give feedback")
    write(command, always=False)
    place(command)
    read(command, text=False)

    here = "only somebody on this machine sees it"
    command = add("sync", _sync, "save to and load from the branch of a private Git repository that the memory is on")
    command.add_argument("--here", action="store_true", help=f"name the files that make trouble; {here}")
    about = "of the private repository; needed only the first time on a machine, and makes the folder if there is none"
    command.add_argument("--remote", default="", metavar="ADDRESS", help=about)
    about = "which file holds if one was changed in this folder (mine) and elsewhere (theirs), for all such files"
    command.add_argument("--keep", choices=("mine", "theirs"), default="", help=about)
    about = "drop all older versions of the files from the branch, so that what was purged is not in them either"
    command.add_argument("--new-history", action="store_true", help=about)
    about = f"{PERSON} and a name, to drop the history, or with --keep a version that a person or a check has settled"
    command.add_argument("--by", default="", help=about)

    more = "list the files that can't be read, and the entries that contradict each other, for whoever puts them right"
    command = add("problems", _problems, more)
    # Nobody knows what is in a file that can't be read, so no hosted model may get its name.
    command.add_argument("--here", action="store_true", required=True, help=here)
    return parser


def _init(arguments: argparse.Namespace) -> int:
    folder.create(arguments.folder, arguments.title)
    settings = Path(project.SETTINGS)
    there = {"folder": str(arguments.folder), "note": f"{settings} was there already, and is as it was"}
    if os.path.lexists(settings):  # also a link, which could lead anywhere
        return _print(there)
    path = os.path.relpath(arguments.folder) if not arguments.folder.is_absolute() else str(arguments.folder)
    parts = ["decisions", "runs"]
    about = "".join(f"#   {name}: {what}\n" for name, what in PARTS.items())
    place = json.dumps(Path(path).as_posix(), ensure_ascii=False)  # TOML doesn't take JSON's escapes for all letters
    text = f"folder = {place}\n\n# What is not named here is off. There are:\n{about}"
    try:
        with settings.open("x", encoding="utf-8") as file:
            file.write(f"{text}parts = {json.dumps(parts)}\n")
    except FileExistsError:  # since a moment ago
        return _print(there)
    return _print({"folder": str(arguments.folder), "settings": str(settings), "parts": parts})


def _recall(arguments: argparse.Namespace) -> int:
    context = _place(arguments)
    answer = _memory(arguments).recall(arguments.query, arguments.budget, _reader(arguments), context=context)
    return _answer(answer, arguments.text)


def _standing(arguments: argparse.Namespace) -> int:
    answer = _memory(arguments).standing(arguments.budget, _reader(arguments), context=_place(arguments))
    return _answer(answer, arguments.text)


def _get(arguments: argparse.Namespace) -> int:
    return _answer(_memory(arguments).get(arguments.key, _reader(arguments)), arguments.text)


def _explain(arguments: argparse.Namespace) -> int:
    return _answer(_memory(arguments).explain(arguments.id, _reader(arguments)), arguments.text)


def _check(arguments: argparse.Namespace) -> int:
    given = sys.stdin.read() if arguments.arguments == "-" else arguments.arguments or ""
    action = Action(tool=arguments.tool, text=given)
    return _answer(_memory(arguments).preflight(action, _reader(arguments)), arguments.text)


def _record(arguments: argparse.Namespace) -> int:
    events = [wire.loads(line) for line in sys.stdin.read().split("\n") if line.strip()]
    return _answer(_memory(arguments).record(events, _author(arguments), local_only=arguments.local_only))


def _propose(arguments: argparse.Namespace) -> int:
    entry = wire.suggested(wire.loads(sys.stdin.read()), _author(arguments), now())
    return _answer(_memory(arguments).propose(entry))


def _settle(arguments: argparse.Namespace) -> int:
    memory = _memory(arguments)

    def about() -> str:
        found = memory.explain(arguments.id, HERE)
        if not found.entry:
            raise Refused(found.problem or f"there is no entry {arguments.id}")
        text = wire.text(replace(found, use=Use()))  # which can change at any time
        return f"{text}\n\nIts events are not shown here." if found.entry.type == EPISODE else text

    _ask_a_person(arguments.by, f"{arguments.status} {arguments.id}", about)
    return _answer(memory.settle(arguments.id, arguments.status, arguments.by, at=now()))


def _feedback(arguments: argparse.Namespace) -> int:
    return _answer(_memory(arguments).feedback(arguments.ids, arguments.outcome))


def _consolidate(arguments: argparse.Namespace) -> int:
    return _answer(_memory(arguments).consolidate())


def _export(arguments: argparse.Namespace) -> int:
    return _answer(export(_memory(arguments), _reader(arguments), arguments.folder, now()))


def _purge(arguments: argparse.Namespace) -> int:
    memory = _memory(arguments)

    def about() -> str:
        return "\n".join(wire.line(entry) for entry in memory.going(arguments.ids))

    _ask_a_person(arguments.by, "delete all of these for good, which is what was named and all that cites it", about)
    return _answer(memory.purge(arguments.ids, arguments.by))


def _mcp(arguments: argparse.Namespace) -> int:
    if arguments.write and not arguments.author.strip():
        raise Refused("--write needs --author with the name of the agent, such as example-agent/1.0")
    if not arguments.write and any((arguments.author, arguments.author_vendor, arguments.author_model)):
        raise Refused("who writes only counts with --write, and without it nothing can be written")
    author = _author(arguments) if arguments.write else None
    context = _place(arguments)
    Server(_memory(arguments), _reader(arguments), author, now, context).serve(sys.stdin, sys.stdout)
    return DONE


def _sync(arguments: argparse.Namespace) -> int:
    memory, keep, by = _memory(arguments), arguments.keep, arguments.by
    if by and not (keep or arguments.new_history):
        raise Refused("--by only counts with --keep or --new-history")

    def ask(what: str, about: str) -> None:
        _ask_a_person(by, what, lambda: about)

    wanted = {"remote": arguments.remote, "keep": keep, "new_history": arguments.new_history}
    return _answer(sync(memory, here=arguments.here, by=by, ask=ask, **wanted))


def _problems(arguments: argparse.Namespace) -> int:
    found = _memory(arguments).problems()
    _print(found)
    return NOT_DONE if found else DONE


def now() -> str:
    return f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}"


def _memory(arguments: argparse.Namespace) -> Store:
    return project.memory(arguments.project)


def _reader(arguments: argparse.Namespace) -> Reader:
    return HERE if arguments.here else Reader(vendor=arguments.vendor)


def _named(text: str) -> tuple[str, str]:
    name, given, value = text.partition("=")
    if not name.strip() or not given:
        raise argparse.ArgumentTypeError(f"{text!r} is not a name, = and a value")
    return name.strip(), value


def _place(arguments: argparse.Namespace) -> Context:
    """A name that is given twice has the values of both."""
    found: dict[str, str] = {}
    for name, value in arguments.context:
        found[name] = f"{found[name]},{value}" if name in found else value
    return found


def _author(arguments: argparse.Namespace) -> Author:
    if _looks_like_a_person(arguments.author):
        raise Refused("an author is a program here, and a person confirms with settle what it wrote")
    return Author(name=arguments.author, vendor=arguments.author_vendor, model=arguments.author_model)


def _looks_like_a_person(name: str) -> bool:
    """Also if it is written in another way, such as Human:Ada, which counts as an agent's name."""
    return name.strip().casefold().startswith(PERSON)


def _ask_a_person(by: str, what: str, about: Callable[[], str]) -> None:
    """What is done in a person's name, that person types.  This stops a mistake, not a program that means to lie.

    Nobody should say yes to an id alone, so they see what it is about, and the yes counts only for that.
    """
    if not _looks_like_a_person(by):
        return
    if not sys.stdin.isatty():
        raise Refused("only that person can do this, in a terminal")
    seen = about()
    print(plain(f"{seen}\n\nAs {by}: {what}\nType yes to do it: "), end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().casefold() != "yes":
        raise Refused("nothing was done")
    if about() != seen:
        raise Refused("nothing was done, because it was changed in the meantime")


def _answer(answer: Answer, as_text: bool = False) -> int:
    if as_text:
        print(wire.text(answer))
    else:
        _print(wire.answer(answer))
    if answer.problem:
        return NOT_DONE
    if isinstance(answer, Preflight) and answer.answer != "clear":
        return STOP
    return DONE


def _print(found: Any) -> int:
    """For a person with a place for each field, and for a program or a model in one short line."""
    print(wire.wide(found) if sys.stdout.isatty() else wire.compact(found))
    return DONE


def _fail(problem: str) -> int:
    print(wire.compact({"problem": problem}), file=sys.stderr)
    return NOT_DONE
