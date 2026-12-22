"""The calls are only definitions, so their promises are tested on every store.  Here is what they need themselves."""

import dataclasses
import inspect
from typing import get_type_hints

import pytest

from agent_memory import api


def test_everything_is_exported() -> None:
    made = {name for name, value in vars(api).items() if getattr(value, "__module__", "") == api.__name__}
    assert made <= set(api.__all__)
    assert all(hasattr(api, name) for name in api.__all__)


def test_every_answer_can_say_that_something_went_wrong() -> None:
    answers = [each for each in vars(api).values() if isinstance(each, type) and issubclass(each, api.Answer)]
    answers.remove(api.Answer)
    assert {each.__name__ for each in answers} == {"Explained", "Found", "Kept", "Noted", "Preflight", "Recalled"}
    for each in answers:
        needed = [field.name for field in dataclasses.fields(each) if field.default is dataclasses.MISSING]
        assert needed == (["answer"] if each is api.Preflight else [])  # "not checked" is never the default


@pytest.mark.parametrize("protocol", [api.Memory, api.Scratchpad])
def test_every_call_gives_such_an_answer(protocol: type) -> None:
    calls = [value for name, value in vars(protocol).items() if inspect.isfunction(value) and not name.startswith("_")]
    assert len(calls) > 2
    for call in calls:
        assert issubclass(get_type_hints(call)["return"], api.Answer), call.__name__


def test_an_event_has_the_fields_that_agent_cognition_writes() -> None:
    assert api.Event.__required_keys__ == {"v", "run", "seq", "at", "kind", "data"}
    assert not api.Event.__optional_keys__


def test_a_reader_is_hosted_unless_it_is_here() -> None:
    assert not api.HERE.hosted
    assert api.Reader(vendor="Example Labs").hosted
    assert api.Reader(vendor="").hosted  # whoever forgets to say which vendor is one that nobody allowed


def test_the_size_of_a_text() -> None:
    assert [api.size(text) for text in ("", "a", "abc", "abcd", "ආ", "😀", "\ud800")] == [0, 1, 1, 2, 1, 2, 1]
