---
id: quickstart
type: guide
title: Quickstart
description: What agent-memory does, which page answers what, and which file to open first.
tags: [start]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
  - id: openwiki-source-2bae37f186b8d506a5684d08
    resource: repo://src/agent_memory/api.py
  - id: openwiki-source-8a9f40677a192a3ea9b96a82
    resource: repo://src/agent_memory/cli.py
  - id: openwiki-source-ae5a0d5318e70fe275a81a5c
    resource: repo://src/agent_memory/folder.py
  - id: openwiki-source-2f7e1778ef08b7723db5d344
    resource: repo://src/agent_memory/policy.py
  - id: openwiki-source-054f8d533abd5f936e1d4b13
    resource: repo://src/agent_memory/project.py
  - id: openwiki-source-fab7109e0c1ff19d47a423f0
    resource: repo://src/agent_memory/server.py
  - id: openwiki-source-1b92de0ffc32a023e9354d7d
    resource: repo://src/agent_memory/standin.py
  - id: openwiki-source-ccf9caae193a48cd9ca1c1bd
    resource: repo://src/agent_memory/store.py
  - id: openwiki-source-a691d7f599a83ed4d6313a85
    resource: repo://tests/test_layers.py
  - id: openwiki-source-2474212d3cebf96cd7d1f586
    resource: repo://tests/test_server.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# Quickstart

agent-memory keeps what AI agents learn in a project: decisions, rules, and what happened in each run. A memory is a folder of plain files, and its index can be built from them again. Only the counts of how often an entry was used are lost with it. The package is a library, a command line and an MCP server. It uses only Python's standard library.

To use it in a project, read [docs/START.md](../docs/START.md). The design and its reasons are in [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md), and what is still to come in [docs/ROADMAP.md](../docs/ROADMAP.md). This wiki is for whoever changes the code, and says how it works now.

## Which page answers what

| Question | Page |
| --- | --- |
| What is in an entry, who may confirm it, and what happens to the one it replaces? | [Entries](concepts/entries.md) |
| Why did an agent get this answer, and not another one or none? | [What a reader gets](concepts/reading.md) |
| What is on the disk, and what if somebody edits a file or the program is killed? | [The folder and its index](components/folder.md) |
| How does a memory get to another machine or into another tool? | [Out of the folder](processes/sync-and-export.md) |
| What has to pass before a change goes in, and which test holds which promise? | [Changing the code](processes/changing-the-code.md) |

## How a call goes through the code

What another program can rely on is the protocol `Memory` in `api.py`. `Store` in `store.py` carries it out. It has the rules on who may see and change what, but doesn't know where the entries are. That is the task of a shelf, and there are two: `Files` in `folder.py`, and `Dicts` in `standin.py`, which forgets everything when the program ends and serves tests.

```mermaid
flowchart LR
    CLI["cli.py"] --> P["project.py: finds the settings"]
    CLI -- "mcp" --> MCP["server.py: tools for agents"]
    P --> S["store.py: who may see and change what"]
    MCP --> S
    S --> F["folder.py: files and index"]
    S --> D["standin.py: for tests"]
    F --> O["files.py, okf.py: an entry as text"]
```

- **The command line** (`cli.py`) looks for the project's settings from the current folder upwards, and answers in JSON or, for a question with `--text`, as a model would see it. Its exit code says whether all was done. A rule that speaks against an action has a code of its own. Some commands go beyond the protocol: `sync`, `export` and `problems`.
- **The MCP server** (`server.py`) is started by the command `agent-memory mcp`. It offers the questions as tools, and with `--write` also what an agent may write: to suggest, to dispute, and to say what helped. A tool that needs a part which is switched off is missing. Whoever starts it says which vendor's model reads the answers, so the model can't.
- **A call never raises an error.** An answer has a field `problem`, and a store that could not look says so there. Inside, a refusal is the exception `Refused`, which `call` in `store.py` turns into an answer.

## Words that the code uses

| Word | Meaning |
| --- | --- |
| Entry | One memory: a file with fields and a text |
| Episode | The entry of one run, with a log of its events beside it |
| Hidden | Marked as local only, citing something that is, or in a file that nobody can read. A model at a vendor never learns what it is |
| Part | One of `decisions`, `runs` and `rules`. A project switches each on by itself |
| Purge | To delete an entry with all that cites it. Older versions on a Git branch stay until a person begins a new history there |
