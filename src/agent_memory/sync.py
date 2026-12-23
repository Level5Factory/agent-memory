"""Saves a memory to a branch of a private Git repository, and loads what others saved there.

The memory's folder is a Git repository or worktree of its own, with nothing else in it.  Git does the work, so it has
to be installed, and it finds the remote and the login as it always does.  Nothing is ever forced: if the same entry was
changed here and elsewhere, a person or an agent has to say which one holds.
"""

import io
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agent_memory import scan
from agent_memory.api import Answer
from agent_memory.folder import KEPT, Files, Missing, reason
from agent_memory.store import Refused, Store

TRIES = 3  # others may save at the same moment
SECONDS = 120.0  # for one command, because a login that nobody answers would take forever
NAME = "agent-memory"  # of a new branch, and of whoever makes a commit
MAY_BE_THERE = {"README.md", ".gitignore"}  # beside the memory
_PLACE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")
_NOBODY = f"{NAME} <{NAME}@example.invalid>"
_LEFT = (":(exclude,glob)*/**/.*", ":(exclude,glob)*/**/.*/**")  # what editors and other programs leave there
SAVED, LOADED = "Save the memory", "Load the memory"
_OURS = re.compile(  # a commit as `sync` makes it, without a signature
    rf"tree \w+\n(parent \w+\n)*author {re.escape(_NOBODY)} \d+ \+0000\ncommitter {re.escape(_NOBODY)} \d+ \+0000\n"
    rf"\n({SAVED}|{LOADED})\s*"
)
_BEGUN = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")

Keep = Literal["", "mine", "theirs"]


@dataclass(frozen=True, kw_only=True)
class Synced(Answer):
    """With a problem, what was changed here is still here, and it can be tried again."""

    saved: int = 0  # files that the branch did not have like this
    loaded: int = 0  # files that were new or different on the branch


def sync(memory: Store, *, here: bool = False, remote: str = "", keep: Keep = "") -> Synced:
    """Save and load.  Afterwards the folder and the branch are the same.

    An answer names the files that make trouble, and says what Git said, only if just somebody on this machine sees it.
    A hosted model may have no right to know that there is such an entry.

    With the address of a remote, a memory gets its repository, and a folder that is not there yet gets the memory.
    `keep` says which file holds if one was changed here and elsewhere: mine is the one in this folder.
    """
    try:
        if not isinstance(memory.shelf, Files):
            raise Refused("only a memory in a folder can be saved to Git")
        saved, loaded = _Branch(memory.shelf, remote, keep).sync()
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
    def __init__(self, shelf: Files, remote: str, keep: Keep) -> None:
        self._shelf = shelf
        self._prefer = keep
        is_new = self._begin() if remote else False
        if not is_new:
            shelf.look()
        top = self._ask("rev-parse", "--show-toplevel", otherwise="the memory is in no Git repository").strip()
        if not os.path.samefile(top, shelf.root):
            raise Refused("the memory needs a Git repository of its own", f"{shelf.root} is in that of {top}")
        self._name = self._ask("symbolic-ref", "--short", "HEAD", otherwise="the memory is on no branch").strip()
        self._remote = self._git("config", f"branch.{self._name}.remote").stdout.strip() or "origin"
        address = self._git("config", f"remote.{self._remote}.url").stdout.strip()
        if remote and not address:
            self._ask("remote", "add", "--", self._remote, remote)
        elif remote and _open(address) != _open(remote):
            raise Refused("the memory has another remote already", f"it is {_open(address)}")
        elif remote and address != remote:
            self._ask("remote", "set-url", "--", self._remote, remote)  # the same with another login
        elif not address:
            raise Refused("the memory's branch has no remote to go to")
        self._loaded = self._first() if is_new else 0
        self._only_files("ls-files", "--stage", then="nothing was saved")  # before anything in the folder is used

    def _begin(self) -> bool:
        """See to it that the folder has a repository.  True if it has nothing else yet."""
        root = self._shelf.root
        is_new = False
        try:
            self._shelf.look()
        except Missing:
            is_new = True
            root.mkdir(parents=True, exist_ok=True)
            if more := sorted(set(os.listdir(root)) - {".git"}):
                raise Refused("the memory's folder holds something else", str(root / more[0])) from None
            if (root / ".git").exists() and not self._git("rev-parse", "--quiet", "--verify", "HEAD").returncode:
                why = "the memory's files are gone, but its repository is there: `git reset --hard` brings them back"
                raise Refused(why, str(root)) from None
        if not (root / ".git").exists() and self._git("rev-parse", "--show-toplevel").returncode:
            self._ask("init", "--quiet", "-b", NAME)  # in a larger repository this would only hide the memory from it
        return is_new

    def _first(self) -> int:
        """Load a memory into a folder that has none.  Nothing gets there before it was looked at."""
        there = self._there()
        if not there:
            raise Refused(f"there is no memory on the branch {self._name} at {self._remote} yet: make one with init")
        self._fetch(there)
        self._ask("reset", "--quiet", "--hard", there)
        self._shelf.look()
        return self._changed("", there)

    def sync(self) -> tuple[int, int]:
        self._keep()
        for left in reversed(range(TRIES)):
            there = self._there()
            if there:
                self._loaded += self._load(there)
            head = self._head()  # only this one is looked at and sent, whatever is committed in the meantime
            if head == there:
                return 0, self._loaded
            self._check(head, there)
            saved = self._changed(there, head)
            push = self._git("push", "--quiet", "--no-follow-tags", self._remote, f"{head}:refs/heads/{self._name}")
            if not push.returncode:
                return saved, self._loaded
            if not left or self._there() == there:
                raise Refused(f"it is kept here, but could not be saved to {self._remote}", _said(push))
        raise AssertionError

    def _keep(self) -> None:
        """Take what has changed into the local history."""
        nothing = "nothing was saved"
        with self._shelf.use():
            half = [each for each in _BEGUN if not self._git("rev-parse", "--quiet", "--verify", each).returncode]
            if half or self._paths("ls-files", "--unmerged"):  # or a file with two versions in it would be saved
                why = "a merge was begun by hand and is half done. `git status` in the folder says how to take it back"
                raise Refused(f"{nothing}, because {why}")
            self._only_files("ls-files", "--stage", then=nothing)
            known = [name for name in KEPT if (self._shelf.root / name).exists() or self._paths("ls-files", "--", name)]
            if ignored := self._paths("ls-files", "--others", "--ignored", "--exclude-standard", "--", *known, *_LEFT):
                why = f"{nothing}, because Git was told to ignore a file of the memory (`git check-ignore -v`)"
                raise Refused(why, ignored[0])
            self._ask("add", "--all", "--", *known, *_LEFT)
            try:
                self._only_files("ls-files", "--stage", then=nothing)
                for path in self._paths("diff", "--cached", "--name-only", "--no-renames", "--diff-filter=d"):
                    if found := scan.found((self._shelf.root / path).read_text("utf-8", "replace")):
                        raise Refused(f"{nothing}, because a file seems to hold {' and '.join(found)}", path)
            except (OSError, Refused):
                self._git("reset", "--quiet")
                raise
            if self._git("diff", "--cached", "--quiet").returncode:
                self._ask("commit", "--quiet", "-m", SAVED)

    def _only_files(self, *listing: str, then: str) -> None:
        """Refused if a commit or the index has more than a memory in it, or a link, which could lead anywhere."""
        for each in self._paths(*listing):
            mode, path = each.split(" ", 1)[0], each.split("\t", 1)[1]
            if path.split("/")[0] not in {*KEPT, *MAY_BE_THERE}:
                raise Refused(f"{then}, because the branch {self._name} holds more than a memory", path)
            if not mode.startswith("100"):
                raise Refused(f"{then}, because a file is a link, and a memory has none", path)
            if "\ufffd" in path:
                raise Refused(f"{then}, because the name of a file is not in UTF-8", path)

    def _check(self, head: str, there: str) -> None:
        """What somebody has committed by hand is looked at too, in every version that would be sent."""
        kept = "it is kept here, but not saved"
        self._only_files("ls-tree", "-r", head, then=kept)
        new = self._ask("rev-list", "--objects", head, *([f"^{there}"] if there else []))
        names = {line.split(" ", 1)[0]: line for line in new.splitlines()}
        found = self._run("cat-file", "--batch", given="".join(f"{name}\n" for name in names).encode())
        if found.returncode:
            raise Refused("git cat-file failed", _said(_text(found)))
        out = io.BytesIO(found.stdout)
        for name in names:
            _, kind, size = out.readline().split()
            text = out.read(int(size) + 1).decode("utf-8", "replace")
            if kind == b"commit" and not _OURS.fullmatch(text):  # it can say by whom, or anything else
                again = f"git reset --soft {there}" if there else "git update-ref -d HEAD"
                why = f"{kept}, because a commit was made by hand. `{again}` in the folder takes it back"
                raise Refused(f"{why} and leaves the files as they are, and then sync saves them", name)
            if kind == b"blob" and (secrets := scan.found(text)):
                raise Refused(f"{kept}, because a commit seems to hold {' and '.join(secrets)}", names[name])

    def _there(self) -> str:
        """The commit that the branch has at the remote, or nothing if there is no such branch yet."""
        found = self._git("ls-remote", "--exit-code", "--heads", self._remote, f"refs/heads/{self._name}")
        if found.returncode == 2:
            return ""
        if found.returncode:
            raise Refused(f"{self._remote} can't be reached, so what is here is only here", _said(found))
        return found.stdout.split()[0]

    def _fetch(self, there: str) -> None:
        whole = self._ask("rev-parse", "--is-shallow-repository").strip() != "true"
        depth = () if whole else ("--unshallow",)
        self._ask("fetch", "--quiet", "--no-tags", *depth, self._remote, f"refs/heads/{self._name}")
        self._only_files("ls-tree", "-r", there, then="nothing was loaded")

    def _load(self, there: str) -> int:
        """Merge what is at the remote.  If that is not possible, everything here stays as it is."""
        if not self._git("merge-base", "--is-ancestor", there, "HEAD").returncode:
            return 0
        self._fetch(there)
        if self._git("merge-base", "HEAD", there).returncode:
            raise Refused(
                f"the branch {self._name} at {self._remote} is another memory: give this one a branch of its own"
            )
        self._keep()  # what was written in the meantime
        with self._shelf.use():
            before = self._head()
            base = self._ask("merge-base", before, there).strip()
            pairs = ((base, before), (base, there), (before, there))
            here, elsewhere, still = (set(self._different(one, other)) for one, other in pairs)
            # Git would put two changes of one entry together, and then a person may have confirmed what they never saw.
            both = here & elsewhere & still
            if both and not self._prefer:
                why = "nothing was loaded or saved, because a file was changed here and elsewhere"
                raise Refused(f"{why}: `sync --keep mine` or `--keep theirs` says which holds", ", ".join(sorted(both)))
            taken = elsewhere - here | (both if self._prefer == "theirs" else set())
            new = there if base == before else self._joined(before, there, taken)
            why = "nothing was loaded, because Git can't put the files into the folder"
            self._ask("merge", "--quiet", "--ff-only", new, otherwise=why)
            return self._changed(before, new)

    def _joined(self, before: str, there: str, taken: Collection[str]) -> str:
        """A commit that goes on from both.  Each file is the one from there if it is taken, and else ours.

        This doesn't leave it to `git merge`, which puts changes together line by line, takes a new file that is like
        one that is gone for the same file, and leaves its work half done if it is stopped.
        """
        theirs = {each.split("\t", 1)[1]: each for each in self._paths("ls-tree", "-r", there)}
        gone = f"0 {'0' * len(there)}\t"
        wanted = "".join(theirs.get(path, gone + path) + "\0" for path in sorted(taken))
        with tempfile.TemporaryDirectory() as folder:
            index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
            for command, given in ((("read-tree", before), ""), (("update-index", "-z", "--index-info"), wanted)):
                self._told(_text(self._run(*command, given=given.encode(), more=index)), command)
            tree = self._told(_text(self._run("write-tree", more=index)), ("write-tree",)).strip()
        return self._ask("commit-tree", tree, "-p", before, "-p", there, "-m", LOADED).strip()

    def _head(self) -> str:
        return self._ask("rev-parse", "HEAD").strip()

    def _changed(self, one: str, other: str) -> int:
        """How many files are different.  Without a first commit, that is all of them."""
        return len(self._different(one, other) if one else self._paths("ls-tree", "-r", other))

    def _different(self, one: str, other: str) -> list[str]:
        return self._paths("diff", "--name-only", "--no-renames", one, other)

    def _paths(self, *command: str) -> list[str]:
        place = command.index("--") if "--" in command else len(command)
        found = self._ask(*command[:place], "-z", *command[place:])
        return [path for path in found.split("\0") if path]

    def _ask(self, *command: str, otherwise: str = "") -> str:
        return self._told(self._git(*command), command, otherwise)

    def _told(self, done: subprocess.CompletedProcess[str], command: Sequence[str], otherwise: str = "") -> str:
        if done.returncode:
            raise Refused(otherwise or f"git {command[0]} failed", _said(done))
        return done.stdout

    def _git(self, *command: str) -> subprocess.CompletedProcess[str]:
        return _text(self._run(*command))

    def _run(
        self, *command: str, given: bytes = b"", more: Mapping[str, str] | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        around = {name: value for name, value in os.environ.items() if name not in _PLACE}
        try:
            return subprocess.run(
                ["git", "-c", "commit.gpgSign=false", "-c", "i18n.commitEncoding=UTF-8", *command],
                cwd=self._shelf.root,
                env=around | _nobody() | {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"} | dict(more or {}),
                input=given,
                capture_output=True,
                timeout=SECONDS,
            )
        except FileNotFoundError:
            raise Refused("Git is not installed") from None
        except subprocess.TimeoutExpired:
            raise Refused(f"git {command[0]} took longer than {SECONDS:.0f} seconds") from None


def _nobody() -> dict[str, str]:
    """No commit has a person's name, address, key or time zone, whatever the settings of that person say."""
    about = {"NAME": NAME, "EMAIL": f"{NAME}@example.invalid", "DATE": f"@{int(time.time())} +0000"}
    return {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in about.items()}


def _text(done: subprocess.CompletedProcess[bytes]) -> subprocess.CompletedProcess[str]:
    out, wrong = (each.decode("utf-8", "replace") for each in (done.stdout, done.stderr))
    return subprocess.CompletedProcess(done.args, done.returncode, out, wrong)


def _said(done: subprocess.CompletedProcess[str]) -> str:
    """What Git said last."""
    lines: Sequence[str] = [line for line in done.stderr.splitlines() if line.strip()] or ["it gave no reason"]
    return _open(" ".join(lines[-3:]))


def _open(text: str) -> str:
    """Without a login that an address in it may hold."""
    return re.sub(r"(?<=://)[^\s/@]+@", "", text)
