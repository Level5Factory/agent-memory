"""Saves a memory to a branch of a private Git repository, and loads what others saved there.

The memory's folder is a Git repository or worktree of its own, with nothing else in it.  Git does the work, so it has
to be installed, and it finds the remote and the login as it always does.  If the same entry was changed here and
elsewhere, a person or an agent has to say which one holds.  Nothing is ever forced, unless a person asks for a new
history, so that what was purged is in no older version either.
"""

import io
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agent_memory import files, scan, wire
from agent_memory.api import Answer
from agent_memory.entry import weight
from agent_memory.folder import KEPT, REMOVED, Files, Missing, reason, removed
from agent_memory.store import Refused, Store

TRIES = 3  # others may save at the same moment
SECONDS = 120.0  # for one command, because a login that nobody answers would take forever
NAME = "agent-memory"  # of a new branch, and of whoever makes a commit
MAY_BE_THERE = {"README.md", ".gitignore"}  # beside the memory
_PLACE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")
_LEFT = (":(exclude,glob)*/**/.*", ":(exclude,glob)*/**/.*/**")  # what editors and other programs leave there
SAVED = "Save the memory"
BEGUN_AGAIN = "Begin the history of the memory again, which began with"  # and the first commit that it ever had
_FILE = re.compile(r"[0-7]{6} (blob |commit )?[0-9a-f]{40,64}( [0-3])?")  # as `ls-tree` and `ls-files --stage` say it
_HALF_DONE = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")

Keep = Literal["", "mine", "theirs"]
Ask = Callable[[str, str], None]  # what is to be done, and what it is about; Refused if the person doesn't want it


@dataclass(frozen=True, kw_only=True)
class Synced(Answer):
    """With a problem, what was changed here is still here, and it can be tried again."""

    saved: int = 0  # files that the branch did not have like this
    loaded: int = 0  # files that were new or different on the branch


def agreed(what: str, about: str) -> None:
    """Whoever calls has asked the person already, or is that person."""


def sync(
    memory: Store,
    *,
    here: bool = False,
    remote: str = "",
    keep: Keep = "",
    new_history: bool = False,
    by: str = "",
    ask: Ask = agreed,
) -> Synced:
    """Save and load.  Afterwards the folder and the branch are the same.

    An answer names the files that make trouble, and says what Git said, only if just somebody on this machine sees it.
    A hosted model may have no right to know that there is such an entry.

    With the address of a remote, a memory gets its repository, and a folder that is not there yet gets the memory.
    `keep` says which file holds if one was changed here and elsewhere, for all such files.  Mine is the one in this
    folder.  With `new_history`, the branch then gets a history without any older versions.  `by` says who wants this,
    because only a person may drop what a person has settled, or the history.  `ask` puts it to them before it is done.
    """
    try:
        if not isinstance(memory.shelf, Files):
            raise Refused("only a memory in a folder can be saved to Git")
        if new_history and weight(by) < 2:
            raise Refused("only a person may drop the history")
        if new_history:  # before anything is saved or loaded
            ask("drop all older versions of the files from the branch, for everybody and for good", "")
        branch = _Branch(memory.shelf, remote, keep, by, ask)
        saved, loaded = branch.sync()
        if new_history:
            branch.begin_again()
        wrong = memory.problems()
    except Refused as error:
        return Synced(problem=str(error) if here else error.why)
    except OSError as error:
        return Synced(problem=str(error) if here else reason(error))
    problem = f"it is saved and loaded, but {len(wrong)} of the files need a look" if wrong else ""
    if wrong and here:
        problem += ": " + "; ".join(f"{path}: {why}" for path, why in wrong.items())
    return Synced(saved=saved, loaded=loaded, problem=problem)


class _Settled(Refused):
    """A person has to say whether what somebody has settled may go."""


class _Branch:
    def __init__(self, shelf: Files, remote: str, keep: Keep, by: str, ask: Ask) -> None:
        self._shelf = shelf
        self._prefer = keep
        self._by = by
        self._put_to_them = ask
        self._agreed = ""  # what they have seen and agreed to
        is_new = self._begin() if remote else False
        if not is_new:
            shelf.look()
        top = self._ask("rev-parse", "--show-toplevel", otherwise="the memory is in no Git repository").strip()
        if not os.path.samefile(top, shelf.root):
            raise Refused("the memory needs a Git repository of its own", f"{shelf.root} is in that of {top}")
        self._name = self._ask("symbolic-ref", "--short", "HEAD", otherwise="the memory is on no branch").strip()
        self._synced = f"refs/{NAME}/{self._name}"  # the commit that was last the same here and at the remote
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
                self._ask("update-ref", self._synced, there)
            head = self._one_commit(there)  # only this one is looked at and sent, whatever is committed meanwhile
            if head == there:
                return 0, self._loaded
            self._check(head, there)
            saved = self._changed(there, head)
            push = self._git("push", "--quiet", "--no-follow-tags", self._remote, f"{head}:refs/heads/{self._name}")
            if not push.returncode:
                self._ask("update-ref", self._synced, head)
                return saved, self._loaded
            if not left or self._there() == there:
                raise Refused(f"it is kept here, but could not be saved to {self._remote}", _said(push))
        raise AssertionError

    def begin_again(self) -> None:
        """Replace the history by one commit with the same files."""
        there = self._head()
        self._fetch(there)  # all of it, or nobody knows how it began
        new = self._commit(f"{there}^{{tree}}", f"{BEGUN_AGAIN} {self._first_commit(there)}")
        place = f"refs/heads/{self._name}"
        only_if = f"--force-with-lease={place}:{there}"  # and not if somebody has saved in the meantime
        push = self._git("push", "--quiet", "--no-follow-tags", only_if, self._remote, f"{new}:{place}")
        if push.returncode:
            raise Refused("it is saved, but the branch still has its old history", _said(push))
        self._ask("reset", "--quiet", "--soft", new)
        self._ask("update-ref", self._synced, new)

    def _keep(self) -> None:
        """Take what has changed into the local history."""
        nothing = "nothing was saved"
        with self._shelf.use():
            half = [each for each in _HALF_DONE if not self._git("rev-parse", "--quiet", "--verify", each).returncode]
            if half or self._paths("ls-files", "--unmerged"):  # or a file with two versions in it would be saved
                why = "a merge was begun by hand and is half done. `git status` in the folder says how to take it back"
                raise Refused(f"{nothing}, because {why}")
            self._only_files("ls-files", "--stage", then=nothing)
            saved = {path.split("/")[0] for path in self._paths("ls-files")}
            known = [name for name in KEPT if name in saved or (self._shelf.root / name).exists()]
            ignored = self._paths("ls-files", "--others", "--ignored", "--exclude-standard", "--", *known, *_LEFT)
            if ignored := [path for path in ignored if _is_read(path)]:
                why = f"{nothing}, because Git was told to ignore a file of the memory (`git check-ignore -v`)"
                raise Refused(why, ignored[0])
            self._ask("add", "--all", "--", *known, *_LEFT)
            self._leave_out()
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

    def _one_commit(self, there: str) -> str:
        """Put all that the remote doesn't have yet into one commit.

        So nothing is sent that is gone again, such as what was purged before it was ever saved.  A commit that somebody
        made by hand isn't sent either, because it can say who made it.
        """
        with self._shelf.use():
            is_new = not there or bool(self._changed(there, "HEAD"))
            new = self._commit("HEAD^{tree}", SAVED, there) if is_new else there
            self._ask("reset", "--quiet", "--soft", new)
            return new

    def _only_files(self, *listing: str, then: str) -> None:
        """Refused if a commit or the index has more than a memory in it, or a link, which could lead anywhere."""
        for file, path in self._listed(*listing):
            if path.split("/")[0] not in {*KEPT, *MAY_BE_THERE}:
                raise Refused(f"{then}, because the branch {self._name} holds more than a memory", path)
            if not file.startswith("100"):
                raise Refused(f"{then}, because a file is a link, and a memory has none", path)
            if "\ufffd" in path:
                raise Refused(f"{then}, because the name of a file is not in UTF-8", path)

    def _check(self, head: str, there: str) -> None:
        """What somebody has committed by hand is looked at too."""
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
            if kind == b"blob" and (secrets := scan.found(text)):
                raise Refused(f"{kept}, because a file seems to hold {' and '.join(secrets)}", names[name])

    def _there(self) -> str:
        """The commit that the branch has at the remote, or nothing if there is no such branch yet."""
        found = self._git("ls-remote", "--exit-code", "--heads", self._remote, f"refs/heads/{self._name}")
        if found.returncode == 2:
            return ""
        if found.returncode:
            raise Refused(f"{self._remote} can't be reached, so what is here is only here", _said(found))
        return found.stdout.split()[0]

    def _fetch(self, there: str) -> None:
        depth = ("--unshallow",) if self._is_shallow() else ()
        self._ask("fetch", "--quiet", "--no-tags", *depth, self._remote, f"refs/heads/{self._name}")
        self._only_files("ls-tree", "-r", there, then="nothing was loaded")

    def _is_shallow(self) -> bool:
        return self._ask("rev-parse", "--is-shallow-repository").strip() == "true"

    def _load(self, there: str) -> int:
        """Take what is at the remote, and put what is only here on top.  Or, if that can't be, change nothing."""
        is_known = not self._git("merge-base", "--is-ancestor", there, "HEAD").returncode
        if not is_known or self._is_shallow():  # once the history is begun again, the older commits can't be had
            self._fetch(there)
        if is_known:
            return 0
        is_same = not self._git("merge-base", "HEAD", there).returncode
        if not is_same:
            known = not self._git("rev-parse", "--quiet", "--verify", self._synced).returncode
            if not known or self._first_commit("HEAD") != self._first_commit(there):
                why = f"the branch {self._name} at {self._remote} holds another memory, or this one with a new history"
                more = "`sync --remote` loads what is there into a new folder, and this one stays as it is"
                raise Refused(f"{why}, so nothing was loaded or saved: {more}")
        self._keep()  # what was written in the meantime
        while True:
            try:
                return self._put_on_top(there, there if is_same else self._synced)
            except _Settled as settled:  # nobody has to wait for the folder until the person has answered
                if weight(self._by) < 2:
                    raise
                self._put_to_them(f"keep the version that is called {self._prefer}, and drop the other", settled.about)
                self._agreed = settled.about

    def _put_on_top(self, there: str, known: str) -> int:
        """`known` is on the branch, or was there before its history was begun again."""
        with self._shelf.use():
            before = self._head()
            base = self._ask("merge-base", before, known).strip()
            was, mine, theirs = (self._all_files(commit) for commit in (base, before, there))
            joined, both = merged(was, mine, theirs, self._prefer)
            if both:
                self._look_at(both, before, there)
            tree = self._tree(joined)
            new = self._commit(tree, SAVED, there) if joined != theirs else there
            why = "nothing was loaded, because Git can't put the files into the folder"
            self._ask("reset", "--quiet", "--keep", new, otherwise=why)
            return _different(mine, joined)

    def _look_at(self, both: Sequence[str], before: str, there: str) -> None:
        """Refused if nobody said which of these files hold, or if it takes a person to say it."""
        versions = {path: [self._version(commit, path) for commit in (before, there)] for path in both}
        about = "".join(f"\n{path}\n  mine: {one[1]}\n  theirs: {two[1]}" for path, (one, two) in versions.items())
        nothing = "nothing was loaded or saved, because"
        if not self._prefer:
            why = f"{nothing} a file was changed here and elsewhere"
            raise Refused(f"{why}: `sync --keep mine` or `--keep theirs` says which holds, for all such files", about)
        for mine, theirs in versions.values():
            kept, dropped = (mine[0], theirs[0]) if self._prefer == "mine" else (theirs[0], mine[0])
            if (dropped == 2 or dropped > kept) and about != self._agreed:
                raise _Settled(f"{nothing} only a person may drop what a person or a check has settled", about)

    def _version(self, commit: str, path: str) -> tuple[int, str]:
        """The weight of whoever settled the entry in this version of a file, and what a person may know of it."""
        found = self._git("cat-file", "blob", f"{commit}:{path}")
        if found.returncode:
            return 0, "it isn't there"
        if "/" not in path or not path.endswith(".md"):
            return 0, "it is the log of a run" if path.endswith(".jsonl") else "it is no entry"
        try:
            entry = files.read(found.stdout, f"/{path}")
        except ValueError:
            return 2, "it can't be read"  # so a person may have settled it
        return entry.weight, wire.line(entry)

    def _files(self, commit: str) -> dict[str, str]:
        """Each file that a commit or a tree has, with its mode and the name of what is in it."""
        return {path: file for file, path in self._listed("ls-tree", "-r", commit)}

    def _all_files(self, commit: str) -> dict[str, str]:
        """The same, and refused if one is missing in what Git has listed, because it would count as deleted."""
        found = self._files(commit)
        if self._tree(found) != self._ask("rev-parse", f"{commit}^{{tree}}").strip():
            raise Refused("nothing was loaded or saved, because Git did not list all files, so some would be lost")
        return found

    def _tree(self, wanted: Mapping[str, str]) -> str:
        """A tree of these files, and refused if Git has made another one, because then something would be lost.

        This doesn't leave it to `git merge`, which puts changes together line by line, takes a new file that is like
        one that is gone for the same file, and leaves its work half done if it is stopped.
        """
        with tempfile.TemporaryDirectory() as folder:
            index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
            lines = (f"{file}\t{path}" for path, file in wanted.items())
            self._ask("update-index", "-z", "--index-info", given=lines, more=index)
            tree = self._ask("write-tree", more=index).strip()
        if self._files(tree) != wanted:
            raise Refused("nothing was loaded or saved, because Git did not take all files, so some would be lost")
        return tree

    def _leave_out(self) -> None:
        """Take out of the index what doesn't belong on the branch, also if it is there already."""
        paths = self._paths("ls-files")
        marks = _marks(paths)
        if out := [path for path in paths if not _belongs(path, marks)]:
            self._ask("update-index", "-z", "--force-remove", "--stdin", given=out)

    def _commit(self, tree: str, message: str, parent: str = "") -> str:
        """Made without Git's hooks and signatures, so it says nothing else, and names nobody."""
        return self._ask("commit-tree", tree, *(["-p", parent] if parent else []), "-m", message).strip()

    def _first_commit(self, commit: str) -> str:
        """The first one that the memory ever had, also if its history was begun again since then."""
        first = self._ask("rev-list", "--max-parents=0", commit).split()[-1]
        message = self._ask("cat-file", "commit", first).partition("\n\n")[2]
        found = re.fullmatch(rf"{BEGUN_AGAIN} ([0-9a-f]{{40,64}})\s*", message)
        return found[1] if found else first

    def _head(self) -> str:
        return self._ask("rev-parse", "HEAD").strip()

    def _changed(self, one: str, other: str) -> int:
        """How many files are different.  Without a first commit, that is all of them."""
        return _different(self._files(one) if one else {}, self._files(other))

    def _listed(self, *command: str) -> list[tuple[str, str]]:
        """The mode and the name of what is in each file, and its path."""
        found = [each.partition("\t") for each in self._paths(*command)]
        if not all(_FILE.fullmatch(file) and path for file, _, path in found):
            raise Refused(f"git {command[0]} has given an answer that makes no sense")
        return [(file, path) for file, _, path in found]

    def _paths(self, *command: str) -> list[str]:
        """What Git lists.  An empty name would be left out without a word, and then a change of a file with it."""
        place = command.index("--") if "--" in command else len(command)
        *found, rest = self._ask(*command[:place], "-z", *command[place:]).split("\0")
        if rest or not all(found):
            raise Refused(f"git {command[0]} has given an answer that makes no sense")
        return found

    def _ask(
        self, *command: str, otherwise: str = "", given: Iterable[str] = (), more: Mapping[str, str] | None = None
    ) -> str:
        done = _text(self._run(*command, given="".join(f"{line}\0" for line in given).encode(), more=more))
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


def merged(
    was: Mapping[str, str], mine: Mapping[str, str], theirs: Mapping[str, str], keep: Keep
) -> tuple[dict[str, str], list[str]]:
    """The files that follow from what is here and what is at the remote, once both had the first ones.  And the paths
    where that took a choice, because an entry was changed on both sides.

    Git would put two changes of one entry together, and then a person may have confirmed what they never saw.  A run's
    entry from here with its log from there would do the same, so all files of an entry follow one choice.
    """
    differ = {path for path in {*mine, *theirs} if mine.get(path) != theirs.get(path)}
    here, there = ({path for path in differ if each.get(path) != was.get(path)} for each in (mine, theirs))
    taken = there - here
    marks = _marks((mine.keys() - taken) | (theirs.keys() & taken))
    twice = set.intersection(*({_entry(path) for path in each if _is_read(path)} for each in (here, there)))
    both = {path for path in differ if _entry(path) in twice and _belongs(path, marks)}
    taken = taken | both if keep == "theirs" else taken - both
    found = {path: file for path, file in mine.items() if path not in taken}
    found |= {path: file for path, file in theirs.items() if path in taken}
    return {path: file for path, file in found.items() if _belongs(path, marks)}, sorted(both)


def _is_read(path: str) -> bool:
    """It is part of a memory.  Anything else in its folders, such as an editor's backup copy, is only on this machine.

    A purge wouldn't find it there.
    """
    return "/" not in path or path.startswith(f"{REMOVED}/") or path.casefold().endswith((".md", ".jsonl"))


def _different(one: Mapping[str, str], other: Mapping[str, str]) -> int:
    return sum(one.get(path) != other.get(path) for path in {*one, *other})


def _marks(paths: Collection[str]) -> set[str]:
    return {path for path in paths if path.startswith(f"{REMOVED}/")}


def _belongs(path: str, marks: Collection[str]) -> bool:
    """It is part of a memory, and not purged.  A person decided on that, so it holds against every change of a file."""
    return _is_read(path) and not ("/" in path and removed(files.id_at(path)).lstrip("/") in marks)


def _entry(path: str) -> str:
    """The id of the entry that a file belongs to.  Any other file stands for itself.

    An id in two folders is one entry too, because memory has each id only once, and a purge goes by it.
    """
    return files.id_at(path) if "/" in path and not path.startswith(f"{REMOVED}/") else path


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
