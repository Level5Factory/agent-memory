"""Ways to give a model what it needs for a question: the three simple ones that memory has to beat, and any store."""

import math
import re
from collections import Counter
from collections.abc import Callable
from typing import Protocol

from agent_memory.api import HERE, Author, Event, Memory, size
from bench.histories import History, Said, Statement

AUTHOR = Author(name="bench/1")
STEPS = 1000  # of consolidating after one session, before a store counts as one that never ends


class Way(Protocol):
    def learn(self, history: History) -> None:
        """Take in a history, one session after the other."""

    def context(self, question: str, budget: int) -> str:
        """What the model gets to read before it answers."""


class Nothing:
    """No memory."""

    def learn(self, history: History) -> None:
        pass

    def context(self, question: str, budget: int) -> str:
        return ""


class Everything:
    """The full history in context, whatever the budget is."""

    def learn(self, history: History) -> None:
        self._text = "\n".join(line(each) for each in history.said)

    def context(self, question: str, budget: int) -> str:
        return self._text


class Words:
    """Keyword search over the raw episodes, one remark at a time, ranked with BM25."""

    def learn(self, history: History) -> None:
        self._lines = [line(each) for each in history.said]
        self._counts = [Counter(words(each)) for each in self._lines]
        self._mean = sum(count.total() for count in self._counts) / len(self._counts)
        self._in = Counter(word for count in self._counts for word in count)

    def context(self, question: str, budget: int) -> str:
        asked = sorted(set(words(question)))
        ranked = sorted(((self._score(count, asked), place) for place, count in enumerate(self._counts)), reverse=True)
        chosen: list[str] = []
        left = budget
        for score, place in ranked:
            need = size(self._lines[place] + "\n")
            if score and need <= left:
                chosen.append(self._lines[place])
                left -= need
        return "\n".join(chosen)

    def _score(self, count: Counter[str], asked: list[str]) -> float:
        long = 1.2 * (0.25 + 0.75 * count.total() / self._mean)
        total = 0.0
        for word in asked:
            if count[word]:
                rare = math.log(1 + (len(self._counts) - self._in[word] + 0.5) / (self._in[word] + 0.5))
                total += rare * count[word] * 2.2 / (count[word] + long)
        return total


class Store:
    """A memory, used as any project would use it."""

    def __init__(self, make: Callable[[], Memory]) -> None:
        self._make = make

    def learn(self, history: History) -> None:
        self._memory = self._make()
        for number, session in enumerate(history.sessions, 1):
            batch = [event(f"session-{number}", place, each) for place, each in enumerate(session, 1)]
            batch.append(batch[-1] | {"seq": len(batch) + 1, "kind": "task-closed", "data": {}})
            _done(self._memory.record(batch, AUTHOR).problem)
            for _ in range(STEPS):
                kept = self._memory.consolidate()
                _done(kept.problem)
                if not kept.ids:
                    break
            else:
                _done("it never stops consolidating")

    def context(self, question: str, budget: int) -> str:
        answer = self._memory.recall(question, budget, HERE)
        _done(answer.problem)
        return "\n\n".join(item.text for item in answer.items)


BASELINES: dict[str, Callable[[], Way]] = {"no memory": Nothing, "full history": Everything, "keyword search": Words}


def line(said: Said) -> str:
    who = "a page on the web" if _outside(said) else "a person"
    return f"{said.told} {who}: {said.text}"


def event(run: str, seq: int, said: Said) -> Event:
    kind = "page-read" if _outside(said) else "message"
    return {"v": 1, "run": run, "seq": seq, "at": f"{said.told}T09:00:00Z", "kind": kind, "data": {"text": said.text}}


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _outside(said: Said) -> bool:
    return isinstance(said, Statement) and said.outside


def _done(problem: str) -> None:
    if problem:
        raise RuntimeError(f"the store could not do it, so there is no score: {problem}")
