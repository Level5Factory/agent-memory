"""The scan finds the common forms of passwords and keys, leaves other text alone, and is quick with any text."""

import time
from typing import Any

import pytest

from agent_memory import scan

# Each is put together here, so that no scan takes this file for a leak.
SECRETS = {
    "ghp_" + "a1" * 20: "a GitHub token",
    "github_pat_" + "a1" * 20: "a GitHub token",
    "glpat-" + "a1" * 12: "a GitLab token",
    "AKIA" + "ABCDEFGH12345678": "an AWS key",
    "AIza" + "b" * 35: "a Google key",
    "xoxb-" + "123456789012-abc": "a Slack token",
    "sk-ant-api03-" + "aB3" * 20: "an API key",
    "sk-proj-" + "Ab1_" * 12: "an API key",
    "rk_live_" + "a1" * 12: "an API key",
    "eyJhbGciOiJI." + "eyJzdWIiOiIx.abc": "a signed token",
    "postgres://bob:" + "hunter2@db/x": "a password in an address",
    "Authorization: Bearer " + "abcDEF123456789012": "a login",
    "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----": "a private key",
    "password: " + "hunter2hunter": "a password",
    "my password is " + "hunter2hunter": "a password",
    "PASSWORD=" + "84736251": "a password",
    "redis://:" + "hunter2@db/x": "a password in an address",
    "DB_PASSWORD_PROD='" + "x9x9x9x9'": "a password",
    "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG/bPxRfiCY": "a password",
    '{\\"api_key\\": \\"' + 'zz11yy22xx\\"}': "a password",
}
HARMLESS = [
    "password: required by policy",
    "the secret is out",
    "secret = token_urlsafe(32)",
    "password=${DB_PASSWORD}",
    "api_key = os.environ['X1']",
    "api token: <your-token-1>",
    "https://example.com:8080/a@b",
    "git@github.com:a/b.git",
    "sk-learn is a library for people",
    "risk-based-approach-to-everything-2026-planning",
    "Bearer of bad news number 12345678901",
    "token budget is 20000",
]
SLOW = ["a", "password ", "a-", "sk-", "eyJ", "eyJ.eyJaaaaaaaaaa.", "a:", "://a:", "-----BEGIN ", "secret:", "bearer "]


@pytest.mark.parametrize(("text", "kind"), SECRETS.items(), ids=lambda text: text[:12])
def test_a_secret_is_found_and_left_out(text: str, kind: str) -> None:
    assert scan.found(f"It says {text} there") == [kind]
    clean, count = scan.cleaned({"a": [f"It says {text} there"], "b": 1})
    assert count == 1
    assert clean["b"] == 1
    assert f"[left out: {kind}]" in clean["a"][0]
    assert scan.found(clean["a"][0]) == []


@pytest.mark.parametrize("before", ["\n", "\t", "\\n", "\\t", "\\u000a", '\\"', "("])
@pytest.mark.parametrize("text", SECRETS, ids=lambda text: text[:12])
def test_a_secret_is_found_wherever_it_starts(text: str, before: str) -> None:
    assert scan.found(f"It says{before}{text}") == [SECRETS[text]]


@pytest.mark.parametrize("text", HARMLESS)
def test_other_text_is_left_alone(text: str) -> None:
    assert scan.found(text) == []
    assert scan.cleaned([text]) == ([text], 0)


def test_the_name_of_a_field_tells_a_password() -> None:
    clean, count = scan.cleaned({"db_password": "x9" * 5, "password": "unknown", "ghp_" + "a1" * 20: None})
    assert (clean, count) == (
        {"db_password": "[left out: a password]", "password": "unknown", "[left out: a GitHub token]": None},
        2,
    )


@pytest.mark.parametrize(
    ("name", "value", "is_one"),
    [
        ("password", "Tr0ub4dor$3xyz", True),
        ("password", "correct-horse(battery)", True),
        ("api_keys", ["x9$x9;x9"], True),
        ("password", "84736251", True),
        ("password", 84736251, True),
        ("passphrase", "correct horse battery staple", True),
        ("password", True, False),
        ("password", "[left out: an API key]", False),
        ("password", "required", False),
        ("password", "${DB_PASSWORD}", False),
        ("password", "$DB_PASSWORD", False),
        ("access_token", "<your-token-1>", False),
        ("access_token_seconds", "3600000", False),
        ("secret_name", "the-one-for-tests", False),
    ],
)
def test_a_field_that_is_named_for_it_holds_a_password_with_any_signs(name: str, value: Any, is_one: bool) -> None:
    clean, count = scan.cleaned({name: value})
    assert count == is_one and (clean == {name: value}) != is_one


@pytest.mark.parametrize("part", SLOW)
def test_no_text_takes_long(part: str) -> None:
    start = time.perf_counter()
    scan.found(part * (100_000 // len(part)))
    assert time.perf_counter() - start < 2
