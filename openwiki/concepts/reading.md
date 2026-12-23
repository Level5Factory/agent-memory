---
id: concepts-reading
type: concept
title: What a reader gets
description: Who may see what, how recall, standing and preflight choose, and how an answer says what is missing.
tags: [recall, privacy, prompt-caching]
links:
  - rel: depends-on
    to: concepts-entries
verified:
  - by: openwiki/0.11.0
    at: 2026-12-23T03:28:02.437Z
sources:
  - id: openwiki-source-2bae37f186b8d506a5684d08
    resource: repo://src/agent_memory/api.py
  - id: openwiki-source-ae5a0d5318e70fe275a81a5c
    resource: repo://src/agent_memory/folder.py
  - id: openwiki-source-2f7e1778ef08b7723db5d344
    resource: repo://src/agent_memory/policy.py
  - id: openwiki-source-054f8d533abd5f936e1d4b13
    resource: repo://src/agent_memory/project.py
  - id: openwiki-source-fab7109e0c1ff19d47a423f0
    resource: repo://src/agent_memory/server.py
  - id: openwiki-source-ccf9caae193a48cd9ca1c1bd
    resource: repo://src/agent_memory/store.py
  - id: openwiki-source-4574ef66fd46215c747a252f
    resource: repo://src/agent_memory/wire.py
  - id: openwiki-source-34f19409acce27bb03b9d119
    resource: repo://tests/test_limits.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-23T03:28:02.437Z" }
---

# What a reader gets

Every question names its `Reader`. `HERE` is a person or a model on this machine, and sees everything. Any other reader is a model at a vendor. It gets what the project allows that vendor, without what is marked as local only.

## From the settings to a refusal

`project.memory` finds `memory.toml` in the current folder or above it, up to the top of the Git repository, and no further. `agent-policy.toml` beside it names the vendors. A mistake never opens anything:

- Without a list of vendors, or with one that can't be read, no hosted model gets anything, and the answer says why.
- A part that `memory.toml` doesn't name is off. A call that needs only such parts is refused, because an empty answer would say that there is nothing.
- `AGENT_MEMORY` turns memory off for a reviewer. Every value but `on` does, so a typing mistake switches it off.
- Without any settings, `memory` still gives a store. Each call that needs the memory then answers with the reason.

## Hidden entries

For a hosted model, an entry is hidden if it is local only, if it cites a hidden one, or if nobody can read its file and so nobody knows. The model must not learn which entries these are or what they say, and this takes more than leaving them out:

- `_view` takes the ids of hidden entries out of what an entry says that it replaces, and that replaced it.
- A search counts no words of hidden entries. So the order of an answer says nothing about them.
- Three things it does get to know. `problem` says how many files can't be read. `partial` says that something is hidden, whatever the question was. `preflight` obeys a hidden rule: the answer can be `deny` with no rule to show for it, because a rule that is passed over in silence would be worse.
- An error says in `why` what anybody may read, and in `about` what only somebody on this machine may, such as where the memory is.
- Through the MCP server, an agent that names a hidden entry in a write hears the same as for one that doesn't exist.

## How each call chooses

| Call | What it takes | Order |
| --- | --- | --- |
| `recall` | What shares a word with the question that says something. Small words such as "the" make no match, unless there is nothing else in the question, but they count for the order | By the sum of how rare the found words are, then confirmed before assumed before disputed, then the newest |
| `standing` | All that is confirmed and true now, without episodes | From what was confirmed first to what was confirmed last |
| `get` | All with exactly this key, also what no longer holds | What is confirmed and true now, then the newest |
| `preflight` | The rules that match the tool and the text | The strictest answer, and a rule that nobody confirmed only warns |

The words of a question are split just as those of an entry. That is why `words` in `store.py` does it for both, and the index only gets the result.

## The budget

The entries that `recall` and `standing` give never take more than the budget, as `size` estimates it: one token for three bytes. Of an episode, `recall` shows only the events that match, and each one counts for itself. If a piece doesn't fit, it goes on with smaller ones, up to a limit, so that one long entry doesn't end the answer. `standing` goes by the moment at which an entry was first confirmed. It fills the budget from the newest one backwards, and then puts the oldest first.

## Prompt caching

A vendor keeps the start of a prompt in its cache and reads it for less, as long as not one sign in it changes. So the same question gets the same text as long as nothing has changed, and what is new comes last:

- What is confirmed for the first time goes to the end of `standing`. What was there stays as it was. That ends, for example, once the budget is full, once the time of an entry begins or ends, or once one is disputed, withdrawn or replaced. One that is confirmed again after a dispute stands where it stood before.
- The tools of the MCP server depend on the settings and on `--write`, not on what is in the memory.
- How often an entry was used isn't shown by any of these calls but `explain`.

[docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#prompt-caching) says where in a prompt each answer belongs. The limits for all this are in `tests/limits.toml`, see [Changing the code](../processes/changing-the-code.md).

## "Could not look" is not "nothing found"

An answer has a `problem` if memory could not look. `recall`, `standing` and `get` also have one if a file can't be read, because what is in it is missing. `left_out` counts what didn't fit into the budget. To a hosted model, `partial` says that some memories may be hidden. `preflight` answers `not checked` as soon as something stops it, and `clear` only means that no rule speaks against the action. Nothing here is a permission.

As text for a model, `wire.py` writes these three as sentences at the end of the answer. Only a `clear` stays one word, because there is one before each use of a tool. `shown` in `store.py` writes titles, texts and sources so that they can't be taken for another entry: each line of a text starts with `>`, and signs that a person couldn't see are shown as another one. What can happen to an entry between two questions is on the page [Entries](entries.md).
