"""python -m bench.outside FILE: does a memory find the text that answers a question from outside?

The judge's histories are invented here, and so are its questions.  This reads questions and texts from a file in the
format of SQuAD, which QuAC has too.  No such file is in this repository.  Nothing in them changes with time, so this
says how well a search finds a text, and nothing about facts that no longer hold.
"""

import argparse
import functools
import json
import random
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from agent_memory import folder
from bench.histories import START, History, Remark
from bench.ways import Store, Way, Words

LONG = 400  # characters of a piece, about as much as somebody says at once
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


def _place(question: dict[str, Any]) -> int | None:
    """Where the first answer is.  None if the text has none."""
    given = question.get("orig_answer") or next(iter(question["answers"]), None)
    return None if not given or given["text"] == "CANNOTANSWER" else int(given["answer_start"]) + 1


def _at(parts: Sequence[tuple[int, str]], place: int) -> str:
    return next(text for start, text in reversed(parts) if start < place)


def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.outside", description=__doc__.split("\n")[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--title", action="store_true", help="put the title of the article before each question")
    parser.add_argument("--budget", type=int, nargs="+", default=[500, 1000], help="tokens (default: 500 and 1000)")
    parser.add_argument("--questions", type=int, default=2000, help="ask so many, drawn by chance (default: 2000)")
    given = parser.parse_args(arguments)
    history, asked = read(given.file, title=given.title)
    asked = random.Random(1).sample(asked, min(given.questions, len(asked)))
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
