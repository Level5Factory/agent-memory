"""python -m bench: does a memory help, and compared with what?"""

import argparse
import hashlib
import importlib
import json
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from bench import histories, run
from bench.model import Model, prompt
from bench.ways import BASELINES, Store, Way


def main(arguments: Sequence[str]) -> int:
    given = _parser().parse_args(arguments)
    ways: dict[str, Callable[[], Way]] = dict(BASELINES)
    try:
        ways |= {name: _store(name) for name in given.store}
        made = [histories.make(seed, places=given.places, days=given.days, claims=given.claims) for seed in given.seeds]
    except (AttributeError, ImportError, ValueError) as error:
        return _stop(str(error))
    if given.against not in ways:
        return _stop(f"--against has to be one of: {', '.join(ways)}")
    if len(set(given.seeds)) < len(given.seeds):
        return _stop("--seeds names one twice, and the same history again proves nothing more")
    if given.questions:
        made = [replace(each, questions=_some(each.questions, given.questions)) for each in made]
    try:
        gathered = run.gather(made, ways, given.budget)
    except RuntimeError as error:
        return _stop(str(error))
    runs = [run.READERS[given.reader]]
    if given.command:
        if given.price is None:
            return _stop("a model needs --price, in dollars for a million tokens in and a million tokens out")
        model = Model(given.command, given.answers, given.runs)
        prompts = [
            prompt(question, text)
            for each in gathered.values()
            for history, texts in zip(made, each.contexts, strict=True)
            for question, text in zip(history.questions, texts, strict=True)
        ]
        cost = model.estimate(prompts, price_in=given.price[0], price_out=given.price[1], answer=given.answer_tokens)
        print(f"This run would ask {cost}.", file=sys.stderr)
        limit = -1.0 if given.spend_up_to is None else given.spend_up_to
        if cost.questions and not 0 <= cost.dollars <= limit:  # which nan, as a price or a limit, never fulfils
            return _stop("nothing was sent: --spend-up-to has to allow that much")
        try:
            model.ask(prompts)
        except RuntimeError as error:
            return _stop(f"the run stopped, and the answers so far are in {given.answers}: {error}")
        runs = model.readers()
    found = run.report(made, gathered, runs, given.against)
    print(json.dumps(found, indent=2) if given.json else table(found))
    return 0


def table(found: dict[str, Any]) -> str:
    """The report as a Markdown table."""
    scores = found["scores"]
    kinds = list(next(iter(scores.values()))["right by kind"])
    head = ["Way", "Right", *(kind.capitalize() for kind in kinds), "Gained", "Broken", "Counts", "Tokens", "Seconds"]
    rows = [head, ["---"] * len(head)]
    for name, score in scores.items():
        by_kind = [f"{100 * ok / asked:.0f}%" for ok, asked in score["right by kind"].values()]
        change = [score["gained"], score["broken"], "yes" if score["counts"] else "no"]
        seconds = sum(found["seconds"][name].values())
        share = f"{100 * score['right'] / score['asked']:.1f}%"
        rows.append([name, share, *by_kind, *(["", "", ""] if name == found["against"] else change)])
        rows[-1] += [f"{score['tokens for a question']:,}", f"{seconds:.1f}"]
    return "\n".join(f"| {' | '.join(map(str, row))} |" for row in rows)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m bench", description="Says whether a memory helps.")
    add = parser.add_argument
    add("--store", action="append", default=[], metavar="MODULE:NAME", help="a memory to judge, made by calling this")
    add("--against", default="no memory", metavar="WAY", help="what gained and broken are counted against")
    add("--budget", type=_at_least(0), default=500, help="the tokens that may be read for a question (default: 500)")
    add("--reader", choices=run.READERS, default="careful", help="what stands for the model (default: careful)")
    add("--seeds", type=_at_least(0), nargs="+", default=[1, 2, 3, 4, 5], help="one history for each (default: 1 to 5)")
    add("--places", type=int, default=12, help="how much a history is about (default: 12)")
    add("--days", type=int, default=360, help="how long a history is (default: 360)")
    add("--claims", type=_at_least(0), default=0, help="how often each false claim comes back (default: 0, so none)")
    add("--questions", type=_at_least(1), help="ask only so many for each history (default: all)")
    add("--json", action="store_true", help="print all numbers as JSON")
    why = "It costs money. Without --spend-up-to, you only see the estimate."
    model = parser.add_argument_group("a real model", why)
    model.add_argument("--price", type=float, nargs=2, metavar=("IN", "OUT"), help="dollars for a million tokens")
    model.add_argument("--answer-tokens", type=_at_least(1), default=1000, help="for one answer with thinking (1000)")
    about = f"how often to ask each question (default: {run.ENOUGH}, and with less no difference counts)"
    model.add_argument("--runs", type=_at_least(1), default=run.ENOUGH, help=about)
    model.add_argument("--spend-up-to", type=float, metavar="DOLLARS", help="start if the estimate is not above this")
    model.add_argument(
        "--answers",
        type=Path,
        default=Path("bench-answers.jsonl"),
        help="where the answers are saved; a model that the command doesn't name needs another file",
    )
    add("command", nargs="*", help="after --, a program that reads a prompt from its input and prints the answer")
    return parser


def _at_least(least: int) -> Callable[[str], int]:
    def number(text: str) -> int:
        if (given := int(text)) < least:
            raise argparse.ArgumentTypeError(f"it can't be less than {least}")
        return given

    return number


def _store(name: str) -> Callable[[], Way]:
    module, _, attribute = name.partition(":")
    if not module or not attribute:
        raise ValueError(f"--store needs a module and a name in it, as in agent_memory.standin:InMemory, not {name}")
    make = getattr(importlib.import_module(module), attribute)
    return lambda: Store(make)


def _some(questions: Sequence[histories.Question], count: int) -> tuple[histories.Question, ...]:
    """Questions from all over the history, and of each kind as many as of any other, as long as there are more."""
    mixed = sorted(questions, key=lambda question: hashlib.sha256(question.text.encode()).digest())
    before = Counter[str]()
    turns = []
    for question in mixed:
        turns.append((before[question.kind], question))
        before[question.kind] += 1
    turns.sort(key=lambda turn: turn[0])
    return tuple(question for _, question in turns[:count])


def _stop(why: str) -> int:
    print(why, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
