"""The package keeps the promises of docs/ARCHITECTURE.md: it installs nothing, starts nothing, and keeps its layers."""

import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

SOURCE = Path(__file__).parent.parent / "src" / "agent_memory"
PACKAGE = "agent_memory"
DESIGN = (SOURCE.parent.parent / "docs" / "ARCHITECTURE.md").read_text("utf-8")
# Each part may import the parts before it.  The table also lists parts that are still to come.
LAYERS = re.findall(r"^\| `(\w+)` \|", DESIGN.partition("\n## Layers\n")[2].partition("\n## ")[0], re.MULTILINE)
LAYERS += ["__main__"]

STARTS_NOTHING = """
import _thread, sys
seen = []

def watch(event, args):
    if event.startswith(("socket.", "subprocess.", "os.fork", "os.posix_spawn", "os.spawn", "os.system", "_thread.")):
        seen.append(event)

def start(*args, original=_thread.start_new_thread):  # Python 3.11 has no event for a new thread
    seen.append("thread")
    return original(*args)

_thread.start_new_thread = start
sys.addaudithook(watch)
{code}
sys.exit(", ".join(seen) or 0)
"""


def imported(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "write imports in full, so that this test can read them"
            assert node.module
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Name | ast.Attribute):
            name = node.id if isinstance(node, ast.Name) else node.attr
            assert name not in ("__import__", "import_module"), "write an import that this test can read"
    return names


def problems(part: str, code: str) -> list[str]:
    found = []
    for name in sorted(imported(ast.parse(code))):
        top, _, rest = name.partition(".")
        other = rest.partition(".")[0]
        if top != PACKAGE:
            if top not in sys.stdlib_module_names:
                found.append(f"{part} imports {name}, which is not in the standard library")
        elif other in LAYERS and LAYERS.index(other) >= LAYERS.index(part):
            found.append(f"{part} imports {other}, which is not above it in the table")
    return found


def test_every_part_has_a_layer() -> None:
    assert {path.stem for path in SOURCE.glob("*.py")} - {"__init__", "__main__"} <= set(LAYERS)
    assert {path.parent for path in SOURCE.rglob("*.py")} == {SOURCE}


@pytest.mark.parametrize("path", sorted(SOURCE.glob("*.py")), ids=lambda path: path.stem)
def test_imports(path: Path) -> None:
    code = path.read_text(encoding="utf-8")
    if path.stem == "__init__":
        assert imported(ast.parse(code)) == set()
    else:
        assert problems(path.stem, code) == []


@pytest.mark.parametrize(
    ("part", "code"),
    [
        ("okf", "import yaml"),
        ("files", "def later():\n    from openai import OpenAI"),
        ("okf", "from agent_memory import api"),
        ("entry", "import agent_memory.files"),
        ("okf", "from agent_memory.entry import Entry"),
        ("api", "from agent_cognition.events import Event"),
    ],
)
def test_a_wrong_import_is_found(part: str, code: str) -> None:
    assert len(problems(part, code)) == 1


def run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", STARTS_NOTHING.format(code=code)], capture_output=True, text=True)


def test_importing_starts_nothing() -> None:
    parts = [f"{PACKAGE}.{path.stem}" for path in SOURCE.glob("*.py") if not path.stem.startswith("__")]
    done = run(f"import {', '.join([PACKAGE, *parts])}")
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize(
    ("code", "event"),
    [
        ("import threading; threading.Thread(target=int).start()", "thread"),
        ("import subprocess; subprocess.run([sys.executable, '-c', ''])", "subprocess.Popen"),
        ("import socket; socket.socket().close()", "socket.__new__"),
    ],
)
def test_a_start_is_noticed(code: str, event: str) -> None:
    done = run(code)
    assert done.returncode == 1 and event in done.stderr and "Traceback" not in done.stderr


def test_the_package_installs_nothing_else() -> None:
    project = tomllib.loads((SOURCE.parent.parent / "pyproject.toml").read_text("utf-8"))["project"]
    assert project["dependencies"] == [] and "dependencies" not in project["dynamic"]
