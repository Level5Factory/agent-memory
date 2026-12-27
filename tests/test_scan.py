"""The scan finds the common forms of passwords and keys, leaves other text alone, and is quick with any text."""

import json
import string
import subprocess
import sys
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
    "Authorization: Basic " + "dXNlcjpwYXNz": "a login",
    '"authorization": "' + 'token abcdefgh"': "a login",
    "hf_" + "aB" * 17: "an access token",
    "npm_" + "aB3" * 12: "an access token",
    "AccountKey=" + "Zz11Yy22Xx==": "a password",
    "password=" + "\u043f\u0430\u0440\u043e\u043b\u044c42": "a password",
    "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----": "a private key",
    "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\nabc\n-----END PGP PRIVATE KEY BLOCK-----": "a private key",
    "password: " + "hunter2hunter": "a password",
    "my password is " + "hunter2hunter": "a password",
    "password=" + "abc123": "a password",
    '"passwords": "' + 'hunter2"': "a password",
    "PASSWORD=" + "84736251": "a password",
    "NPM_TOKEN=" + "npm_a1b2c3d4e5f6g7h8": "a token",
    '"token": "' + '4f9a8b7c6d5e4f3a2b1c"': "a token",
    "redis://:" + "hunter2@db/x": "a password in an address",
    "smtp://me@example.com:" + "hunter2@db/x": "a password in an address",
    "DB_PASSWORD_PROD='" + "x9x9x9x9'": "a password",
    "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG/bPxRfiCY": "a password",
    '{\\"api_key\\": \\"' + 'zz11yy22xx\\"}': "a password",
    "**Password:** " + "Tr0ub4dor3": "a password",
    "**Password**: " + "Tr0ub4dor3": "a password",
    "`password`: `" + "Tr0ub4dor3`": "a password",
    "the password is: " + "Tr0ub4dor3": "a password",
    "the password is: " + "Tr0ub4dor3=": "a password",
    "the password was " + "Tr0ub4dor3": "a password",
    'password := "' + 'Tr0ub4dor3"': "a password",
    'password == "' + 'Tr0ub4dor3"': "a password",
    "password" + " " * 30 + '= "' + 'Tr0ub4dor3"': "a password",
    'password: str | None = "' + 'Tr0ub4dor3"': "a password",
    "password -> " + "Tr0ub4dor3": "a password",
    "config['db_password'] = '" + "Tr0ub4dor3'": "a password",
    "password:\n\n```\n" + "Tr0ub4dor3\n```": "a password",
    "| DB password | " + "Tr0ub4dor3 |": "a password",
    "<password>" + "Tr0ub4dor3</password>": "a password",
    "login --user bob --db-password " + "Tr0ub4dor3": "a password",
    "the password for the test database is " + "Tr0ub4dor3": "a password",
    "API key (test): " + "zz11yy22xx": "a password",
    "**Token:** `" + "4f9a8b7c6d5e4f3a2b1c`": "a token",
    "--token " + "4f9a8b7c6d5e4f3a2b1c": "a token",
    "password - " + "Tr0ub4dor3": "a password",
    "password is now " + "Tr0ub4dor3": "a password",
    "password must be " + "Tr0ub4dor3": "a password",
    "password changed to " + "Tr0ub4dor3": "a password",
    'password "' + 'Tr0ub4dor3"': "a password",
    'set_password("' + 'Tr0ub4dor3")': "a password",
    "'password'=>'" + "Tr0ub4dor3'": "a password",
    "PASSWORD ?= " + "Tr0ub4dor3": "a password",
    "password: |\n  " + "Tr0ub4dor3": "a password",
    "password: >-\n  " + "Tr0ub4dor3": "a password",
    'password = """' + 'Tr0ub4dor3"""': "a password",
    "<b>Password:</b><br>" + "Tr0ub4dor3": "a password",
    "password%3D" + "Tr0ub4dor3": "a password",
    "DB_PASS=" + "Tr0ub4dor3": "a password",
    "encryption_key=" + "Tr0ub4dor3": "a password",
    "pw=" + "Tr0ub4dor3": "a password",
    "password: " + "aHVudGVyMg==": "a password",
    '<add key="DbPassword" value="' + 'Tr0ub4dor3"/>': "a password",
    "- name: DB_PASSWORD\n  value: " + "Tr0ub4dor3": "a password",
    '{"name": "DB_PASSWORD", "value": "' + 'Tr0ub4dor3"}': "a password",
    "password.value = '" + "Tr0ub4dor3'": "a password",
    "root password `" + "Tr0ub4dor3`": "a password",
    "password:\x1b[0m " + "Tr0ub4dor3": "a password",
    "IDENTIFIED BY '" + "Tr0ub4dor3'": "a password",
    "token " + "4f9a8b7c6d5e4f3a2b1c": "a token",
    "https://" + "4f9a8b7c6d5e4f3a2b1c@example.com/a": "a password in an address",
    "https://hooks.slack.com/services/" + "T0/B0/4f9a8b7c6d5e4f3a2b1c": "a webhook",
    'user: bob, pass: "' + 'Tr0ub4dor3"': "a password",
    "PASS=" + "Tr0ub4dor3": "a password",
    "smtpPass=" + "Tr0ub4dor3": "a password",
    "password:\n\n" + "Tr0ub4dor3=": "a password",
    "<th>Password</th>\n<td>" + "Tr0ub4dor3</td>": "a password",
    "<key>password</key><string>" + "Tr0ub4dor3</string>": "a password",
    "UID=bob;PWD=" + "Tr0ub4dor3": "a password",
    "DB_PWD=" + "/Tr0ub4dor3": "a password",
    "Pass: " + "Tr0ub4dor3": "a password",
    "password = " + "Tr0ub4dor(3)": "a password",
    "password = " + "$ummer2026": "a password",
    "password = " + "get_v2()9fK2": "a password",
    "PASSWORD=${PASSWORD:-" + "Tr0ub4dor3}": "a password",
    'password: "' + 'Winter2026(new)"': "a password",
    "IDENTIFIED BY '" + "x9x9x9x9''x9'": "a password",
}
TOO_LARGE = "JSON that is too large to look into"
HARMLESS = [
    "password: required by policy",
    "the secret is out",
    "secret = token_urlsafe(32)",
    "password=${DB_PASSWORD}",
    "api_key = os.environ['X1']",
    "api token: <your-token-1>",
    "https://example.com:8080/a@b",
    '{"url":"http://localhost:8080","email":"jo@example.com"}',
    '{"url":"http://localhost","email":"jo@example.com"}',
    json.dumps('{"url":"http://localhost:8080","email":"jo@example.com"}'),
    "{'url':'http://localhost:8080','email':'jo@example.com'}",
    "http://localhost:8080,jo@example.com",
    "<http://localhost:8080>,<jo@example.com>",
    "https://example.com:443?to=jo@example.com",
    "private key: ed25519, password=sha256",
    "hash(password: Uint8Array, private_key: ed25519.Ed25519PrivateKey)",
    "password_hint=page12",
    "password=$(cat password1)",
    'password="$(cat password1)"',
    "$password = $config['db1'];",
    "password = $this->secret(1, 2).name",
    "password = hash(str(user1), salt2)",
    'seen {"secrets":{"count":3,"a1":"b2"}} there',
    '{\\"passwords\\":[\\"a1\\",\\"b2\\"]}',
    "git@github.com:a/b.git",
    "sk-learn is a library for people",
    "risk-based-approach-to-everything-2026-planning",
    "Bearer of bad news number 12345678901",
    "token budget is 20000",
    "tokens: 20000, cached_token_share=0.35",
    "token = tokens[position1234567]",
    "input_tokens=1234567890123456789",
    "password = sha_of(user1, salt2)",
    "api_key: keys[provider1]",
    "password: '%(password1)s'",
    'password: "", "b1cdefgh"',
    "password: required\\nby 2 of us",
    'echo "$password" | sha256sum',
    "cat password | python3 -c 'print(1)'",
    "**API token:** `<your-token-1>`",
    "**Password:** `${DB1_PASSWORD}`",
    "<password>${DB1_PASSWORD}</password>",
    "$this->secret->value1234",
    "password: str = env['DB1']",
    "| password | needed by 2 of us |",
    "--password --user bob1234",
    "def password(self) -> dict1234: ...",
    "Password\n- page12345",
    '["password", "username1"]',
    "if password > threshold1:",
    "first_pass_over: page12",
    "compass=north12345",
    "--- PASS: TestParse2 (0.00s)",
    "1 test did pass: all of them",
    "password = hash(user1).text, 3",
    "credentials = base64.b64encode(credentials.encode()).decode()",
    "password = hashlib.sha256(data).hexdigest()",
    "password = hashlib.sha3_256(salt + str(int(user1))).hexdigest()[:16]",
    "secret = make_secret_v2()",
    "password = get_password_v2(user)",
    "password = config2.passwords['db1']",
    "password = provider1::client2->get_password(3).value1",
    "if password == hash_v2(user):",
    "def f(password=get_v2()):",
    "f(password=get_v2()).run()",
    "connect(password=get_v2(),host=h)",
    "connect(password=(get_v2()), host=h)",
    "{password:get_v2(),user:'x'}",
    "password=hash2(user1)+salt1",
    "password=get_v2()+'x'",
    "password=get_v2()==other_v3()?1:2",
    "secret=get_v2(x);y=3 #z",
    "password: process.env.DB_PASS1,",
    "self.password=args.password1",
    "connect(password=${DB1_PASS},host=h)",
    "https://example.com/?password=$DB1_PASS&user=bob",
    "password=${DB1_USER}:${DB1_PASS}",
    "password=${{secrets.DB1}}",
    "PASSWORD=${PASSWORD1:?is missing}",
    'password="$password1"',
    "postgres://bob:${DB1_PASS}@db/x",
    "https://user:password@example.com/x",
    "postgres://bob:%s@db",
    "password = get_password_v2(\n    user,\n)",
    "password = get_password_v2(user1,\n    salt)",
    "password = get_password_v2(b64decode(\n    user1))",
    "<password></password><user>bob12345</user>",
    "<db_password></db_password>\n<user>bob12345</user>",
    "DB_PASSWORD=\nDB_PORT=a54321",
    "password:\nuser1: bob12345",
    "password=\n\n[section1a]",
    "UID=;PWD=;PORT=a54321",
    "password=&user=bob12345",
    "| password | | bob12345 |",
    "access_token_expires_at: 2026-01-01T09:00:00Z,",
    "PWD=/srv/app1",
    "OLDPWD=/srv/app1",
    '"PWD": "~/app1"',
    "class Credentials(object):\n    REGION = 'us-east-2'",
    "it can pass :data:`x1.SERVER`.",
    "Authorization: Bearer ${API_TOKEN}",
    "Authorization: Bearer <your-token-1>",
    "authorization: basic access for all",
    "Authorization: Bearer Tokens, which expire",
]
SLOW = ["a", "password ", "a-", "sk-", "eyJ", "eyJ.eyJaaaaaaaaaa.", "a:", "://a:", "-----BEGIN ", "secret:", "bearer "]
SLOW += ["secret=a1", "secret='a1", 'secret=\\"', "secret=a1b2c3d4 ", "password=a.", "://a:b@", "secret is \\", "x'"]
SLOW += ["token=", "token=a1", "token=a.", "://a:b", "eyJaaaaaaaaa-", "://", "eyJaaaaaaaaa.eyJ-"]
SLOW += ["secret=", "secret=a(b", "secret=a((b)", "secret=a[b", "://a.b:80,", "secret=<a "]
SLOW += [
    "secret for ",
    "secret for a a a a",
    "secret (",
    "secret:=*",
    "secret *",
    "secret: a",
    "-secret ",
    "secret|",
    "secret>",
    "secret=a()+",
    "secret=$A",
    "secret={a",
    "secret=self.a.",
    "secret=a[b],b=",
    "://a:$A",
    ":$secret",
    "<secret>",
    "$secret:",
    "</secret>",
    "secret=;a",
    "secret=\n",
]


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


@pytest.mark.parametrize("sign", string.punctuation)
def test_nothing_of_a_password_is_left(sign: str) -> None:
    secrets = [f"Tr0ub4dor{sign}3xyz", f"x{sign}9abc12def3xyz", f"84736251{sign}3xyz", f"Tr0ub4dor{sign}" * 200]
    secrets += [
        f"{sign}Tr0ub4dor3xyz",
        f"Winter{sign}2026)!3xyz",
        f"Winter{sign}2026]]3xyz",
    ]
    secrets += [f"{start}{sign}9fK2mQ3xyz" for start in ("$ABC", "{abc}", "<abc>", "Winter(2026)", "a[b]")]
    if sign not in "'\"":  # two quotes are an empty value
        secrets.append(f"{sign}{sign}Tr0ub4dor3xyz")
    for secret in secrets:
        texts = [f"password={secret}", f"the api key is {secret}", f"**Password:** {secret}", f"password is: {secret}"]
        texts += [json.dumps({"db_password_prod": f"{secret} 3xyz"}), json.dumps(json.dumps({"password": secret}))]
        if sign not in "'\\":
            texts.append(f"password: '{secret} 3xyz'")
        for text in texts:
            clean, count = scan.cleaned(f"{text} there")
            assert count == 1 and "3xyz" not in clean and "dor" not in clean, text
            is_open = secret.removeprefix("<abc>")[0] in "'\""  # a quote that never ends, so it goes on
            assert clean.endswith(" there") or sign == "\\" or is_open, text  # with \\, the quote may not end it


@pytest.mark.parametrize("text", [text for text, kind in SECRETS.items() if kind != "a private key"])
def test_nothing_of_a_long_secret_is_left(text: str) -> None:
    signs = ["@example", "@db", *(["</"] if text.endswith(">") else [])]
    end = next((text[text.rindex(sign) :] for sign in signs if sign in text), "")
    last = max(at for at, sign in enumerate(text.removesuffix(end)) if sign.isalnum()) + 1
    long = text[:last] + "Zq9" * 3000 + text[last:]
    if SECRETS[text] not in ("an AWS key", "a Google key"):  # these have a fixed length
        assert "Zq9" not in scan.cleaned(long)[0]


def test_a_signed_token_can_have_a_long_first_part() -> None:
    for before in ("", "a ", "\\n", '\\"', "id-"):
        size = 300 if before == "id-" else 3000  # after a hyphen only up to 2,000 signs
        clean, count = scan.cleaned(f"{before}eyJ" + "Zq9" * size + ".eyJ" + "Zq9" * 3000)
        assert (clean, count) == (f"{before}[left out: a signed token]", 1)


@pytest.mark.parametrize(
    "value",
    [
        {"secret": json.dumps({"username": "bob", "key": "9fK2mQ" + "7xLr4Z"})},
        {"db_password_prod": json.dumps({"username": "bob", "key": "9fK2mQ" + "7xLr4Z"})},
        json.dumps({"api_keys": {"example": "9fK2mQ" + "7xLr4Z"}}),
        '{"api_keys": {"example": "9fK2mQ' + '7xLr4Z"}, "api_keys": {}}',
        {"output": " " + json.dumps([{"text": json.dumps({"password": {"value": "9fK2mQ" + "7xLr4Z"}})}], indent=1)},
        '{"a": 1}\n{"api_keys": {"example": "9fK2mQ' + '7xLr4Z"}}\n[2] and more',
    ],
)
def test_json_in_a_text_is_looked_into(value: Any) -> None:
    clean, count = scan.cleaned(value)
    assert count == 1 and "9fK2mQ" not in str(clean) and "[left out: a password]" in str(clean)
    if isinstance(value, str):
        assert scan.found(value) == ["a password"]


@pytest.mark.parametrize("much", ["[" * 700 + "]" * 700, "9" * 5000], ids=["deep", "long"])
def test_json_that_is_too_large_to_look_into_is_left_out(much: str) -> None:
    text = 'a\n{"password": "correct-horse", "x": ' + much + "}"
    assert scan.cleaned({"a": text[2:], "b": ["{}\n" + text[2:]]}) == (
        {"a": f"[left out: {TOO_LARGE}]", "b": [f"{{}}\n[left out: {TOO_LARGE}]"]},
        2,
    )
    assert scan.found(text[2:]) == [TOO_LARGE]
    assert scan.cleaned(text) == (text, 0)  # it doesn't start with JSON, and nothing in it looks like a password


def test_json_in_a_text_keeps_its_letters() -> None:
    for letter in ("ü", "\\u00fc", "\\ud800", "\\udfff"):
        text = '{"api_keys": {"example": "9fK2mQ' + f'7xLr4Z"}}, "said": "{letter}"}}'
        assert scan.cleaned(text) == (text.replace("9fK2mQ" + "7xLr4Z", "[left out: a password]"), 1)
        assert scan.cleaned(text.replace("said", "ü"))[0].encode()


@pytest.mark.parametrize(
    "text",
    ['{"a":  1, "ü": "\\u00fc"}', "[1, 2", "{}", "[1] [2]  {} [x", "[2026-01-01] {started}", '{"a": 1}\n{"a": 2}\n'],
    ids=lambda text: text[:12],  # Windows can't take a name of any length
)
def test_json_without_a_secret_stays_as_it_is(text: str) -> None:
    assert scan.cleaned({"output": text}) == ({"output": text}, 0)


@pytest.mark.parametrize("sign", sorted(set(string.punctuation) - set('/"\\')))
def test_an_address_can_have_many_signs_in_its_password(sign: str) -> None:
    for secret in (f"hunt{sign}er2", f"{sign}hunter2", f"12345{sign}xyz"):
        for user in ("bob", "jo.example"):
            clean, _ = scan.cleaned(f"redis://{user}:" + f"{secret}@db/x")
            assert clean == "redis://[left out: a password in an address]@db/x"


@pytest.mark.parametrize("text", HARMLESS)
def test_other_text_is_left_alone(text: str) -> None:
    assert scan.found(text) == []
    assert scan.cleaned([text]) == ([text], 0)


def test_a_tuple_is_a_list_and_what_json_has_not_is_refused() -> None:
    secret = "password: " + "hunter2hunter"
    assert scan.cleaned({"a": (secret, (1, None))}) == ({"a": ["[left out: a password]", [1, None]]}, 1)
    for value in ({"x"}, secret.encode(), object(), {1: "x"}):
        with pytest.raises(TypeError, match="JSON has no"):
            scan.cleaned([value])


def test_a_private_key_can_be_a_list_of_lines() -> None:
    begin, end = "-----BEGIN RSA " + "PRIVATE KEY-----", "-----END RSA " + "PRIVATE KEY-----"
    left_out = "[left out: a private key]"
    lines = ["a", begin, "Version: 1", "", "MIIEpAIBAAKC", "Zq9=\nZq9+", f"{end} b", "MIIEpAIBAAKC", 1]
    clean = ["a", *[left_out] * 5, f"{left_out} b", "MIIEpAIBAAKC", 1]
    assert scan.cleaned({"stdout": lines}) == ({"stdout": clean}, 1)
    assert scan.cleaned([f"{begin}\nMIIE\n{end}", "MIIEpAIBAAKC"]) == ([left_out, "MIIEpAIBAAKC"], 1)
    assert scan.cleaned([begin, f"MIIE\r\n{end} {begin}", "Zq9=\r\n"]) == (
        [left_out, f"{left_out} {left_out}", left_out],
        2,
    )
    for start in ("    ", "-", "+ ", '"', "> ", "   12\t", "7:"):
        lines = ["key: |", f"{start}{begin}", f"{start}MIIEpAIBAAKC", start, f'{start}Zq9=",', f"{start}{end}", "Zq9"]
        assert scan.cleaned(lines) == (["key: |", f"{start}{left_out}", *[left_out] * 4, "Zq9"], 1)
        # without its end, a key goes on as long as its lines look like one
        assert scan.cleaned([*lines[:5], "and more"])[0][1:] == [f"{start}{left_out}", *[left_out] * 3, "and more"]
    assert scan.cleaned([begin, "is its first line"]) == ([left_out, "is its first line"], 1)


def test_a_number_can_be_longer_than_python_writes_one() -> None:
    assert scan.cleaned({"password": 10**5000}) == ({"password": "[left out: a password]"}, 1)


def test_no_field_is_lost_with_its_name() -> None:
    names = ["AKIA" + "ABCDEFGH1234567" + end for end in "1234"]
    names = ["[left out: an AWS key] 3", *names, "[left out: an AWS key] 2"]
    clean, count = scan.cleaned({name: at for at, name in enumerate(names)})
    assert count == 4 and list(clean.values()) == [0, 1, 2, 3, 4, 5]
    assert not scan.found(str(clean))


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
        ("password", 12345, False),
        ("auth", {"user": "bob", "pass": "Tr0ub4dor3"}, True),
        ("smtpPass", "correct-horse", True),
        ("PWD", "correct-horse", True),
        ("PWD", "/srv/app1", False),
        ("DB_PWD", "/correct-horse", True),
        ("env", [{"name": "DB_PASSWORD", "value": "correct-horse"}], True),
        ("env", [{"value": "correct-horse", "name": "DB_USER"}], False),
        ("command", ["login", "--db-password", "correct-horse"], True),
        ("command", ["login", "--user", "correct-horse"], False),
        ("command", ["login", "--db-password", "--user=correct-horse"], False),
        ("command", ["login", "--db-password", "-c0rrect-horse"], True),
        ("command", ["login", "--db-password", "--no-user", "correct-horse"], False),
        ("env", {"name": "DB_PASSWORD", "key": "prod", "value": "correct-horse"}, True),
        ("first_pass", "all 5 tests are green", False),
        ("compass", "north-by-west", False),
        ("Authorization", "Basic dXNlcjpwYXNz", True),
        ("headers", [{"name": "Authorization", "value": "Basic dXNlcjpwYXNz"}], True),
        ("authorization", {"value": "Basic dXNlcjpwYXNz"}, True),
        ("headers", [{"header": "Authorization", "value": "Bearer abcdefghij"}], True),
        ("headers", [["Authorization", "Basic dXNlcjpwYXNz"], ["Accept", "Basic words"]], True),
        ("headers", [["Accept", "basic dXNlcjpwYXNz"]], False),
        ("authorization", "token abcdefgh", True),
        ("authorization", "basic", False),
        ("authorization", "basic access for all", False),
        ("passphrase", "correct horse battery staple", True),
        ("db_password_prod", "Tr0ub4dor$3xyz", True),
        ("db_password_prod", "Tr0ub4dor 3xyz", True),
        ("api_keys", {"example": "4f9a8b7c6d5e4f3a2b1c"}, True),
        ("password", {"value": ["correct-horse(battery)"]}, True),
        ("password", {"secret_name": "Tr0ub4 dor"}, True),
        ("db_password_prod", {"value": {"now": "Tr0ub4dor$3xyz"}}, True),
        ("db_password_prod", {"token": "Tr0ub4dor$3xyz"}, True),
        ("token", {"db_password_prod": "Tr0ub4dor$3xyz"}, True),
        ("api_keys", {"example": "unknown", "other": "${KEY}"}, False),
        ("passwords", {"count": 3}, False),
        ("token", "a1" * 10, True),
        ("tokens", {"example": "a1" * 10}, True),
        ("input_tokens", 1234567890, False),
        ("tokens", ["the", "newt", "sleeps"], False),
        ("password", True, False),
        ("password", "[left out: an API key]", False),
        ("password", "required", False),
        ("password", "${DB_PASSWORD}", False),
        ("password", "$DB_PASSWORD", False),
        ("password", "{{ secrets.DB_PASSWORD }}", False),
        ("password", "{password}", False),
        ("password", "$Tr0ub4dor3", True),
        ("password", "{Tr0ub4dor3}", True),
        ("password", "<Tr0ub4dor3>", True),
        ("password", "[left out: Tr0ub4dor3]", True),
        ("db_password_prod", "$Tr0ub4dor3", True),
        ("db_password_prod", "${DB_PASSWORD_2}", False),
        ("db_password_hint", "the name of my 1st newt", False),
        ("access_token", "<your-token-1>", False),
        ("access_token_seconds", "3600000", False),
        ("access_token_expires_at", "2026-01-01T09:00:00Z", False),
        ("password", "2026-01-01", True),
        ("secret_name", "the-one-for-tests", False),
    ],
)
def test_a_field_that_is_named_for_it_holds_a_password_with_any_signs(name: str, value: Any, is_one: bool) -> None:
    clean, count = scan.cleaned({name: value})
    assert count == is_one and (clean == {name: value}) != is_one


@pytest.mark.parametrize("part", SLOW)
def test_no_text_takes_long(part: str) -> None:
    text = part * (100_000 // len(part))
    for end in ("", "!"):  # what was read so far can come to nothing at the end
        start = time.perf_counter()
        scan.found(text + end)
        assert time.perf_counter() - start < 2, end


@pytest.mark.parametrize(
    "part", ["\n", "a\n", "a: b\n", "\r", " ", "-----END ", "-----BEGIN " + "PRIVATE KEY-----"], ids=repr
)
def test_no_list_of_lines_takes_long(part: str) -> None:
    start = time.perf_counter()
    scan.cleaned(["-----BEGIN " + "PRIVATE KEY-----", part * (100_000 // len(part)) + "a b"] * 2)
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize("name", ["a", "secret"])
def test_a_long_name_is_looked_at_once(name: str) -> None:
    long = name * (100_000 // len(name))
    for inner in (1, "x1x2x3x4", {"value": 1}, ["-a"]):
        value = {long: [inner] * 4000}
        for each in (value, json.dumps(value)):
            start = time.perf_counter()
            scan.cleaned(each)
            assert time.perf_counter() - start < 2, inner


def test_reading_needs_no_patterns() -> None:
    """Making them takes longer than all else at the start of a call, so only what is written waits for them."""
    code = "from agent_memory import cli, scan; print(scan._any.cache_info().currsize)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout == "0\n"
