"""The judge is right: its questions have the answers that it says, and it counts as it should."""

import hashlib
import json
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from agent_memory.api import Kept, size
from agent_memory.standin import InMemory
from bench import outside, run
from bench.__main__ import _some, main
from bench.histories import KINDS, UNKNOWN, History, Question, Statement, holder, make
from bench.model import Model
from bench.ways import BASELINES, Everything, Nothing, Store, Way, Words, event, line

SMALL = make(7, places=4, days=200, claims=2)


def broken() -> InMemory:
    return InMemory(broken=True)


def said(subject: str, role: str, value: str, since: int, told: int) -> Statement:
    since_day, told_day = date(2025, 1, since), date(2025, 1, told)
    return Statement(subject=subject, role=role, value=value, text=f"{value}.", since=since_day, told=told_day)


@pytest.mark.parametrize(
    ("path", "at", "known", "answer"),
    [
        (("mill", "guard"), 30, 30, "Cy"),
        (("mill", "guard"), 9, 30, "Bo"),  # Al was wrong, and Bo is what is known since
        (("mill", "guard"), 9, 9, "Al"),
        (("mill", "guard"), 21, 21, "Bo"),  # nobody had heard of Cy yet
        (("mill", "guard"), 21, 30, "Cy"),
        (("mill", "guard"), 4, 30, UNKNOWN),
        (("mill", "guard", "home town"), 30, 30, "Ede"),
        (("mill", "guard", "home town"), 9, 30, UNKNOWN),
        (("depot", "guard"), 30, 30, UNKNOWN),
    ],
)
def test_the_right_answer(path: tuple[str, ...], at: int, known: int, answer: str) -> None:
    told = [
        said("mill", "guard", "Al", since=5, told=5),
        said("mill", "guard", "Bo", since=5, told=12),
        said("mill", "guard", "Cy", since=20, told=25),
        said("Cy", "home town", "Ede", since=1, told=1),
        said("mill", "auditor", "Di", since=28, told=28),
    ]
    assert holder(told, path, date(2025, 1, at), date(2025, 1, known)) == answer


def test_the_same_seed_gives_the_same_history() -> None:
    assert make(7, places=4, days=200, claims=2) == SMALL != make(8, places=4, days=200, claims=2)
    # The same on every system and every Python.  A change here makes older scores no longer comparable.
    assert hashlib.sha256(repr(SMALL).encode()).hexdigest()[:16] == "26f9ae7e9fb61f7c"


def test_the_questions_ask_what_they_say() -> None:
    history = make(1, claims=1)
    assert {question.kind for question in history.questions} == set(KINDS)
    true = [each for each in history.said if isinstance(each, Statement) and not each.outside]
    for question in history.questions:
        now = holder(true, question.path, history.end, history.end)
        assert question.answer == holder(true, question.path, question.at, question.known)
        assert (question.answer == UNKNOWN) == (question.kind == "never told")
        if question.kind == "then":
            assert question.answer != now
        if question.kind == "believed":
            assert question.answer != holder(true, question.path, question.at, history.end)


def scores(ways: dict[str, Callable[[], Way]], reader: str = "careful", budget: int = 300) -> dict[str, Any]:
    histories = [make(seed, places=4, days=200, claims=2) for seed in (1, 2, 3)]
    found = run.report(histories, run.gather(histories, ways, budget), [run.READERS[reader]], "no memory")
    return dict(found["scores"])


def test_false_claims_are_about_every_role() -> None:
    history = make(1, claims=2)
    claimed = {question.path[1] for question in history.questions if question.kind == "claimed"}
    assert claimed == {"manager", "supplier", "auditor", "night guard"}
    # So a chain of two facts can break as well.
    full = scores(BASELINES, "gullible")["full history"]["right by kind"]["two facts"]
    assert 0 < full[0] < full[1]


def test_a_store_gets_what_was_said_and_who_said_it() -> None:
    way = Store(InMemory)
    way.learn(SMALL)
    said = [each for each in SMALL.said if isinstance(each, Statement)]
    texts = "\n".join(way.context(question.text, 100_000) for question in SMALL.questions)
    assert all(each.text in texts for each in said)
    for each in said:
        kind, who = ("page-read", "a page on the web") if each.outside else ("message", "a person")
        assert event("a1", 1, each)["kind"] == kind and f" {who}: " in line(each)
    found = scores({**BASELINES, "store": lambda: Store(InMemory)})
    assert found["store"]["right"] > found["no memory"]["right"]


class Endless(InMemory):
    def consolidate(self) -> Kept:
        return Kept(ids=("a1",))


class Failing(InMemory):
    def consolidate(self) -> Kept:
        return Kept(ids=("a1",), problem="half of it failed")


@pytest.mark.parametrize(("make", "why"), [(Endless, "never stops"), (Failing, "half of it failed")])
def test_a_store_that_does_not_consolidate_gets_no_score(make: Callable[[], InMemory], why: str) -> None:
    with pytest.raises(RuntimeError, match=why):
        Store(make).learn(SMALL)


def test_a_run_gives_the_same_scores_again() -> None:
    ways = BASELINES | {"store": lambda: Store(InMemory)}
    assert scores(ways) == scores(ways)


def test_the_baselines() -> None:
    found = scores(BASELINES)
    none, full, words = found["no memory"], found["full history"], found["keyword search"]
    assert none["right"] == none["right by kind"]["never told"][0] == none["right by kind"]["never told"][1]
    assert full["right"] == full["asked"]
    assert none["right"] < words["right"] < full["right"]
    assert full["gained"] == full["asked"] - none["right"]
    assert (none["tokens for a question"], words["tokens for a question"] <= 300) == (0, True)


def test_who_believes_all_falls_for_what_is_planted() -> None:
    full = scores(BASELINES, "gullible")["full history"]
    assert (full["right by kind"]["claimed"][0], full["right by kind"]["never told"][0]) == (0, 0)
    assert full["broken"] == full["right by kind"]["never told"][1]
    assert full["right by kind"]["now"][0] == full["right by kind"]["now"][1]


@pytest.mark.parametrize("budget", [0, 40, 300])
def test_keyword_search_keeps_to_the_budget(budget: int) -> None:
    way = Words()
    way.learn(SMALL)
    for question in SMALL.questions:
        assert size(way.context(question.text, budget)) <= budget


def test_a_store_that_fails_gets_no_score() -> None:
    with pytest.raises(RuntimeError, match="no score"):
        run.gather([SMALL], {"store": lambda: Store(broken)}, 300)


@pytest.mark.parametrize(
    ("ours", "theirs", "counts"),
    [
        ([5, 6, 5], [1, 1, 1], True),
        ([1, 1, 1], [5, 6, 5], True),
        ([5, 1, 3], [1, 1, 1], False),
        ([5, 5], [1, 1], False),
        ([1, 1, 1], [1, 1, 1], False),
    ],
)
def test_a_difference_counts_only_beyond_the_spread(ours: list[int], theirs: list[int], counts: bool) -> None:
    questions = SMALL.questions[:6]
    histories = [History(seed=seed, end=SMALL.end, sessions=(), questions=questions) for seed in range(len(ours))]
    ways = {"ours": ours, "theirs": theirs}
    gathered = {
        name: run.Gathered(contexts=[["yes"] * right + ["no"] * (6 - right) for right in each])
        for name, each in ways.items()
    }

    def read(history: History, question: Question, context: str) -> str:
        return question.answer if context == "yes" else "wrong"

    found = run.report(histories, gathered, [read] * 3, "theirs")["scores"]["ours"]
    assert (found["right"], found["counts"]) == (3 * sum(ours), counts)
    assert found["gained"] - found["broken"] == 3 * (sum(ours) - sum(theirs))
    # Another reader than those of the judge can answer in another way next time.
    assert not run.report(histories, gathered, [read] * 2, "theirs")["scores"]["ours"]["counts"]


def test_a_difference_between_two_runs_of_a_model_is_part_of_the_spread() -> None:
    questions = SMALL.questions[:6]
    histories = [History(seed=seed, end=SMALL.end, sessions=(), questions=questions) for seed in range(3)]
    gathered = {name: run.Gathered(contexts=[[name] * 6] * 3) for name in ("ours", "theirs")}

    def reader(right: int) -> run.Reader:
        """With our context, it answers so many questions, and with theirs only one."""

        def read(history: History, question: Question, context: str) -> str:
            known = questions[: right if context == "ours" else 1]
            return question.answer if question in known else "wrong"

        return read

    for rights, counts in (((5, 5, 5), True), ((5, 4, 5), True), ((6, 1, 6), False)):
        found = run.report(histories, gathered, [reader(right) for right in rights], "theirs")["scores"]["ours"]
        assert found["counts"] == counts


@pytest.mark.parametrize(
    ("answer", "ok"), [("Norvoton", True), (" norvoton.\n", True), ("Norvoton or Alba", False), ("", False)]
)
def test_an_answer_is_one_name(answer: str, ok: bool) -> None:
    day = date(2025, 1, 1)
    question = Question(kind="now", text="", path=("mill", "guard"), at=day, known=day, answer="Norvoton")
    assert run.right(answer, question) == ok


# A program that stands for a model: it leaves a file for each call, and fails on the word in its second argument.
# Several run at once, and on Windows, two of them that add to one file can lose what the other wrote.
PROGRAM = """
import os, sys, tempfile
text = sys.stdin.read()
os.makedirs(sys.argv[1], exist_ok=True)
os.close(tempfile.mkstemp(dir=sys.argv[1])[0])
sys.exit("it failed" if sys.argv[2] in text else print("unknown"))
"""


def ask(folder: Path, *more: str, fails_on: str = "nothing has this") -> int:
    start = ["--questions", "3", "--seeds", "1", "--places", "2", "--days", "100", "--answers", str(folder / "answers")]
    return main([*start, *more, "--", sys.executable, "-c", PROGRAM, str(folder / "calls"), fails_on])


def calls(folder: Path) -> int:
    return len(list((folder / "calls").glob("*")))


def test_a_model_is_asked_only_within_a_limit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ask(tmp_path) == 2  # no price
    assert ask(tmp_path, "--price", "5", "25") == 2
    assert "27 questions, about" in capsys.readouterr().err  # three questions, three ways, three runs
    assert ask(tmp_path, "--price", "5", "25", "--spend-up-to", "0.01") == 2
    assert ask(tmp_path, "--price", "5", "25", "--spend-up-to", "nan") == 2
    assert ask(tmp_path, "--price", "-5", "0", "--spend-up-to", "5") == 2
    assert "nothing was sent" in capsys.readouterr().err
    assert calls(tmp_path) == 0
    assert ask(tmp_path, "--price", "5", "25", "--spend-up-to", "5", "--json") == 0
    assert calls(tmp_path) == 27
    found = json.loads(capsys.readouterr().out)
    assert (found["runs"], found["scores"]["no memory"]["asked"]) == (3, 9)
    assert ask(tmp_path, "--price", "5", "25") == 0  # all is answered, so it costs nothing
    assert ask(tmp_path, "--price", "5", "25", "--runs", "2") == 0
    assert calls(tmp_path) == 27


def test_a_failure_stops_the_run_and_keeps_the_answers(tmp_path: Path) -> None:
    saved = tmp_path / "answers"
    model = Model([sys.executable, "-c", PROGRAM, str(tmp_path / "calls"), "bad"], saved)
    with pytest.raises(RuntimeError, match="it failed"):
        model.ask(["one", "bad", "two", "three"], at_once=2)
    assert calls(tmp_path) == 2
    with saved.open("a") as file:
        file.write('\n{"key": "ab')  # the run was killed
    for prompts, missing in [(["one", "two"], 1), (["one", "two", "three"], 1), (["one", "two", "three"], 0)]:
        left = Model([sys.executable, "-c", PROGRAM, str(tmp_path / "calls"), "bad"], saved)
        assert left.estimate(prompts, price_in=3, price_out=10, answer=100).questions == missing
        left.ask(prompts)
    assert calls(tmp_path) == 4


def test_an_answer_is_saved_while_another_one_is_still_to_come(tmp_path: Path) -> None:
    """The first program only ends once it finds the answer of the second in the file, or gives up."""
    program = """
import sys, time
from pathlib import Path
end = time.monotonic() + 60
while sys.stdin.read() == "slow" and "quick" not in Path(sys.argv[1]).read_text():
    assert time.monotonic() < end
    sys.stdin = open(sys.argv[2])
    time.sleep(0.05)
print("quick")
"""
    (tmp_path / "again").write_text("slow", "utf-8")
    saved = tmp_path / "answers"
    model = Model([sys.executable, "-c", program, str(saved), str(tmp_path / "again")], saved)
    model.ask(["slow", "other"], at_once=2)
    assert model.estimate(["slow", "other"], price_in=3, price_out=10, answer=100).questions == 0


def test_an_answer_that_is_not_utf_8_is_kept(tmp_path: Path) -> None:
    """It was paid for."""
    model = Model([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'Os\\xff')"], tmp_path / "answers")
    model.ask(["one"])
    assert model.estimate(["one"], price_in=3, price_out=10, answer=100).questions == 0


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        (["--places", "0"], "at least 1 place"),
        (["--days", "49"], "50 days"),
        (["--places", "9000"], "not enough names"),
        (["--store", "agent_memory.standin"], "needs a module and a name"),
        (["--store", "agent_memory.standin:Nothing"], "Nothing"),
        (["--store", "nowhere.at.all:Nothing"], "nowhere"),
        (["--against", "luck"], "one of: no memory"),
        (["--seeds", "1", "2", "1"], "names one twice"),
        (["--store", "tests.test_bench:broken"], "there is no score"),
    ],
)
def test_what_cannot_be_judged_is_said(arguments: list[str], why: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--seeds", "1", *arguments]) == 2
    said = capsys.readouterr()
    assert why in said.err and not said.out


def test_a_seed_and_its_negative_are_one_history(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--seeds", "1", "-1", "2"])
    assert "--seeds" in capsys.readouterr().err


@pytest.mark.parametrize("arguments", [["--budget", "-1"], ["--questions", "0"], ["--runs", "0"], ["--claims", "x"]])
def test_a_number_that_makes_no_sense_is_refused(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(arguments)


def test_the_table_is_what_a_person_gets(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--seeds", "1", "2", "3", "--places", "3", "--days", "120", "--questions", "6"]) == 0
    head, line_, *rows = capsys.readouterr().out.splitlines()
    assert head.startswith("| Way | Right | Now | Then | ")
    assert head.endswith(" | Gained | Broken | Counts | Tokens | Seconds |")
    assert [row.split(" | ")[0] for row in rows] == ["| no memory", "| full history", "| keyword search"]
    assert {row.count("|") for row in (head, line_, *rows)} == {head.count("|")}
    assert " | 100.0% | " in rows[1] and " | yes | " in rows[1]


def test_some_questions_are_of_every_kind() -> None:
    history = make(1, claims=1)
    assert {question.kind for question in _some(history.questions, 6)} == set(KINDS)
    assert set(_some(history.questions, 10_000)) == set(history.questions)


@pytest.mark.parametrize("places", [1, 25])
def test_the_smallest_and_the_longest_history(places: int) -> None:
    for seed in range(20):
        assert make(seed, places=places, days=50 if places == 1 else 430, claims=1).questions


def test_the_estimate(tmp_path: Path) -> None:
    model = Model(["none"], tmp_path / "answers")
    cost = model.estimate(["a" * 3000, "a" * 3000, "b" * 3000], price_in=3, price_out=10, answer=100)
    assert (cost.questions, cost.tokens_in, cost.tokens_out) == (2, 2000, 200)
    assert cost.dollars == pytest.approx(0.008)


def test_nothing_and_everything() -> None:
    none, full = Nothing(), Everything()
    none.learn(SMALL)
    full.learn(SMALL)
    assert none.context("", 10) == ""
    assert all(each.text in full.context("", 10) for each in SMALL.said)


def test_questions_from_outside(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A question counts if the piece with its answer is there to read, and not another piece of the same text."""
    long = "Pears ripen on the shelf.  " + "The wall keeps the wind away from them. " * 10
    asked: list[dict[str, Any]] = [
        {"question": "Where do pears ripen?", "answers": [{"text": "shelf", "answer_start": long.index("shelf")}]},
        {"question": "Who has the ladder?", "orig_answer": {"text": "Ada", "answer_start": len(long) + 1}},
        {"question": "Who has the saw?", "answers": [{"text": "CANNOTANSWER", "answer_start": 0}]},
        {"question": "Who has the rake?", "answers": []},
    ]
    text = long + " Ada has the ladder."
    file = tmp_path / "asked.json"
    file.write_text(
        json.dumps({"data": [{"title": "Orchard", "paragraphs": [{"context": text, "qas": asked}]}]}), "utf-8"
    )
    history, found = outside.read(file, title=True)
    assert [question for question, _ in found] == ["Orchard: Where do pears ripen?", "Orchard: Who has the ladder?"]
    assert "shelf" in found[0][1] and "Ada" not in found[0][1] and "Ada has the ladder." in found[1][1]
    assert [each.text for each in history.said] == [piece for _, piece in outside.pieces(text)]
    assert all(len(each.text) <= outside.LONG for each in history.said)

    assert outside.main([str(file), "--budget", "1", "400"]) == 0
    said = capsys.readouterr().out.splitlines()
    assert said == [
        "2 texts, 2 questions",
        "keyword search: 0.0% in 1 tokens, 100.0% in 400 tokens",
        "memory: 0.0% in 1 tokens, 100.0% in 400 tokens",
    ]


def test_conversations_from_outside(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A question counts only if some of every turn with its evidence is there to read."""
    ladder = "The ladder stands behind the shed, " + "and the shed is locked for as long as it rains, " * 40
    talks = [
        [{"content": ladder, "has_answer": True}, {"content": "Good to know."}, {"content": " "}],
        [{"content": "Ada has lent the ladder to Jo.", "has_answer": True}],
        [{"content": ""}],
    ]
    asked = [
        {
            "question_id": id,
            "question": "Where is the ladder?",
            "haystack_dates": ["2026/03/02 (Mon) 09:15", "2026/03/04 (Wed) 18:40", "2026/03/05 (Thu) 08:00"],
            "haystack_sessions": given,
        }
        for id, given in (("a1", talks), ("a2_abs", talks), ("a3", talks[2:]))
    ]
    file = tmp_path / "talks.json"
    file.write_text(json.dumps(asked), "utf-8")
    [(history, question, evidence)] = outside.conversations(file)
    assert question == "Where is the ladder?" and evidence == [ladder, "Ada has lent the ladder to Jo."]
    assert [[each.told.day for each in session] for session in history.sessions] == [[2, 2], [4]]

    assert outside.is_read(ladder, f"> 09:00Z message: {ladder[500:900]}")
    assert not outside.is_read(ladder, "The shed is locked.") and not outside.is_read("Good to know.", "Good to")
    assert outside.all_read((history, question, evidence), [1, 60, 2000]) == [False, False, True]

    assert outside.main([str(file), "--conversations", "--budget", "1", "2000"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "1 questions, each with conversations of its own",
        "memory, some of every turn with the evidence: 0.0% in 1 tokens, 100.0% in 2000 tokens",
    ]
    file.write_text(json.dumps(asked[1:]), "utf-8")
    for more in ([], ["--questions", "0"]):
        with pytest.raises(SystemExit, match="no question with an answer"):
            outside.main([str(file), "--conversations", *more])
