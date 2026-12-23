---
id: components-folder
type: component
title: The folder and its index
description: How the files stay the record, how the index follows them, and how a change survives a crash.
tags: [files, sqlite, okf]
links:
  - rel: part-of
    to: quickstart
  - rel: depends-on
    to: concepts-entries
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-d33b46f79a95551eaffbd57a
    resource: repo://src/agent_memory/files.py
  - id: openwiki-source-ae5a0d5318e70fe275a81a5c
    resource: repo://src/agent_memory/folder.py
  - id: openwiki-source-1c00d5f511d5cb38001fb803
    resource: repo://src/agent_memory/okf.py
  - id: openwiki-source-ccf9caae193a48cd9ca1c1bd
    resource: repo://src/agent_memory/store.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# The folder and its index

`Files` in `folder.py` is the shelf of a real memory. [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#one-record-and-everything-else-built-from-it) says what each folder in it is for. The files are the record. People, Git and other tools change them at any time, and nobody tells memory about it. So each call begins by looking.

## What a call does

1. `look` refuses a folder that is no memory, because an empty answer would hide a mistyped path. `index.md` has to say that it is one, in the layout that this version knows.
2. `_alone` waits up to 20 seconds for other processes. The lock is a file of its own, because the index may be deleted at any time.
3. `_index` opens the index, or builds a new one.
4. `_finish` carries out what a killed program has left undone.
5. `_refresh` compares the time and size of each file with the index, and reads the entries again whose files differ.
6. Then the call itself runs.

## Entries as files

`files.py` turns an entry into the fields of the Open Knowledge Format and back, and `okf.py` reads and writes that format. The rules behind it:

- What OKF has a field for goes there, and the rest under names that start with `x-agent-memory-`.
- Every value is written as JSON, which is valid YAML. Read is only that, and the plain words and dates that a person would type. Any other line is an error that names it, and never a guess.
- Somebody who edits a file may change OKF's `status` and not know ours. If the two don't fit together, OKF's fields count. If the file names a later day for its last change than for its confirmation, it is no longer confirmed. An edit by hand that leaves that day as it was goes unnoticed.
- `write` reads its own text again, with the ends of the lines as on Linux. If the entry doesn't come back as it was, it isn't written.
- A name that is nearly one of memory's own fields is an error too. If `x-agent-memory-local-only` with a wrong letter were passed over, a hosted model could see the entry. Any other unknown field is kept as it is. In what a rule looks for, an unknown one is an error, because the rule could match more than it should.

## What can't be read

One bad entry doesn't stop the others, unless its name isn't even UTF-8. The index keeps it with the reason and treats it with care: it counts as local only, since nobody knows, and as a rule, unless it is a log or says clearly that it is something else. Then `preflight` answers `not checked`. `recall`, `standing` and `get` say how many such files there are, and the command `problems` names them. The same holds for a link, a folder in a folder, and a file whose entry was purged. If two entries have the same id, neither is read.

## A change is whole or not at all

`save` first checks that every step can be done. Then it writes all steps into `.agent-memory/unfinished.json`, does them, and deletes that file. If the program is killed in between, the next call does them again, which changes nothing that was done already. A file gets its new text under another name and is then moved to its place, so nobody sees half of one. Only a log is written to directly, from the place on that it had before.

## The index

It is SQLite, with `fts5` for the words, and it holds all that a call has to look up without opening every file. If its version or its tables aren't what this package makes, it is built again. A foreign one could have a trigger that hides a rule. One that is too damaged to be opened is built again too. If the damage only shows later in a call, the call says so and deletes the index, and the next one builds a new one. Lost are only the counts of use, because the files don't have them.

Two things in it are for the sake of a purge. SQLite overwrites what it deletes, and the search is built anew once a file is gone, so that no words of it are left there.

## The mark of a purge

For each entry that it deletes, a purge puts an empty file into `removed/`, whose name is a hash of the id. No entry with that id is ever taken again, even if its file comes back from another machine. How a purge reaches the other machines is on the page [Out of the folder](../processes/sync-and-export.md), and what it takes along in [Entries](../concepts/entries.md#a-purge). The way back to the start is the [quickstart](../quickstart.md).
