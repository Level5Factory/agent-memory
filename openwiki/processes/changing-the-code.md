---
id: processes-changing-the-code
type: process
title: Changing the code
description: Which tests hold which promise, and what a change has to bring along.
tags: [tests, contract, benchmark]
links:
  - rel: depends-on
    to: concepts-reading
  - rel: relates-to
    to: components-folder
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-31851da5992a358177de6f42
    resource: repo://bench/__main__.py
  - id: openwiki-source-e62f355cdcfabf891f3a36b0
    resource: repo://bench/histories.py
  - id: openwiki-source-e76b88236479fdb5efa69d6e
    resource: repo://bench/model.py
  - id: openwiki-source-5b679d8d3afb1890033d6f94
    resource: repo://bench/run.py
  - id: openwiki-source-f034207936af6a0ad378001a
    resource: repo://bench/ways.py
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
  - id: openwiki-source-2bae37f186b8d506a5684d08
    resource: repo://src/agent_memory/api.py
  - id: openwiki-source-05e8c15ccfaff415cc8b0a42
    resource: repo://src/agent_memory/contract.py
  - id: openwiki-source-ae5a0d5318e70fe275a81a5c
    resource: repo://src/agent_memory/folder.py
  - id: openwiki-source-5a85a51e4733099e9cec3f27
    resource: repo://tests/test_contract.py
  - id: openwiki-source-a5cbb26c1a03a74a0761eccd
    resource: repo://tests/test_folder.py
  - id: openwiki-source-a691d7f599a83ed4d6313a85
    resource: repo://tests/test_layers.py
  - id: openwiki-source-34f19409acce27bb03b9d119
    resource: repo://tests/test_limits.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# Changing the code

[AGENTS.md](../../AGENTS.md) has the rules and the commands to run. It also says how a pull request is reviewed and merged, and how this wiki is kept up to date. Beside the tests of each part, three kinds of test hold what the documents promise, and a judge measures whether a memory helps.

## The contract

`contract.py` belongs to the package, because whoever writes another store needs it. Each function with `@promise` is a case, and its docstring is the promise. `failures(make)` runs all of them against the stores that `make` returns, and needs no test runner.

`tests/test_contract.py` tests the tests: for each promise there is at least one planted fault, a small change that breaks the store in memory, and the case has to notice it. So a new promise needs a fault too, or this test fails. `tests/test_folder.py` runs the same cases against a folder.

A rule on who may see or change what belongs into `Store`, and then holds for every shelf. If it is part of the interface, it gets a case, and `INTERFACE` in `api.py` goes up. What only one shelf does is tested beside that shelf.

## The layers

The table *Layers* in [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#layers) is read by `tests/test_layers.py`. A part may import only parts above it and the standard library. A new file needs a row in the right place. The same file tests that importing the package starts no process, no thread and no connection.

## The limits

`tests/limits.toml` has numbers for what a model pays for most often, and for how much is found:

| Group | What it measures |
| --- | --- |
| `fixed_chars` | What stands at the start of every prompt: the tools, the instructions, and what `standing` adds to its texts |
| `step_chars` | What an answer adds to the newest message, without what the entries say |
| `stable_share` | How much of a text stays the same if something changes, from its start on |
| `right_share` | How many of the judge's questions have all that their answer needs in a recall |

A number that gets worse fails the test. So does one that gets better by more than 2%, or by more than 0.02 if it is a share, until the better number is in the file. So what was won once stays, and nobody saves tokens by finding less without anybody noticing. `pytest tests/test_limits.py -rA` shows the numbers.

## The judge

`bench` says whether a memory helps, and compared with what: no memory, the full history, and keyword search over the raw text. It makes up histories in which people say things, correct themselves and are late, and knows the right answer for every date. No text of a real project is in it.

```sh
python -m bench --store agent_memory.standin:InMemory
```

- **It costs nothing by default.** In the place of a model stands a reader that makes no mistake, so a wrong answer means that something was missing in what it got to read. This says nothing about how well a real model copes with it.
- **A real model is a command** that reads a prompt and prints an answer. Nothing is sent without a price and a limit, and answers are kept, so that none is paid for twice. Only the owner decides on such a run.
- **A difference counts** only with at least three histories and, for a real model, three runs, and only if it is larger than what separates one history or run from another.

What was found so far, with its method, is in [docs/EVIDENCE.md](../../docs/EVIDENCE.md).

## Where faults hide

- **Side channels.** A hosted reader must not learn which entries are hidden or what they say, neither from an order, a count, an error nor a refused write. See [What a reader gets](../concepts/reading.md#hidden-entries).
- **Windows.** It ends lines in another way, deletes no file that is open, and has names that no file may have. The tests run on Linux and there, on Python 3.11, the oldest that is supported, and on 3.13.
- **Other hands in the folder.** Any file can be changed, moved or deleted between two calls, and anybody could have made the folder. See [The folder and its index](../components/folder.md).
