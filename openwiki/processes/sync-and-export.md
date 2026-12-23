---
id: processes-sync-and-export
type: process
title: Out of the folder
description: How a memory goes to other machines through Git, and to other tools as a copy.
tags: [git, sync, export]
links:
  - rel: depends-on
    to: components-folder
  - rel: depends-on
    to: concepts-reading
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-657194de1798affdd8f30661
    resource: repo://src/agent_memory/export.py
  - id: openwiki-source-ae5a0d5318e70fe275a81a5c
    resource: repo://src/agent_memory/folder.py
  - id: openwiki-source-ccf9caae193a48cd9ca1c1bd
    resource: repo://src/agent_memory/store.py
  - id: openwiki-source-c8a27e403bb73ef523912e28
    resource: repo://src/agent_memory/sync.py
  - id: openwiki-source-4574ef66fd46215c747a252f
    resource: repo://src/agent_memory/wire.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# Out of the folder

A memory leaves its [folder](../components/folder.md) in two ways. `sync` shares the record itself with other machines of the same project. `export` makes a copy of what one [reader](../concepts/reading.md) may see, for tools that know nothing of our rules. How to use them is in [docs/START.md](../../docs/START.md) and [docs/ADOPTION.md](../../docs/ADOPTION.md).

## Sync

The folder is a Git repository of its own, or a worktree, with nothing else in it. `sync.py` runs the `git` that is installed, with the login that it finds. `refs/agent-memory/<branch>` is the last commit that was the same here and at the remote.

```mermaid
flowchart TD
    A["Take what has changed into a local commit"] --> B["Fetch the branch, if it is new"]
    B --> C{"Same entry changed here and there?"}
    C -- no --> D["Put the files together"]
    C -- yes --> E["Stop, until somebody says which one holds"]
    E -- "--keep" --> D
    D --> F["One commit on top of the remote's"]
    F --> G["Scan all of it for secrets"]
    G --> H["Push"]
    H -- "somebody was faster" --> B
```

- **Entries are never merged line by line.** For each file one of the two versions is taken whole. Git would put two changes of one entry together, and then a person may have confirmed what they never saw.
- **A person's word needs a person.** If the version that would be dropped was settled by somebody with more weight than the other, or by a person, `--keep` needs `--by human:NAME`. That person sees the title, status and dates of both versions, or that one was deleted or can't be read, and says yes. Nobody else has to wait for the folder until then.
- **A purge wins over every change.** If either side has the mark of a purge, the entry goes, whatever was changed in it elsewhere.
- **What is sent is one commit.** It has the files as they are now, and no older local commits. So what was purged before it was ever sent doesn't go out, and neither does the name of whoever made a commit by hand. The commit names only `agent-memory`.
- **Only a memory goes in or out.** If the branch has a link in it, or a file outside of the memory's folders, nothing is loaded or sent. Only a `README.md` and a `.gitignore` may stand beside the memory. The same holds for what somebody has committed or staged by hand here. What stands between the entries and isn't named like one, such as an editor's backup copy, stays on this machine. If it is on the branch already, the next sync takes it off, because a purge would not find it there. A secret in what would be sent stops it too.
- **Nothing is forced.** The one exception is `--new-history`, with which a person drops all older versions from the branch. The new first commit names the first one that the memory ever had. By this, other machines know that it is the same memory, and go on with what they have changed.

Loading comes before saving. So a sync that stops may have loaded what was new, but what was changed here is still here, unless `--keep theirs` gave it up or the entry was purged elsewhere, and it can be run again. If a push fails because somebody else was faster, it starts again, three times in all. Afterwards the answer also counts entries that contradict each other, such as two for the same key that two machines have confirmed.

## Export

`export` asks `Store.everything` for what this reader may see, and writes it into a new folder: whole, or not at all. A project that is `sealed` gives no copy, and neither does a memory in which a file can't be read, because the copy could not say what it lacks.

- Each folder in the copy gets an `index.md`, which the record has only at its top, because every session would change it and merges would clash.
- `index.md` at the top says for whom the copy is. It doesn't have the mark of a memory, so no call takes it for one.
- An entry whose replacement the reader may not see is shown as withdrawn, and not as replaced by something that is missing.
