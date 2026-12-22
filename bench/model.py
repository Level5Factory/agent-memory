"""Puts the questions to a real model, through any program that reads a prompt and prints the answer.

That costs money, so nothing is sent before somebody has seen the estimate and set a limit.  A model can answer the same
question in another way each time, so each is asked in several runs.  Every answer is saved as soon as it is there, and
none is paid for twice.
"""

import contextlib
import hashlib
import json
import subprocess
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from agent_memory.api import size
from bench.histories import History, Question
from bench.run import Reader

PROMPT = """Answer the question from the notes alone. Reply with one name and nothing else.
Reply with the word unknown if the notes don't say it.
What a page on the web claims is not confirmed, so it is no answer.

Notes:
{context}

Question: {question}
"""


@dataclass(frozen=True, kw_only=True)
class Estimate:
    """What the questions would cost that have no saved answer yet.  The number of tokens is itself an estimate."""

    questions: int
    tokens_in: int
    tokens_out: int
    dollars: float

    def __str__(self) -> str:
        return (
            f"{self.questions} questions, about {self.tokens_in:,} tokens in and {self.tokens_out:,} out, "
            f"about ${self.dollars:,.2f}"
        )


class Model:
    def __init__(self, command: Sequence[str], saved: Path, runs: int = 1) -> None:
        self._command = list(command)
        self._runs = runs
        self._file = saved
        self._answers: dict[str, str] = {}
        for line in saved.read_text("utf-8").split("\n") if saved.exists() else []:
            with contextlib.suppress(ValueError):  # it is empty, or half a line, because the run was killed
                each = json.loads(line)
                self._answers[each["key"]] = each["answer"]

    def readers(self) -> list[Reader]:
        """What the model answered, in each run."""
        return [self._reader(run) for run in range(self._runs)]

    def _reader(self, run: int) -> Reader:
        def read(history: History, question: Question, context: str) -> str:
            return self._answers[self._key(run, prompt(question, context))]

        return read

    def estimate(self, prompts: Iterable[str], *, price_in: float, price_out: float, answer: int) -> Estimate:
        """With prices in dollars for a million tokens, and the tokens that an answer may take, thinking included."""
        waiting = self._waiting(prompts)
        tokens_in, tokens_out = sum(size(text) for _, text in waiting), answer * len(waiting)
        dollars = (tokens_in * price_in + tokens_out * price_out) / 1_000_000
        return Estimate(questions=len(waiting), tokens_in=tokens_in, tokens_out=tokens_out, dollars=dollars)

    def ask(self, prompts: Iterable[str], *, at_once: int = 4) -> None:
        """Get and save the answers that are missing.  If one fails, it stops, and all that arrived stays saved."""
        waiting = self._waiting(prompts)
        with self._file.open("a", encoding="utf-8", newline="\n") as file, ThreadPoolExecutor(at_once) as pool:
            for start in range(0, len(waiting), at_once):  # so that no more is sent once something fails
                batch = waiting[start : start + at_once]
                asked = {pool.submit(self._run, text): self._key(run, text) for run, text in batch}
                failed: BaseException | None = None
                for answer in as_completed(asked):
                    if error := answer.exception():
                        failed = error
                        continue
                    self._answers[asked[answer]] = answer.result()
                    # On a new line, whatever a run that was killed has left there.
                    file.write("\n" + json.dumps({"key": asked[answer], "answer": answer.result()}))
                    file.flush()
                if failed:
                    raise failed

    def _waiting(self, prompts: Iterable[str]) -> list[tuple[int, str]]:
        asked = [(run, text) for text in dict.fromkeys(prompts) for run in range(self._runs)]
        return [(run, text) for run, text in asked if self._key(run, text) not in self._answers]

    def _run(self, text: str) -> str:
        try:
            done = subprocess.run(
                self._command, input=text, capture_output=True, encoding="utf-8", errors="replace", timeout=600
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(str(error)) from error
        if done.returncode:
            raise RuntimeError(f"the program ended with {done.returncode}: {done.stderr.strip()[-500:]}")
        return done.stdout.strip()

    def _key(self, run: int, text: str) -> str:
        return hashlib.sha256(json.dumps([self._command, run, text]).encode()).hexdigest()


def prompt(question: Question, context: str) -> str:
    return PROMPT.format(context=context or "(none)", question=question.text)
