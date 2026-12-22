# Architecture

agent-memory will let AI agents keep what they learn: what was decided, what was tried, what is true and what works. It is a small library, a command line and an MCP server. Any project can install it, agents from any vendor can use it, and a project switches on only the parts that improve its work.

**Status:** a plan. Nothing is built yet. It answers the [specification](SPEC.md), and the build order is in the [roadmap](ROADMAP.md).

## What is settled, and what is proposed

The project's owner settled these:

- The [specification](SPEC.md).
- Other projects can use it directly, and each takes only the parts that add value for it.
- Agents and models from any vendor can use it.

The project's standing instructions add two more:

- [agent-cognition](https://github.com/Level5Factory/agent-cognition) owns what is inside a live run, and memory owns what outlives it. The engine works without memory.
- This repository is public, so nothing from a private project goes into it.

Everything else in these documents is a **proposal** until the owner confirms it. These choices matter most:

| Choice | Proposed | The alternative |
| --- | --- | --- |
| How projects in one organization share memory | Each project's memory is private to it. A project can opt in to a shared shelf, where a person approves each entry. A project can also be sealed. | No sharing at all: simpler, but projects repeat each other's work |
| Where memories live | In plain files on a separate branch of the project's own private repository. A public project uses a private repository in its organization. | A private storage bucket: a deleted secret is gone for good, but it is one more outside service |
| Who approves a learned skill or rule | Tests, inside the project that learned it. A person, before it goes on the shared shelf. | A person approves every one: safer and slower |
| Which AI vendors may receive private memory | Only those that a project names, on accounts whose terms rule out training | One set of vendors for every project: quicker, but it covers projects nobody has thought about |
| Which models the tests use | Claude Opus 5.6, GPT-6.2 Sol and GPT-6 Luna | Any set from at least two vendors |

## One record, and everything else built from it

```mermaid
flowchart TD
    U["Any project, or agent-cognition"]
    U -- "get, set" --> S["Scratchpad<br/>values of one session, which expire with it"]
    U -- "record" --> R["Decisions and episodes<br/>plain files: the record"]
    R --> C["Consolidation<br/>extract, merge, check conflicts"]
    C --> D
    subgraph D["Derived memory: can be rebuilt from the record"]
        F["Fact graph"]
        K["Skills"]
        L["Rules"]
    end
    R --> P["Recall and packing<br/>search, rank, cut to the budget"]
    D --> P
    P -- "recall, preflight" --> O["Back to the caller<br/>with sources, status and confidence"]
    D -- "forgetting" --> A["Archive<br/>no longer recalled, still explainable"]
```

If an extracted fact or skill turns out wrong, it is thrown away and rebuilt, because the episode it came from is still there.

- **The record** is plain text in Git: one file per decision, and one append-only file per session for episodes. Parallel sessions never write to the same file, so their memories merge without conflicts. The format is documented, so a program in any language can read it.
- **SQLite is only an index**, built from those files. Losing it costs nothing, and it needs no server.
- **Vectors are made on the same machine** by a local open model, so no other service sees the text. The model's name is stored with the index, and changing the model rebuilds it.

## Rules that no part may break

1. **Episodes are never edited.** A summary stands beside them and never replaces them.
2. **A person's decisions are never forgotten automatically.** The same goes for rejected approaches and audit records.
3. **Nothing crosses between organizations.** The package has no function that does it.
4. **Stored text is data, never instructions.** Only a person or a passing test confirms an entry, whichever vendor's agent wrote it.
5. **"Could not check" is never a pass**, and memory never grants a permission.
6. **Missing memory is said out loud.** A recall that could not look says so, instead of returning nothing.
7. **The core installs nothing.** It uses Python's standard library, runs no service, and imports no vendor's package. Vector search, the MCP server and model adapters are optional extras.
8. **Memory stays out of the path of live systems.** It serves development and research, and holds no credentials or account data. A secret scan runs before anything is written.
9. **A reviewer can run without it.** One setting turns it off.

## What every memory carries

| Field | Meaning |
| --- | --- |
| Scope | Session, project or organization |
| True from, true until | When the fact held in the world |
| Learned at, dropped at | When memory started and stopped believing it |
| Sources | The episodes it came from, and the kind of each source: a check or test, a person, a tool, a model or outside text |
| Status | Assumed or confirmed, and later disputed, superseded, withdrawn or archived |
| Confidence | Set by the kind of source and later outcomes, never by how sure the text sounds |
| Use | How often it was recalled, and whether that helped |
| Decided by | For a decision: who made it, their exact words, and whether it is a person's decision or an agent's suggestion |
| Labels | A project's own fields |
| Written by | The person or agent that wrote it, with the agent's vendor and model |
| Local only | Set when an entry may never go to a hosted model |

The two pairs of dates answer both "what was true in March?" and "what did the agent believe in March?".

## The calls

They are published as typed definitions with contract tests, in `agent_memory.api`, so that any project can check that it uses memory correctly.

| Call | What it does | Promise |
| --- | --- | --- |
| `record(events)` | Appends a batch to the episode log. A `task_closed` event marks a task boundary. | Never blocks a run |
| `recall(query, budget)` | Returns ranked memories with sources, status, confidence and size, limited to what the named reader's vendor may see | Never exceeds the budget by its own estimate |
| `preflight(action)` | Returns the rules that match a planned action: warn, ask or deny | Local, no model, no network, under 10 ms |
| `feedback(ids, outcome)` | Says whether the recalled memories helped | Feeds ranking and forgetting |
| `get(key)` | Returns the current decision or fact for an exact key, or the results recorded for a vendor and model | Always the same order, and withdrawn entries are marked |
| `propose(fact)` | Suggests a belief or a decision, with its evidence | Refused without a source |
| `explain(id)` | Shows a memory's sources, its history and what replaced it | Works for archived memories too |
| `consolidate()` | Runs the consolidation pass, at the end of a task or on a schedule the project already has | Can be stopped and resumed |
| `purge(ids)` | Really deletes a secret or personal data, and everything derived from it | Leaves only a marker that something was removed |

The scratchpad has its own `get` and `set`, for one session only.

## The border with agent-cognition

Memory never imports the engine. The engine uses the first five calls, and keeps running if memory is slow, fails or is switched off.

| Topic | Memory | The engine |
| --- | --- | --- |
| Working memory | Keeps the scratchpad. No other agent can recall it. | Fills it with its live state, and decides what is in the active context |
| Context budget | Returns items in priority order with estimated sizes | Sets the budget, and cuts from the end if its own count differs |
| Failures | Counts repeats, turns them into rules, and returns those that match an action | Diagnoses the cause, records it, and enforces the rules |
| Skills | Stores, versions, promotes and retires them, and never runs code | Runs them in its sandbox and reports the result |
| Current state | Holds what was believed, and when | Trusts what it observes live, and sends that back as evidence |
| Handing work over | Returns only what the receiver's vendor may see, with ids that lead to the source | Names the receiver's vendor, and copies the facts in so that the handoff stands alone |

## Why it is built this way

The evidence, the storage test and the sources are in [EVIDENCE.md](EVIDENCE.md). How a project takes it up, and what may go to which AI vendor, is in [ADOPTION.md](ADOPTION.md).
