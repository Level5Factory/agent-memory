---
id: concepts-entries
type: concept
title: Entries
description: What a memory consists of, and how an entry is suggested, settled, replaced and purged.
tags: [entries, decisions, episodes]
links:
  - rel: relates-to
    to: concepts-reading
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-8a9f40677a192a3ea9b96a82
    resource: repo://src/agent_memory/cli.py
  - id: openwiki-source-02ff7a03267d4223a778ef25
    resource: repo://src/agent_memory/entry.py
  - id: openwiki-source-d33b46f79a95551eaffbd57a
    resource: repo://src/agent_memory/files.py
  - id: openwiki-source-2f7e1778ef08b7723db5d344
    resource: repo://src/agent_memory/policy.py
  - id: openwiki-source-054f8d533abd5f936e1d4b13
    resource: repo://src/agent_memory/project.py
  - id: openwiki-source-7f583c23ef137ccfd79b6bb5
    resource: repo://src/agent_memory/scan.py
  - id: openwiki-source-fab7109e0c1ff19d47a423f0
    resource: repo://src/agent_memory/server.py
  - id: openwiki-source-ccf9caae193a48cd9ca1c1bd
    resource: repo://src/agent_memory/store.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# Entries

An entry is one memory. Decisions, rules, episodes and types that a project makes up all have the same fields, which `Entry` in `entry.py` lists and explains. [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#what-every-memory-carries) says what they are for. `problems` says why an entry can't be kept as it is, and `missing` what a new one has to say as well. A file from another tool is kept without that second part, so who wrote it and when can stay unknown. A missing id is taken from the name of the file, and a missing title from the id.

## From a suggestion to a decision

```mermaid
stateDiagram-v2
    state "holds: assumed, confirmed or disputed" as holds {
        [*] --> assumed: propose
        assumed --> confirmed: settle
        confirmed --> disputed: settle
        assumed --> disputed: settle
        disputed --> confirmed: settle
        confirmed --> assumed: record, for episodes only
    }
    [*] --> holds
    holds --> withdrawn: settle
    holds --> superseded: an entry that replaces it is confirmed
    withdrawn --> [*]
    superseded --> [*]
    superseded --> withdrawn: what replaced it is purged
```

Anybody with enough weight can dispute an entry, and only a person or a check can confirm or withdraw one.

- **Whoever settles has a weight:** 2 for a name that starts with `human:`, 1 for `process:`, and 0 for any other. An entry has the most weight that anybody who settled it has, and whoever has less can't settle it. So an agent can dispute a suggestion, but not what a person has confirmed, and a check can't confirm what a person has disputed.
- **Memory can't know who calls it.** It takes the name that it is given. So the callers guard it: the command line asks a person to type `yes` in a terminal, and the MCP server has no tool that confirms, withdraws or purges, and takes no agent that calls itself a person or a check.
- **A project names its checks.** If `memory.toml` leaves out `checks`, no check can settle anything. In code, a `Policy` that says nothing about them allows any.
- **An exact key has one confirmed entry at a time.** To confirm a second one that is true at the same time is refused, unless it says that it replaces the first. Two that hold one after the other are fine. An edit by hand or a sync can still bring two together, and the command `problems` names them.
- **What replaces another entry does so only once it is confirmed.** Until then the old one holds, and the new one reads "would replace".
- **The end is an end.** What was withdrawn or superseded can't be settled again, or nobody could say later when it was believed. A new entry takes its place.

## Two pairs of dates

`true_from` and `true_until` say when something held in the world, and `learned_at` and `dropped_at` when memory began and stopped believing it. An episode counts as learned at its first event. The end is not part of the time: `true_until: 2026-06-01` is no longer true on that day.

## Episodes

`record` takes the events of a run and makes an entry of the type `Episode`, which nobody can suggest by hand. The id of the entry is the name of the run if that has only small letters, digits, dots, dashes and underscores and is safe as the name of a file. Any other name, also one that looks like such a hash, gets an id made from a hash.

- Each event has a number. The same event can be sent again, and another one with the same number is refused.
- As long as no task was closed in a run, it has no end, and a recall can't find it. The first event `task-closed` changes that, and then new events are found too.
- New events make a confirmed episode assumed again, because nobody has confirmed what is new. An agent can also mark a run as local only later on, and that alone leaves its status as it is.

## What never gets in

`scan.py` looks for passwords and keys. In the data of an event they are cut out and counted in the answer. In a suggestion they refuse all of it, and so does a name that holds one. The scan knows the common forms and can miss others, which the top of the file lists. What was missed can only be purged.

## A purge

`purge` needs the name of a person. It deletes the entries and all that cites them, however far that goes. If that would take along something that a person has settled, it is refused until that is named as well. What only replaced a purged entry stays, without the id, and what was replaced by one becomes withdrawn, because it must not become true again. How the files go is in [The folder and its index](../components/folder.md), and what an answer shows of an entry in [What a reader gets](reading.md).
