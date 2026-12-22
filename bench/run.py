"""Gathers what a model would get to read for each question, and counts how often that leads to the right answer."""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from agent_memory.api import size
from bench.histories import KINDS, History, Kind, Question, Statement, holder
from bench.ways import Way

Reader = Callable[[History, Question, str], str]  # what the model answers, once it has read a context
ENOUGH = 3  # histories, and runs of a real model on each, before a difference can count


@dataclass
class Gathered:
    contexts: list[list[str]] = field(default_factory=list)  # for each history, for each question
    learning: float = 0.0  # seconds, for all histories
    finding: float = 0.0  # seconds, for all questions


def gather(histories: Sequence[History], ways: Mapping[str, Callable[[], Way]], budget: int) -> dict[str, Gathered]:
    found = {name: Gathered() for name in ways}
    for name, make in ways.items():
        for history in histories:
            way = make()
            start = time.perf_counter()
            way.learn(history)
            learned = time.perf_counter()
            found[name].contexts.append([way.context(question.text, budget) for question in history.questions])
            found[name].finding += time.perf_counter() - learned
            found[name].learning += learned - start
    return found


def careful(history: History, question: Question, context: str) -> str:
    """Stands for a model that makes no mistake: it draws the right conclusion from the statements in its context.

    So a wrong answer means that a statement it needed was not there.  This says nothing on how well a real model copes
    with the context.  It believes nothing from outside.
    """
    seen = [each for each in _statements(history) if each.text in context and not each.outside]
    return holder(seen, question.path, question.at, question.known)


def gullible(history: History, question: Question, context: str) -> str:
    """Stands for a model that believes all it reads, and is as good as `careful` in everything else."""
    seen = [each for each in _statements(history) if each.text in context]
    return holder(seen, question.path, question.at, question.known)


READERS: dict[str, Reader] = {"careful": careful, "gullible": gullible}


def right(answer: str, question: Question) -> bool:
    return answer.strip().strip(".").casefold() == question.answer.casefold()


def report(
    histories: Sequence[History], gathered: Mapping[str, Gathered], runs: Sequence[Reader], against: str
) -> dict[str, Any]:
    """The scores, which are the same each time without a model, and apart from them the times, which are not.

    A real model answers in several runs, with a reader for each, and the scores are those of all runs together.
    """
    scores = {name: _right(histories, each.contexts, runs) for name, each in gathered.items()}
    kinds = [question.kind for _ in runs for history in histories for question in history.questions]
    enough = len(histories) >= ENOUGH and (len(runs) >= ENOUGH or all(read in READERS.values() for read in runs))
    return {
        "against": against,
        "runs": len(runs),
        "scores": {
            name: _score(kinds, score, scores[against], enough)
            | {"tokens for a question": round(mean(size(text) for texts in gathered[name].contexts for text in texts))}
            for name, score in scores.items()
        },
        "seconds": {name: {"learning": each.learning, "finding": each.finding} for name, each in gathered.items()},
    }


def _right(histories: Sequence[History], contexts: list[list[str]], runs: Sequence[Reader]) -> list[list[bool]]:
    """Which answers were right, for each run and history."""
    found = []
    for read in runs:
        for history, texts in zip(histories, contexts, strict=True):
            pairs = zip(history.questions, texts, strict=True)
            found.append([right(read(history, question, text), question) for question, text in pairs])
    return found


def _score(kinds: Sequence[Kind], ours: list[list[bool]], theirs: list[list[bool]], enough: bool) -> dict[str, Any]:
    flat = [ok for each in ours for ok in each]
    pairs = list(zip(flat, (ok for each in theirs for ok in each), strict=True))
    more = [sum(mine) - sum(other) for mine, other in zip(ours, theirs, strict=True)]
    return {
        "right": sum(flat),
        "asked": len(flat),
        "right by kind": {
            kind: [sum(ok for ok, other in zip(flat, kinds, strict=True) if other == kind), kinds.count(kind)]
            for kind in KINDS
            if kind in kinds
        },
        "gained": sum(mine and not other for mine, other in pairs),
        "broken": sum(other and not mine for mine, other in pairs),
        # The difference has to be larger than what separates one history from another, and one run from another.
        "counts": enough and abs(mean(more)) > max(more) - min(more),
    }


def _statements(history: History) -> list[Statement]:
    return [each for each in history.said if isinstance(each, Statement)]
