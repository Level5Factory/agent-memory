"""Memory in a folder: one Markdown file for each entry, one log for each run, and an index that can be rebuilt.

    index.md             says that this folder is a memory
    decisions/<id>.md    one folder for each type of entry
    episodes/<id>.jsonl  the events of a run, beside its entry
    removed/<name>       a mark for each entry that was purged, without its id
    .agent-memory/       the index, a lock, and how often entries were used; it stays on this machine

The files are the record.  People and other tools may change them at any time, and the next call sees it.

Somebody else may have made the folder, so nothing in it can lead out of it: no link is followed, whether to a file or
to a folder, nothing is read or changed in another place, and no new file is written over one that is there.
"""

import base64
import contextlib
import errno
import functools
import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
import time
import traceback
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from agent_memory import files, okf
from agent_memory.api import Entry, Event, Use
from agent_memory.files import cited, id_at, successor
from agent_memory.policy import Policy
from agent_memory.search import Hit, in_order, terms, words
from agent_memory.store import (
    EPISODE,
    HOLDS,
    Refused,
    Store,
    age,
    as_line,
    event_problem,
    pieces,
    rank,
)

LAYOUT = "1"  # of the folder; another one is not touched
MARK = f"{files.OWN}layout"
PLACES = (*files.FOLDERS.values(), files.OTHER)
REMOVED = "removed"
KEPT = ("index.md", ".gitattributes", *PLACES, REMOVED)  # all that Git has to keep
WAIT = 20.0  # seconds for another process that is using the folder, which may have to build the index first
_INDEX = 5  # changes with the tables below, and then the index is built again
_TABLES = """
    CREATE TABLE file (path TEXT PRIMARY KEY, id TEXT NOT NULL, stamp TEXT NOT NULL);
    CREATE INDEX file_id ON file (id);
    CREATE TABLE entry (
        id TEXT PRIMARY KEY, path TEXT NOT NULL, type TEXT, key TEXT, rule INTEGER NOT NULL,
        local INTEGER NOT NULL, rank INTEGER NOT NULL, age INTEGER NOT NULL, labels TEXT, problem TEXT
    );
    CREATE INDEX entry_key ON entry (key);
    CREATE TABLE cites (id TEXT NOT NULL, cited TEXT NOT NULL, PRIMARY KEY (cited, id)) WITHOUT ROWID;
    CREATE INDEX cites_id ON cites (id);
    CREATE TABLE tied (id TEXT NOT NULL, other TEXT NOT NULL, PRIMARY KEY (other, id)) WITHOUT ROWID;
    CREATE INDEX tied_id ON tied (id);
    CREATE TABLE piece (
        number INTEGER PRIMARY KEY, id TEXT NOT NULL, place INTEGER NOT NULL, text TEXT NOT NULL,
        length INTEGER NOT NULL, terms TEXT NOT NULL
    );
    CREATE INDEX piece_id ON piece (id, length);
    CREATE VIRTUAL TABLE found USING fts5 (terms, content='piece', content_rowid='number', tokenize='ascii');
    CREATE TABLE fine (name TEXT PRIMARY KEY) WITHOUT ROWID;
"""
_ENTRY = "INSERT INTO entry VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
_UNREAD = "one of the files that this needs can't be read, and `problems` says which"
_USES = """
    CREATE TABLE IF NOT EXISTS use (
        id TEXT PRIMARY KEY, recalled INTEGER NOT NULL, helped INTEGER NOT NULL, hurt INTEGER NOT NULL
    );
"""
# What an entry names and nobody can read, for example because its file is gone or was moved, may be local only too.
_HIDDEN = """
    SELECT id FROM entry WHERE local
    UNION SELECT cited FROM cites WHERE cited NOT IN (SELECT id FROM entry)
    UNION SELECT other FROM tied WHERE other NOT IN (SELECT id FROM entry)
"""
_CITING = """
    WITH RECURSIVE more (id) AS (
        SELECT value FROM json_each(?) UNION SELECT cites.id FROM cites JOIN more ON cites.cited = more.id
    ) SELECT id FROM more
"""
_FORGET = (
    "DELETE FROM piece WHERE id = ?",
    "DELETE FROM cites WHERE id = ?",
    "DELETE FROM tied WHERE id = ?",
    "DELETE FROM entry WHERE id = ?",
)
# On a whole line.  No part gives back what it has taken, so that no line, however long, takes more than a moment.
_TYPE = re.compile(r'^type: *+"?+[A-Za-z0-9][A-Za-z0-9 &_-]*+"?+[ \t\r]*+\n', re.MULTILINE)
_TOTAL = """
    SELECT count(*), coalesce(sum(length), 0) FROM piece WHERE id NOT IN (SELECT value FROM json_each(:hidden))
"""
_HAVING = """
    SELECT value, count(*)
    FROM json_each(:asked) JOIN found ON found MATCH value JOIN piece ON piece.number = found.rowid
    WHERE piece.id NOT IN (SELECT value FROM json_each(:hidden))
    GROUP BY value
"""
_SEARCH = """
    WITH hit (number, held) AS (
        SELECT piece.number, group_concat(value, ' ')
        FROM json_each(:asked) JOIN found ON found MATCH value JOIN piece ON piece.number = found.rowid
        WHERE piece.id NOT IN (SELECT value FROM json_each(:hidden))
        GROUP BY piece.number HAVING max(value IN (SELECT value FROM json_each(:needed)))
    )
    SELECT piece.id, entry.type, place, piece.text, held, length, entry.rank, age
    FROM hit JOIN piece USING (number) JOIN entry ON entry.id = piece.id JOIN file USING (path, id)
"""


# These say something about the machine or about another program.  All others mean that the index is not sound.
_PASSING = {
    sqlite3.SQLITE_PERM,
    sqlite3.SQLITE_BUSY,
    sqlite3.SQLITE_LOCKED,
    sqlite3.SQLITE_NOMEM,
    sqlite3.SQLITE_READONLY,
    sqlite3.SQLITE_INTERRUPT,
    sqlite3.SQLITE_IOERR,
    sqlite3.SQLITE_FULL,
    sqlite3.SQLITE_CANTOPEN,
    sqlite3.SQLITE_PROTOCOL,
}


class Folder(Store):
    """The memory in a folder that `create` has made."""

    def __init__(self, root: str | os.PathLike[str], vendors: Collection[str] | None = None) -> None:
        self.shelf: Files
        super().__init__(Files(Path(root)), Policy(vendors))


def create(root: str | os.PathLike[str], title: str = "Memory") -> None:
    """Make a folder a memory.  If it is one already, nothing changes."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if not (root / "index.md").exists():
        if not (root / ".gitattributes").exists():
            # Git leaves the ends of the lines as they are, on Windows too.
            _put(root / ".gitattributes", b"* -text\n", root / f".gitattributes.{os.getpid()}.new")
        about = "Written by agent-memory. Each file is an entry in the Open Knowledge Format.\n"
        text = okf.write({"okf_version": okf.VERSION, "title": title, MARK: LAYOUT}, about)
        _put(root / "index.md", text.encode(), root / f".index.md.{os.getpid()}.new")
    _look(root)


class Missing(Refused):
    """There is no memory in the folder, or no folder."""


class Files:
    """The shelf of `Folder`.  A lock lets only one process at a time use the folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._own = root / ".agent-memory"
        self._lock = threading.RLock()
        self._db: sqlite3.Connection
        self._read: dict[str, tuple[str, Entry]] = {}  # entries that were read, with the stamps of their files

    def look(self) -> None:
        """Refused if there is no memory here.  This only reads."""
        _look(self.root)

    @contextmanager
    def use(self) -> Iterator[None]:
        with self._lock:
            try:
                self.look()
                self._own.mkdir(exist_ok=True)
                with self._alone(), self._index():
                    self._finish()
                    self._refresh()
                    self._db.execute("COMMIT")  # whatever the call comes to, no file has to be read again
                    self._db.execute("BEGIN IMMEDIATE")
                    yield
            except OSError as error:
                raise Refused(f"the memory can't be used: {reason(error)}", str(error)) from error
            except sqlite3.Error as error:
                why = str(error) if hasattr(error, "sqlite_errorcode") else "its index is damaged"
                raise Refused(f"the memory can't be used: {why}", f"{self.root}: {error}") from error

    # What is asked of the files

    def get(self, id: str) -> Entry | None:
        row = self._db.execute(
            "SELECT path, problem, stamp, local FROM entry JOIN file USING (path, id) WHERE id = ?", (id,)
        ).fetchone()
        if not row:
            return None
        path, problem, stamp, local = row
        if problem:
            raise Refused(_UNREAD, path)
        if self._read.get(path, ("",))[0] != stamp:
            try:
                self._read[path] = (stamp, files.read(self._text(path), path))
            except (OSError, ValueError) as error:  # it was changed a moment ago
                raise Refused(_UNREAD, f"{path}: {error}") from error
        if self._read[path][1].local_only and not local:  # so was this, and the index doesn't know it yet
            raise Refused("an entry was changed a moment ago, so ask again", path)
        return self._read[path][1]

    def log(self, id: str) -> dict[int, Event]:
        try:
            return _events(self._file(_log(id)).read_bytes())
        except FileNotFoundError:
            return {}
        except (RecursionError, ValueError) as error:
            raise Refused(_UNREAD, f"{_log(id)}: {error}") from error

    def is_gone(self, id: str) -> bool:
        return self._db.execute("SELECT 1 FROM file WHERE path = ?", (removed(id),)).fetchone() is not None

    def ids(self) -> list[str]:
        return [id for (id,) in self._db.execute("SELECT id FROM entry")]

    def with_key(self, key: str) -> list[Entry]:
        return self._entries("SELECT id FROM entry WHERE key = ? AND problem IS NULL", key)

    def rules(self) -> list[Entry]:
        return self._entries("SELECT id FROM entry WHERE rule")

    def confirmed(self) -> list[Entry]:
        wanted = "SELECT id FROM entry WHERE rank = ? AND type != ? AND problem IS NULL"
        return self._entries(wanted, HOLDS.index("confirmed"), EPISODE)

    def tied(self, ids: Collection[str]) -> list[Entry]:
        query = "SELECT DISTINCT id FROM tied WHERE other IN (SELECT value FROM json_each(?)) ORDER BY id"
        return self._entries(query, _list(ids))

    def local_only(self) -> list[str]:
        return [id for (id,) in self._db.execute(_HIDDEN)]

    def citing(self, ids: Collection[str]) -> set[str]:
        return {id for (id,) in self._db.execute(_CITING, (_list(ids),))}

    def search(self, asked: Collection[str], needed: Collection[str], hidden: Collection[str]) -> list[Hit]:
        told = {"asked": _phrases(asked), "needed": _phrases(needed), "hidden": _list(hidden)}
        pieces, length = self._db.execute(_TOTAL, told).fetchone()
        having = {phrase[1:-1]: count for phrase, count in self._db.execute(_HAVING, told)}
        hits = [
            Hit(id, type, place, text, frozenset(held.replace('"', "").split(" ")), *rest)
            for id, type, place, text, held, *rest in self._db.execute(_SEARCH, told)
        ]
        return in_order(hits, having, pieces, length)

    def labels(self) -> dict[str, dict[str, str]]:
        found = self._db.execute("SELECT id, labels FROM entry WHERE labels IS NOT NULL")
        return {id: json.loads(labels) for id, labels in found}

    def used(self, id: str) -> Use:
        row = self._db.execute("SELECT recalled, helped, hurt FROM use WHERE id = ?", (id,)).fetchone()
        return Use(recalled=row[0], helped=row[1], hurt=row[2]) if row else Use()

    def count(self, uses: Mapping[str, Use]) -> None:
        rows = [(id, use.recalled, use.helped, use.hurt) for id, use in uses.items()]
        self._db.executemany("INSERT OR REPLACE INTO use VALUES (?, ?, ?, ?)", rows)

    def fine(self, name: str) -> None:
        self._db.execute("INSERT OR IGNORE INTO fine VALUES (?)", (name,))

    def is_fine(self, name: str) -> bool:
        return self._db.execute("SELECT 1 FROM fine WHERE name = ?", (name,)).fetchone() is not None

    def unread(self) -> dict[str, str]:
        return dict(self._db.execute("SELECT path, problem FROM entry WHERE problem IS NOT NULL ORDER BY path"))

    # What changes the files

    def save(
        self,
        entries: Iterable[Entry] = (),
        events: Mapping[str, Sequence[Event]] | None = None,
        gone: Collection[str] = (),
    ) -> None:
        """All changes are first written down in one file, so that a crash can't leave only some of them done."""
        steps: list[dict[str, Any]] = []
        for id, added in (events or {}).items():
            self._check_free(id, _log(id))
            try:
                at = self._file(_log(id)).read_bytes()
            except FileNotFoundError:
                at = b""
            data = b"" if at.endswith(b"\n") or not at else b"\n"  # an editor may leave out the end of the last line
            data += b"".join(map(as_line, added))
            steps.append({"do": "add", "path": _log(id), "from": len(at), "data": base64.b64encode(data).decode()})
        for entry in entries:
            row = self._db.execute("SELECT path FROM entry WHERE id = ?", (entry.id,)).fetchone()
            path = row[0] if row else files.path(entry.type, entry.id)
            self._check_free(entry.id, path)
            steps.append({"do": "put", "path": path, "text": files.write(entry, path)})
        for id in gone:
            paths = [path for (path,) in self._db.execute("SELECT path FROM entry WHERE id = ?", (id,))]
            steps += [{"do": "put", "path": removed(id), "text": ""}]
            steps += [{"do": "remove", "path": path} for path in (*paths, _log(id))]
        if steps:
            for step in steps:  # before they are written down, because then every call would try them again
                try:
                    _check_change(*self._step(step))
                except (OSError, ValueError) as error:
                    why = f"a file in /{step['path'].split('/')[1]}/ can't be changed: {reason(error)}"
                    raise Refused(why, step["path"]) from error
            self._put(self._own / "unfinished.json", json.dumps(steps).encode())
            self._finish()
            self._reread({step["path"]: self._stamp(step["path"]) for step in steps})

    def _check_free(self, id: str, path: str) -> None:
        """No other entry has the file.  On some systems, one whose name has big letters could."""
        if self._at(path).exists() and not self._db.execute("SELECT 1 FROM entry WHERE id = ?", (id,)).fetchone():
            raise Refused(f"the file {path} belongs to another entry")

    def _finish(self) -> None:
        """Do what is written down, also if a crash stopped it earlier.  Doing it twice changes nothing."""
        plan = self._own / "unfinished.json"
        try:
            steps = [self._step(step) for step in json.loads(plan.read_bytes())]
        except FileNotFoundError:
            return
        except (RecursionError, TypeError, ValueError) as error:
            why = f"{_name(plan)} can't be carried out, so look at it and then delete it"
            raise Refused(why, f"{plan}: {error}") from error
        try:
            for path, start, data in steps:
                self._do(path, start, data)
            plan.unlink()
        except OSError as error:  # `save` looks before, but this can change in a moment
            why = f"{_name(plan)} says what still has to be done, and that is not possible now: {reason(error)}"
            raise Refused(why, str(error)) from error

    def _do(self, path: Path, start: int | None, data: bytes | None) -> None:
        if data is None:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(exist_ok=True)
        if start is None:
            self._put(path, data)
            return
        with path.open("r+b" if path.exists() else "w+b") as file:
            file.seek(start)
            file.write(data)
            file.truncate()

    def _step(self, step: Any) -> tuple[Path, int | None, bytes | None]:
        """The file of a step, from where on it is written, and what.  Without a place it is all new, and without either
        it is removed.  Somebody else may have made the plan, so anything that `save` doesn't write is a ValueError.
        """
        match step:
            case {"do": "remove", "path": str(path)}:
                return self._file(path), None, None
            case {"do": "put", "path": str(path), "text": str(text)}:
                return self._file(path), None, text.encode()
            case {"do": "add", "path": str(path), "from": int(start), "data": str(data)}:
                at = self._file(path)
                if 0 <= start <= (at.stat().st_size if at.exists() else 0):
                    return at, start, base64.b64decode(data, validate=True)
        raise ValueError("a step in it makes no sense")

    def _put(self, path: Path, data: bytes) -> None:
        _put(path, data, self._own / "new")

    # The index

    @contextmanager
    def _alone(self) -> Iterator[None]:
        """Wait until no other process uses the folder.  The lock is not in the index, because that may be deleted."""
        at = self._own / "lock.sqlite"
        with contextlib.closing(sqlite3.connect(at, timeout=WAIT, isolation_level=None)) as lock:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.DatabaseError as error:
                if _damaged(error):
                    raise Refused(f"{_name(at)} has to be empty, so delete it", str(at)) from error
                raise
            yield

    @contextmanager
    def _index(self) -> Iterator[None]:
        (self._own / "new").unlink(missing_ok=True)  # which a crash may have left
        self._db = self._open()
        try:
            yield
            self._db.execute("COMMIT")
        except sqlite3.Error as error:
            self._db.close()
            if _damaged(error):  # the next call builds a new one
                traceback.clear_frames(error.__traceback__)  # Windows deletes no file that a query there still reads
                (self._own / "index.sqlite").unlink(missing_ok=True)
            raise
        finally:
            self._db.close()

    def _open(self) -> sqlite3.Connection:
        if not (self._own / ".gitignore").exists():
            self._put(self._own / ".gitignore", b"*\n")
        try:
            return self._connect()
        except sqlite3.DatabaseError as error:
            if not _damaged(error):
                raise
            (self._own / "index.sqlite").unlink()  # all but the counts can be built again
            return self._connect()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._own / "index.sqlite", timeout=WAIT, isolation_level=None, check_same_thread=False)
        try:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA secure_delete = ON")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] != _INDEX:
                for name in ("found", "piece", "cites", "tied", "entry", "file", "fine"):
                    db.execute(f"DROP TABLE IF EXISTS {name}")
                _build(db)
            if _schema(db) != _sound():  # with a trigger, for example, it could hide a rule or show what is local only
                raise sqlite3.OperationalError("somebody else has made the index")
        except BaseException:
            db.close()
            raise
        return db

    def _refresh(self) -> None:
        """Read again what has changed since the last time."""
        now = {}
        for place in (*PLACES, REMOVED):
            with contextlib.suppress(FileNotFoundError), os.scandir(self.root / place) as found:
                for each in found:
                    is_file = place == REMOVED or each.name.casefold().endswith((".md", ".jsonl"))
                    if each.name in ("index.md", "log.md") or not (is_file or _is_folder(each)):
                        continue
                    if any("\ud800" <= sign <= "\udfff" for sign in each.name):  # it isn't written in UTF-8
                        raise Refused(
                            f"the name of a file in /{place}/ can't be read, and `problems` says which", repr(each.name)
                        )
                    with contextlib.suppress(FileNotFoundError):  # somebody has just deleted it
                        about = each.stat(follow_symlinks=False)
                        path = f"/{place}/{each.name}" if is_file else f"/{place}/{each.name}/"
                        now[path] = _stamp(about)
        before = dict(self._db.execute("SELECT path, stamp FROM file"))
        self._reread(dict.fromkeys(before.keys() - now.keys()) | dict(now.items() - before.items()))

    def _stamp(self, path: str) -> str | None:
        try:
            return _stamp(self._at(path).lstat())
        except FileNotFoundError:
            return None

    def _reread(self, changed: Mapping[str, str | None]) -> None:
        """Take changed files into the index.  Those that are gone have no stamp."""
        marks = {path for path in changed if path.startswith(f"/{REMOVED}/")}
        # A mark and a folder belong to no entry, so they have only their paths.
        ids = {path: path if path in marks or path.endswith("/") else id_at(path) for path in changed}
        self._db.executemany("DELETE FROM file WHERE path = ?", [(path,) for path in changed])
        rows = [(path, ids[path], stamp) for path, stamp in changed.items() if stamp]
        self._db.executemany("INSERT INTO file VALUES (?, ?, ?)", rows)
        for path in changed:
            self._read.pop(path, None)
        # A mark can come alone, for example if Git kept the file because it was changed here.
        known = self._db.execute("SELECT id FROM file UNION SELECT id FROM use").fetchall() if marks else []
        marked = {id for (id,) in known if removed(id) in marks}
        for id in {id for path, id in ids.items() if path not in marks} | marked:
            self._forget(id)
            own = self._db.execute("SELECT path FROM file WHERE id = ? ORDER BY path", (id,)).fetchall()
            self._learn(id, [path for (path,) in own])
        if gone := marked | {ids[path] for path, stamp in changed.items() if not stamp}:
            # Something may have been purged, here or on another machine, and only this leaves no trace of its words.
            self._db.execute("INSERT INTO found (found) VALUES ('rebuild')")
            self._db.execute("DELETE FROM fine")
            self._db.executemany("DELETE FROM use WHERE id = ?", [(id,) for id in gone if self.is_gone(id)])

    def _forget(self, id: str) -> None:
        rows = self._db.execute("SELECT number, terms FROM piece WHERE id = ?", (id,)).fetchall()
        self._db.executemany("INSERT INTO found (found, rowid, terms) VALUES ('delete', ?, ?)", rows)
        for each in _FORGET:
            self._db.execute(each, (id,))

    def _learn(self, id: str, paths: Sequence[str]) -> None:
        """Take the files of an entry into the index.  Of one that can't be read, the index only says so."""
        if not paths:
            return
        notes = [path for path in paths if path.endswith(".md")]
        try:
            if id.endswith("/"):
                is_link = (self.root / id.strip("/")).is_symlink()
                raise ValueError(
                    f"it is a {'link, and none is followed' if is_link else 'folder, and nothing in it is read'}"
                )
            if not all(path.endswith((".md", ".jsonl")) for path in paths):
                raise ValueError("its name has to end in small letters, in .md or .jsonl")
            if self.is_gone(id):
                raise ValueError("it was purged, so it has to be deleted here too")
            if len(notes) != 1:
                raise ValueError("two files have this id" if notes else "there is no entry beside this log")
            if any(path != _log(id) for path in paths if path not in notes):
                raise ValueError("a log belongs into the folder of the episodes")
            entry = files.read(self._text(notes[0]), notes[0])
            if entry.id != id:
                raise ValueError(f"the entry in it has the id {entry.id}")
            texts = pieces(entry, _events(self._file(_log(id)).read_bytes()) if _log(id) in paths else {})
            links = {(id, other) for source in entry.sources if (other := cited(source.resource)) and other != id}
            ties = {(id, other) for other in (*entry.replaces, successor(entry)) if other}
            "".join([entry.key, *texts.values(), *map("".join, links | ties)]).encode()  # half a character fits nowhere
        except (OSError, RecursionError, ValueError) as error:
            why = str(error).encode("utf-8", "backslashreplace").decode()
            # Nobody knows whether it is local only, so it is.
            rule = any(map(self._may_be_a_rule, paths))
            self._db.execute(_ENTRY, (id, (notes or paths)[0], None, None, rule, True, 0, 0, None, why))
            if isinstance(error, OSError):  # that may be over in a moment, so the next call looks again
                self._db.execute("UPDATE file SET stamp = '' WHERE id = ?", (id,))
            return
        about = (entry.type, entry.key, bool(entry.rule), entry.local_only, rank(entry), age(entry))
        labels = json.dumps(dict(entry.labels)) if entry.labels else None
        self._db.execute(_ENTRY, (id, notes[0], *about, labels, None))
        self._db.executemany("INSERT INTO cites VALUES (?, ?)", links)
        self._db.executemany("INSERT INTO tied VALUES (?, ?)", ties)
        for place, text in texts.items():
            said = words(text)
            held = " ".join(terms(said))  # and not the text, so that a text and a question are split in the same way
            row = (id, place, text, len(said), held)
            made = self._db.execute("INSERT INTO piece VALUES (NULL, ?, ?, ?, ?, ?)", row)
            self._db.execute("INSERT INTO found (rowid, terms) VALUES (?, ?)", (made.lastrowid, held))

    def _may_be_a_rule(self, path: str) -> bool:
        """What can't be read may be a rule, unless it says clearly that it is something else, and nothing of a rule."""
        if path.startswith("/rules/") or path.endswith("/"):
            return True
        if path.endswith(".jsonl"):
            return False
        try:
            text = self._text(path)
        except (OSError, ValueError):
            return True
        return files.speaks_of_a_rule(text) or not _TYPE.search(text)

    def _entries(self, query: str, *values: str | int) -> list[Entry]:
        ids = [id for (id,) in self._db.execute(query, values).fetchall()]
        return [entry for id in ids if (entry := self.get(id))]

    def _at(self, path: str) -> Path:
        """Where a file of the memory is.  The path may come from the index or a plan that somebody else has made."""
        if not _is_ours(path):
            raise ValueError("it is no file of a memory")
        return self.root / path.removeprefix("/")

    def _file(self, path: str) -> Path:
        at = self._at(path)
        if wrong := _not_a_file(at):
            raise ValueError(f"it is {wrong}")
        return at

    def _text(self, path: str) -> str:
        return self._file(path).read_text("utf-8")


def _look(root: Path) -> None:
    """Refused if the folder is no memory, because an empty answer would hide that."""
    for at in [root / name for name in ("index.md", ".agent-memory", *PLACES, REMOVED)]:
        if at.is_symlink():
            raise Refused(f"{at.name} is a link, and none is followed", str(at))
    try:
        for at in (root / ".agent-memory").iterdir():
            if wrong := _not_a_file(at):
                raise Refused(f"{_name(at)} is {wrong}", str(at))
    except FileNotFoundError:
        pass
    try:
        if wrong := _not_a_file(root / "index.md"):
            raise Refused(f"index.md is {wrong}", str(root))
        fields, _ = okf.read((root / "index.md").read_text("utf-8"))
    except (FileNotFoundError, NotADirectoryError):
        raise Missing("there is no memory in its folder", str(root)) from None
    except ValueError as error:
        raise Refused(f"index.md can't be read: {error}", str(root)) from None
    if fields.get(MARK) != LAYOUT:
        raise Refused(f"index.md doesn't say that this is a memory with the layout {LAYOUT}", str(root))


def _name(at: Path) -> str:
    """The name of one of our own files, without the folder of the memory."""
    return f"{at.parent.name}/{at.name}"


def _build(db: sqlite3.Connection) -> None:
    for table in f"{_TABLES}{_USES}".split(";"):
        db.execute(table)
    db.execute(f"PRAGMA user_version = {_INDEX}")


def _schema(db: sqlite3.Connection) -> list[Any]:
    return db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()


@functools.cache
def _sound() -> list[Any]:
    """The schema of an index that nobody else has made."""
    with contextlib.closing(sqlite3.connect(":memory:")) as db:
        _build(db)
        return _schema(db)


def _damaged(error: sqlite3.Error) -> bool:
    """The index is not sound.  In doubt it is so, because all but the counts can be built again from the files."""
    code = getattr(error, "sqlite_errorcode", None)
    if code is None:
        return isinstance(error, sqlite3.OperationalError)  # a text in it is not UTF-8, or it is not ours
    return code & 0xFF not in _PASSING  # the rest of the code only says more about the same kind


def _stamp(about: os.stat_result) -> str:
    """Another one, if the file was changed.  Its last part tells that even if a tool has kept the size and the time."""
    return f"{about.st_mtime_ns} {about.st_size} {about.st_ctime_ns}"


def _events(data: bytes) -> dict[int, Event]:
    found: dict[int, Event] = {}
    for number, line in enumerate(data.splitlines(), 1):
        if line.strip():
            event = json.loads(line)
            if event_problem(event):
                raise ValueError(f"line {number} is no event")
            if found.setdefault(event["seq"], event) != event:
                raise ValueError(f"line {number} is another event with the number {event['seq']}")
    return found


def reason(error: OSError | RuntimeError | ValueError) -> str:
    """What went wrong, without the name of the file that the text of an OSError has."""
    return (error.strerror or type(error).__name__) if isinstance(error, OSError) else str(error)


def _check_change(path: Path, start: int | None, data: bytes | None) -> None:
    """An OSError if this can't be done, so that it is not even begun.  A file that is read only stays as it is."""
    is_there = path.exists()
    if is_there:
        path.open("r+b").close()
    if start is None if is_there else data is not None:  # it is replaced, removed or new, so its folder changes
        at = path.parent if path.parent.exists() else path.parent.parent  # which gets a new folder
        if not os.access(at, os.W_OK | os.X_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(at))


def _put(path: Path, data: bytes, new: Path) -> None:
    """Write a file in one step, so that nobody ever sees half of it.  Until then, what is in it stands in `new`."""
    new.unlink(missing_ok=True)
    try:
        with new.open("xb") as file:  # never one that is there, because it could be a link
            with contextlib.suppress(FileNotFoundError):  # who may read the old one may read this one, and nobody else
                mode = stat.S_IMODE(path.stat().st_mode)
                if mode != stat.S_IMODE(new.stat().st_mode):
                    new.chmod(mode)
            file.write(data)
        for wait in (0.01, 0.1, 0.5, None):
            try:
                os.replace(new, path)
                return
            except PermissionError:  # on Windows, as long as another program has the file open
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException:
        with contextlib.suppress(OSError):
            new.unlink()
        raise


def _is_folder(found: os.DirEntry[str]) -> bool:
    """One that a person may have made to put entries in order.  Programs hide theirs with a dot.

    A link counts as one too, because it may lead to a folder, and nobody follows it to find out.
    """
    return not found.name.startswith(".") and (found.is_symlink() or found.is_dir(follow_symlinks=False))


def _not_a_file(at: Path) -> str:
    """What is there instead of a file.  A link could lead to any file of this machine, and a pipe never ends."""
    try:
        mode = at.lstat().st_mode
    except FileNotFoundError:
        return ""
    return "" if stat.S_ISREG(mode) else "a link, and none is followed" if stat.S_ISLNK(mode) else "no file"


def _is_ours(path: str) -> bool:
    """It is the path of a file that a memory can have."""
    top, place, name = path.split("/") if path.count("/") == 2 else ("no", "", "")
    return not top and place in (*PLACES, REMOVED) and name not in ("", ".", "..") and not set(name) & {"\\", ":"}


def _log(id: str) -> str:
    return f"/{files.FOLDERS['Episode']}/{id}.jsonl"


def removed(id: str) -> str:
    return f"/{REMOVED}/{hashlib.sha256(id.encode()).hexdigest()[:32]}"


def _list(ids: Iterable[str]) -> str:
    return json.dumps(sorted(ids))


def _phrases(terms: Iterable[str]) -> str:
    return _list(f'"{term}"' for term in terms)
