"""python -m bench.outside FILE: does a memory find the text that answers a question from outside?

The judge's histories are invented here, and so are its questions.  This reads questions and texts from a file in the
format of SQuAD, which QuAC has too.  Nothing in them changes with time, so this says how well a search finds a text,
and nothing about facts that no longer hold.

With --conversations, FILE is one of LongMemEval.  There each question has many conversations of its own, in which facts
change, and it counts only if something of every turn with a part of the evidence is there to read: twelve words in a
row, because a memory may cut a long turn.  No such file is in this repository.
"""

import argparse
import functools
import json
import random
import re
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TypeVar

from agent_memory import folder
from agent_memory.standin import InMemory
from bench.histories import START, History, Remark
from bench.ways import Store, Way, Words

T = TypeVar("T")
LONG = 400  # characters of a piece, about as much as somebody says at once
RUN = 12  # words in a row, from which one can tell which turn they are from
_SENTENCE = re.compile(r"(?<=[.!?])\s+")

Asked = tuple[str, str]  # a question, and the piece that has the answer


def read(path: Path, *, title: bool = False) -> tuple[History, list[Asked]]:
    """All texts as remarks, with a session for each article.  With `title`, a question begins with that of its article,
    as in QuAC, where it makes no sense without.
    """
    sessions, asked = [], []
    for article in json.loads(path.read_text("utf-8"))["data"]:
        said: list[str] = []
        for paragraph in article["paragraphs"]:
            parts = pieces(paragraph["context"])
            for question in paragraph["qas"]:
                if place := _place(question):
                    before = f"{article['title']}: " if title else ""
                    asked.append((before + question["question"], _at(parts, place)))
            said += [text for _, text in parts]
        sessions.append(tuple(Remark(told=START, text=text) for text in said))
    return History(seed=0, end=START, sessions=tuple(sessions), questions=()), asked


def pieces(text: str) -> list[tuple[int, str]]:
    """The text in pieces of whole sentences, each with the place where it starts."""
    starts = [0, *(found.end() for found in _SENTENCE.finditer(text))]
    found: list[tuple[int, str]] = []
    for start, end in zip(starts, [*starts[1:], len(text)], strict=True):
        if found and end - found[-1][0] <= LONG:
            start = found.pop()[0]
        found.append((start, " ".join(text[start:end].split())))
    return found


def share(way: Way, asked: Sequence[Asked], budget: int) -> float:
    """How many of these questions get the text with their answer to read."""
    return sum(text in " ".join(way.context(question, budget).split()) for question, text in asked) / len(asked)


def conversations(path: Path) -> list[tuple[History, str, list[str]]]:
    """For each question, its conversations, the question itself, and the turns with its evidence.

    A question about what nobody ever said has no evidence to find, so it is left out.
    """
    found = []
    for each in json.loads(path.read_text("utf-8")):
        turns = [[turn for turn in session if turn["content"].strip()] for session in each["haystack_sessions"]]
        evidence = [turn["content"] for session in turns for turn in session if turn.get("has_answer")]
        if not evidence or each["question_id"].endswith("_abs"):
            continue
        days = [datetime.strptime(day.split()[0], "%Y/%m/%d").date() for day in each["haystack_dates"]]
        sessions = tuple(
            tuple(Remark(told=day, text=turn["content"].strip()) for turn in session)
            for day, session in zip(days, turns, strict=True)
            if session
        )
        found.append((History(seed=0, end=max(days), sessions=sessions, questions=()), each["question"], evidence))
    return found


def is_read(turn: str, shown: str) -> bool:
    """Some of this turn is there.  A memory may show only a part of a long one, so a few words in a row are enough."""
    said = turn.split()
    starts = range(0, max(1, len(said) - RUN + 1), RUN)
    return any(" ".join(said[start : start + RUN]) in shown for start in starts)


def all_read(given: tuple[History, str, list[str]], budgets: Sequence[int]) -> list[bool]:
    """Whether a memory gives some of every turn with the evidence to read, for each budget."""
    history, question, evidence = given
    memory = Store(InMemory)
    memory.learn(history)
    shown = [" ".join(memory.context(question, budget).split()) for budget in budgets]
    return [all(is_read(turn, each) for turn in evidence) for each in shown]


def _place(question: dict[str, Any]) -> int | None:
    """Where the first answer is.  None if the text has none."""
    given = question.get("orig_answer") or next(iter(question["answers"]), None)
    return None if not given or given["text"] == "CANNOTANSWER" else int(given["answer_start"]) + 1


def _at(parts: Sequence[tuple[int, str]], place: int) -> str:
    return next(text for start, text in reversed(parts) if start < place)


def _some(asked: Sequence[T], most: int) -> list[T]:
    """So many of the questions, drawn by chance, and always the same ones."""
    if not asked or most < 1:
        raise SystemExit("there is no question with an answer to find")
    return random.Random(1).sample(asked, min(most, len(asked)))


def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.outside", description=__doc__.split("\n")[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--title", action="store_true", help="put the title of the article before each question")
    parser.add_argument("--budget", type=int, nargs="+", default=[500, 1000], help="tokens (default: 500 and 1000)")
    parser.add_argument("--questions", type=int, default=2000, help="ask so many, drawn by chance (default: 2000)")
    parser.add_argument("--conversations", action="store_true", help="the file is one of LongMemEval")
    given = parser.parse_args(arguments)
    if given.conversations:
        talks = conversations(given.file)
        talks = _some(talks, given.questions)
        print(f"{len(talks)} questions, each with conversations of its own", flush=True)
        with ProcessPoolExecutor() as pool:
            read_all = list(pool.map(functools.partial(all_read, budgets=given.budget), talks, chunksize=4))
        shares = [100 * sum(each) / len(talks) for each in zip(*read_all, strict=True)]
        found = (f"{each:.1f}% in {budget} tokens" for each, budget in zip(shares, given.budget, strict=True))
        print(f"memory, some of every turn with the evidence: {', '.join(found)}")
        return 0
    history, asked = read(given.file, title=given.title)
    asked = _some(asked, given.questions)
    print(f"{len(list(history.said))} texts, {len(asked)} questions")
    with TemporaryDirectory(ignore_cleanup_errors=True) as place:
        folder.create(Path(place) / "memory")
        memory = Store(functools.partial(folder.Folder, Path(place) / "memory"))
        ways: dict[str, Way] = {"keyword search": Words(), "memory": memory}
        for name, way in ways.items():
            way.learn(history)
            found = (f"{100 * share(way, asked, budget):.1f}% in {budget} tokens" for budget in given.budget)
            print(f"{name}: {', '.join(found)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
