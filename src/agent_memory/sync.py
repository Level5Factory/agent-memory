"""Saves a memory to a branch of a private Git repository, and loads what others saved there.

The memory's folder is a Git repository or worktree of its own, with nothing else in it.  Git does the work, so it has
to be installed, and it finds the remote and the login as it always does.  Nothing is ever forced: if the same entry was
changed here and elsewhere, a person or an agent has to say which one holds.
"""

import io
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from agent_memory import scan
from agent_memory.api import Answer
from agent_memory.folder import KEPT, Files, reason
from agent_memory.store import Refused, Store

TRIES = 3  # others may save at the same moment
SECONDS = 120.0  # for one command, because a login that nobody answers would take forever
MAY_BE_THERE = {"README.md", ".gitignore"}  # beside the memory
_PLACE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")
# No commit has a person's name, address or key, whatever the settings of that person say.
_NOBODY = {f"GIT_{who}_NAME": "agent-memory" for who in ("AUTHOR", "COMMITTER")}
_NOBODY |= {f"GIT_{who}_EMAIL": "agent-memory@example.invalid" for who in ("AUTHOR", "COMMITTER")}
_LEFT = ":(exclude,glob)*/**/.*"  # what editors leave there


@dataclass(frozen=True, kw_only=True)
class Synced(Answer):
    """With a problem, what was changed here is still here, and it can be tried again."""

    saved: int = 0  # files that the branch did not have like this
    loaded: int = 0  # files that were new or different on the branch


def sync(memory: Store, *, here: bool = False) -> Synced:
    """Save and load.  Afterwards the folder and the branch are the same.

    An answer names the files that make trouble, and says what Git said, only if just somebody on this machine sees it.
    A hosted model may have no right to know that there is such an entry.
    """
    try:
        if not isinstance(memory.shelf, Files):
            raise Refused("only a memory in a folder can be saved to Git")
        saved, loaded = _Branch(memory.shelf).sync()
        wrong = memory.problems()
    except Refused as error:
        return Synced(problem=str(error) if here else error.why)
    except OSError as error:
        return Synced(problem=str(error) if here else reason(error))
    problem = f"it is saved and loaded, but {len(wrong)} of the files need a look" if wrong else ""
    if wrong and here:
        problem += ": " + "; ".join(f"{path}: {why}" for path, why in wrong.items())
    return Synced(saved=saved, loaded=loaded, problem=problem)


class _Branch:
    def __init__(self, shelf: Files) -> None:
        self._shelf = shelf
        with shelf.use():  # Refused if there is no memory
            pass
        top = self._ask("rev-parse", "--show-toplevel", otherwise="the memory is in no Git repository").strip()
        if not os.path.samefile(top, shelf.root):
            raise Refused("the memory needs a Git repository of its own", f"{shelf.root} is in that of {top}")
        self._name = self._ask("symbolic-ref", "--short", "HEAD", otherwise="the memory is on no branch").strip()
        self._remote = self._git("config", f"branch.{self._name}.remote").stdout.strip() or "origin"
        self._ask("remote", "get-url", self._remote, otherwise="the memory's branch has no remote to go to")

    def sync(self) -> tuple[int, int]:
        self._keep()
        loaded = 0
        for left in reversed(range(TRIES)):
            there = self._there()
            if there:
                loaded += self._load(there)
            if there and self._ask("rev-parse", "HEAD").strip() == there:
                return 0, loaded
            self._check(there)
            saved = self._changed(there)
            push = self._git("push", "--quiet", "--no-follow-tags", self._remote, f"HEAD:refs/heads/{self._name}")
            if not push.returncode:
                return saved, loaded
            if not left or self._there() == there:
                raise Refused(f"it is kept here, but could not be saved to {self._remote}", _said(push))
        raise AssertionError

    def _keep(self) -> None:
        """Take what has changed into the local history."""
        with self._shelf.use():
            more = [path for path in self._paths("ls-files") if path.split("/")[0] not in {*KEPT, *MAY_BE_THERE}]
            if more:
                raise Refused(f"the branch {self._name} holds more than a memory", more[0])
            known = [name for name in KEPT if (self._shelf.root / name).exists() or self._paths("ls-files", "--", name)]
            if ignored := self._paths("ls-files", "--others", "--ignored", "--exclude-standard", "--", *known, _LEFT):
                why = "nothing was saved, because Git was told to ignore a file of the memory (`git check-ignore -v`)"
                raise Refused(why, ignored[0])
            self._ask("add", "--all", "--", *known, _LEFT)
            for path in self._paths("diff", "--cached", "--name-only", "--no-renames", "--diff-filter=d"):
                if (self._shelf.root / path).is_symlink():
                    self._git("reset", "--quiet")
                    raise Refused("nothing was saved, because a file is a link, and a memory has none", path)
                if found := scan.found((self._shelf.root / path).read_text("utf-8", "replace")):
                    self._git("reset", "--quiet")
                    raise Refused(f"nothing was saved, because a file seems to hold {' and '.join(found)}", path)
            if self._git("diff", "--cached", "--quiet").returncode:
                self._ask("commit", "--quiet", "-m", "Save the memory")

    def _check(self, there: str) -> None:
        """What somebody has committed by hand goes through the scan too, in every version that would be sent."""
        new = self._ask("rev-list", "--objects", "HEAD", *([f"^{there}"] if there else []))
        names = {line.split(" ", 1)[0]: line for line in new.splitlines()}
        found = self._run("cat-file", "--batch", given="".join(f"{name}\n" for name in names).encode())
        if found.returncode:
            raise Refused("git cat-file failed", _said(_text(found)))
        out = io.BytesIO(found.stdout)
        for name in names:
            _, kind, size = out.readline().split()
            text = out.read(int(size) + 1).decode("utf-8", "replace")
            if kind == b"commit":  # above its message, it only has names and numbers
                text = text.partition("\n\n")[2]
            if kind != b"tree" and (secrets := scan.found(text)):
                what = " and ".join(secrets)
                raise Refused(f"it is kept here, but not saved, because a commit seems to hold {what}", names[name])

    def _there(self) -> str:
        """The commit that the branch has at the remote, or nothing if there is no such branch yet."""
        found = self._git("ls-remote", "--exit-code", "--heads", self._remote, f"refs/heads/{self._name}")
        if found.returncode == 2:
            return ""
        if found.returncode:
            raise Refused(f"it is kept here, but {self._remote} can't be reached", _said(found))
        return found.stdout.split()[0]

    def _load(self, there: str) -> int:
        """Merge what is at the remote.  If that is not possible, everything here stays as it is."""
        if not self._git("merge-base", "--is-ancestor", there, "HEAD").returncode:
            return 0
        whole = self._ask("rev-parse", "--is-shallow-repository").strip() != "true"
        depth = () if whole else ("--unshallow",)
        self._ask("fetch", "--quiet", "--no-tags", *depth, self._remote, f"refs/heads/{self._name}")
        if self._git("merge-base", "HEAD", there).returncode:
            raise Refused(f"the branch {self._name} at {self._remote} is another memory: clone it and work in that one")
        for each in self._paths("ls-tree", "-r", "--", there):  # before any of it is in the folder
            mode, path = each.split(" ", 1)[0], each.split("\t", 1)[1]
            if path.split("/")[0] not in {*KEPT, *MAY_BE_THERE}:
                raise Refused("nothing was loaded, because the branch holds more than a memory", path)
            if not mode.startswith("100"):
                raise Refused("nothing was loaded, because a file is a link, and a memory has none", path)
        self._keep()  # what was written in the meantime
        with self._shelf.use():
            before = self._ask("rev-parse", "HEAD").strip()
            why = "nothing was loaded or saved, because {}. Merge the branch by hand and try again"
            # Git would put two changes of one entry together, and then a person may have confirmed what they never saw.
            base = self._ask("merge-base", "HEAD", there).strip()
            pairs = ((base, before), (base, there), (before, there))
            here, elsewhere, still = (set(self._different(one, other)) for one, other in pairs)
            if both := sorted(here & elsewhere & still):
                raise Refused(why.format("a file was changed here and elsewhere"), ", ".join(both))
            # Git's usual strategy takes a new file that is like one that is gone for the same file, and would put a
            # change of the one into the other.  This one doesn't.
            merged = self._git("merge", "--quiet", "--ff", "-s", "resolve", "--no-edit", "-m", "Load the memory", there)
            if merged.returncode:
                self._git("merge", "--abort")
                raise Refused(why.format("Git can't merge the two"), _said(merged))
            return self._changed(before)

    def _changed(self, since: str) -> int:
        """How many files are different since then.  Since nothing, that is all of them."""
        if not since:
            return len(self._paths("ls-files"))
        return len(self._different(since, "HEAD"))

    def _different(self, one: str, other: str) -> list[str]:
        return self._paths("diff", "--name-only", "--no-renames", one, other)

    def _paths(self, *command: str) -> list[str]:
        place = command.index("--") if "--" in command else len(command)
        found = self._ask(*command[:place], "-z", *command[place:])
        return [path for path in found.split("\0") if path]

    def _ask(self, *command: str, otherwise: str = "") -> str:
        done = self._git(*command)
        if done.returncode:
            raise Refused(otherwise or f"git {command[0]} failed", _said(done))
        return done.stdout

    def _git(self, *command: str) -> subprocess.CompletedProcess[str]:
        return _text(self._run(*command))

    def _run(self, *command: str, given: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        around = {name: value for name, value in os.environ.items() if name not in _PLACE}
        try:
            return subprocess.run(
                ["git", "-c", "commit.gpgSign=false", *command],
                cwd=self._shelf.root,
                env=around | _NOBODY | {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"},
                input=given,
                capture_output=True,
                timeout=SECONDS,
            )
        except FileNotFoundError:
            raise Refused("Git is not installed") from None
        except subprocess.TimeoutExpired:
            raise Refused(f"git {command[0]} took longer than {SECONDS:.0f} seconds") from None


def _text(done: subprocess.CompletedProcess[bytes]) -> subprocess.CompletedProcess[str]:
    out, wrong = (each.decode("utf-8", "replace") for each in (done.stdout, done.stderr))
    return subprocess.CompletedProcess(done.args, done.returncode, out, wrong)


def _said(done: subprocess.CompletedProcess[str]) -> str:
    """What Git said last, without a login that an address may hold."""
    lines: Sequence[str] = [line for line in done.stderr.splitlines() if line.strip()] or ["it gave no reason"]
    return re.sub(r"(?<=://)[^\s/@]+@", "", " ".join(lines[-3:]))
