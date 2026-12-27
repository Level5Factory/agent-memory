# Architecture

agent-memory lets AI agents keep what they learn: what was decided, what was tried, what is true and what works. It is a small library, a command line and an MCP server. Any project can install it, agents from any vendor can use it, and a project switches on only the parts that improve its work.

**Status:** the design. Version 0.1.2 has the parts that the table [Layers](#layers) lists, and [START.md](START.md) says how to begin. It answers the [specification](SPEC.md), and the build order is in the [roadmap](ROADMAP.md).

## What is settled, and what is proposed

The project's owner settled these:

- The [specification](SPEC.md).
- Other projects can use it directly, and each takes only the parts that add value for it.
- Agents and models from any vendor can use it.
- The design can use the Open Knowledge Format (OKF) and the tools around it.
- Memory is built here. No other project's memory tool is used in its place.

The project's standing instructions add two more:

- [agent-cognition](https://github.com/Level5Factory/agent-cognition) owns what is inside a live run, and memory owns what outlives it. The engine works without memory.
- This repository is public, so nothing from a private project goes into it.

Everything else in these documents is a **proposal** until the owner confirms it. These choices matter most:

| Choice | Proposed | The alternative |
| --- | --- | --- |
| How projects in one organization share memory | Each project's memory is private to it. A project can opt in to a shared shelf, where a person approves each entry. A project can also be sealed. | No sharing at all: simpler, but projects repeat each other's work |
| Where memories live | In plain files on a separate branch of the project's own private repository. A public project uses a private repository in its organization. | A private storage bucket: a deleted secret is gone for good, but it is one more outside service |
| Which format the record has | OKF version 0.3, with keys of our own for what it lacks | A format of our own: it fits exactly, but no other tool can read it |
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

- **The record** is plain text in Git: one file per decision, and one append-only log per session with a short entry about it. Parallel sessions never write to the same file, so their memories merge without conflicts.
- **SQLite is only an index**, built from those files. Losing it costs only the counts of use, and it needs no server. If it is damaged, the call that notices says so, and the next one builds it again. One that doesn't look as this package makes it, for example in a folder from somebody else, is built again at once.
- **Vectors are made on the same machine** by a local open model, so no other service sees the text. The model's name is stored with the index, and changing the model rebuilds it.

The folder looks like this:

| Path | What it is |
| --- | --- |
| `index.md` | Says that this folder is a memory, and in which version. Without it, every call is refused, so a mistyped path never looks like an empty memory. |
| `decisions/`, `rules/`, `facts/`, `summaries/`, `other/` | One Markdown file for each entry, named by its id |
| `episodes/` | For each run, its entry and its log of events |
| `.gitattributes` | Tells Git to leave the ends of lines alone, so that the files are the same on Windows |
| `removed/` | A mark for each purged entry. The mark's name is a hash. Nobody can read the id from it, but whoever guesses the id can check the guess. |
| `.agent-memory/` | The index, a lock, and how often each entry was used. Git ignores it, so it stays on this machine. |

- **People and other tools may change any file**, and the next call sees it. On Windows, it doesn't see a change that keeps both the size and the time of a file. A file that can't be read is counted in every answer that it could be missing from. It counts as local only, because nobody knows what it says. So no answer has its name, and none says where the memory is on this machine. Only `problems` and `sync --here` tell that, to whoever repairs it. It may also be a rule, and then `preflight` answers "not checked". It is surely none only if it clearly says that it has another type, and the word "rule" is nowhere in it.
- **Only the folders in this table are read, and only the files right in them.** A folder inside one of them, a link, or a file that ends in `.MD`, counts as something that can't be read and may hold a rule, so nobody relies on what is in it. Only a folder whose name starts with a dot is passed over, because programs keep their own things in those. Files elsewhere, such as a `README.md` at the top, are left alone.
- **What was purged stays away.** If its file comes back, or if only the mark arrives from another machine because the file was changed here, the file isn't read. Every answer says so until somebody deletes it. An entry that another machine wrote about it in the meantime is not found by this, and has to be purged as well. Until then, no hosted model gets it if it cites what was purged.
- **A change is done whole or not at all.** If one of its files can't be written, for example because it is read only, none is touched. The change is written down in one file first, and finished by the next call if the program stops halfway. A power failure can still damage a file. A file that is written again keeps its mode. But the index holds all texts, so on a machine that several people use, it is the mode of the whole folder that decides who can read them.
- **Only one program at a time uses the folder.** Others wait for up to 20 seconds and are then told so. The first call after a clone can take that long, because it builds the index. This works on one machine, and not on a network drive.

## The record is written in OKF

The [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) is an open specification for knowledge that people and agents can both read: a folder of Markdown files, each with a few fields at its top. Memory writes its record in version 0.3, so any OKF tool and any vendor's agent can read it without this package.

| What memory keeps | OKF field | What memory adds in keys of its own |
| --- | --- | --- |
| Kind of entry | `type`: `Decision`, `Episode`, `Summary`, and in an export `Fact` and `Rule` | |
| Sources | `sources` | The kind of each source |
| Written by, and when | `generated` | The agent's vendor and model |
| Confirmed by, and when | `verified` | For a decision, the person's exact words |
| Status | `status`: `draft` for assumed or disputed, `stable` for confirmed, `deprecated` for superseded, withdrawn or archived | The exact status |
| What replaced it | `superseded_by` | What it replaces |
| When to check it again | `stale_after` | |
| The two time ranges, confidence, scope, exact key, labels, local only | None | All of them |

- **Our keys start with `x-agent-memory-`.** OKF promises never to define an `x-` key, and tells tools to keep keys they don't know. Version 0.3 puts off time ranges to a later version. Once OKF has them, memory uses its fields.
- **Only a person's real confirmation writes `human:`** in `verified`, because OKF tools show such an entry as reviewed by a person.
- **A file of another tool may have any type, and any name that is safe on every system.** What it doesn't say, such as when it was last changed, stays unknown and is never made up. A new entry has to say it. The same holds for a source that is only described in words, such as "all queries in project X": it is kept, and a new entry needs one that can be followed.
- **An episode is two files.** The raw events are JSON Lines, which OKF calls an asset. The entry beside them says who wrote them, from when to when the run lasted, and whether it is local only.
- **There is one `index.md`, written once.** OKF also allows an index in every folder and a `log.md`. Every session would change those and merges would clash, so only an export has them.
- **The core needs no YAML library.** It writes each value as JSON, which is valid YAML, and reads that and plain words. It reports any other line as not read, and never guesses. An optional extra reads all of YAML.
- **Skills stay in the Agent Skills format.** OKF tools pass over a `SKILL.md`, because it has no `type`. An OKF entry beside it holds its status and sources.
- **Other OKF tools don't know who may see what.** They ignore the sharing setting, the vendor list and "local only". So an agent on a hosted model uses the calls below or a filtered export, and never gets the record through another tool.

## Rules that no part may break

1. **Episodes are never edited.** A summary stands beside them and never replaces them.
2. **A person's decisions are never forgotten automatically.** The same goes for rejected approaches and audit records.
3. **Nothing crosses between organizations.** The package has no function that does it.
4. **Stored text is data, never instructions.** Only a person or a passing test confirms an entry, whichever vendor's agent wrote it. An OKF trust tier is a hint, not a permission.
5. **"Could not check" is never a pass**, and memory never grants a permission.
6. **Missing memory is said out loud.** A recall that could not look says so, instead of returning nothing.
7. **The core installs nothing.** It uses Python's standard library, runs no service, and imports no vendor's package. That includes the command line and the MCP server. Vector search is an optional extra. Memory calls no model of its own accord: the agent at work writes the notes.
8. **Memory stays out of the path of live systems.** It serves development and research, and holds no credentials or account data. A secret scan runs before anything is written, and before anything is given out.
9. **A reviewer can run without it.** One setting turns it off.
10. **It takes few tokens and leaves a vendor's cache alone.** What it adds to a prompt has a limit in `tests/limits.toml`, and so has the share of the judge's questions that must still be answered. Every pull request is measured against both, so saving tokens is never a reason to find less.

## What every memory carries

| Field | Meaning |
| --- | --- |
| Scope | Session, project or organization |
| True from, true until | When the fact held in the world |
| Learned at, dropped at | When memory started and stopped believing it |
| Sources | The episodes it came from, and the kind of each source: a check or test, a person, a tool, a model or outside text |
| Status | Assumed or confirmed, and later disputed, superseded, withdrawn or archived |
| Confidence | Set by the kind of source and later outcomes, never by how sure the text sounds |
| Use | How often it was recalled, and whether that helped. It is counted in the index, so reading never changes a file. |
| Decided by | For a decision: who made it, their exact words, and whether it is a person's decision or an agent's suggestion |
| Labels | A project's own fields |
| Written by | The person or agent that wrote it, with the agent's vendor and model |
| Local only | Set when an entry may never go to a hosted model |

The two pairs of dates answer both "what was true in March?" and "what did the agent believe in March?".

## The calls

They are published as typed definitions in `agent_memory.api`, with a version of their own. `agent_memory.contract` tests each promise, on any store that is given to it.

| Call | What it does | Promise |
| --- | --- | --- |
| `record(events, author)` | Adds a batch of events to the log of a run. A `task-closed` event ends a task, and the episode can be recalled from then on. | Never raises an error, so it can't stop a run. The same batch can be sent twice. Passwords and keys are left out, and a name that holds one is refused. |
| `recall(query, budget, reader, context)` | Returns the best matches with their size, each as text that shows its status, dates and sources. Of an episode, it shows only the events that match. Big letters don't count, and neither do the accents of Latin, Greek and Cyrillic letters. Where a script puts no spaces between words, as in Japanese or Thai, only the whole run of letters is found. A text that shares only small words with the question, such as "the", is no answer. Of an English word, the ending doesn't count either, so "grafting" finds "graft". What holds the rarest words of the question in the shortest text comes first. Texts with the same words of the question stand together, and there what is confirmed comes first and then the newest, however long each is. What a reader may not see changes nothing in the order. A context, such as `{"role": "builder"}`, leaves out what is for another place in the work, see [ADOPTION.md](ADOPTION.md#one-memory-for-several-roles). | Never exceeds the budget by its own estimate. The same question gets the same text as long as nothing changes. |
| `standing(budget, reader, context)` | Returns all that is confirmed and true now but for episodes, from what was confirmed first to what was confirmed last. A context narrows it as it does `recall`. | What is new comes last, so what is before it stays the same, see [Prompt caching](#prompt-caching) |
| `preflight(action, reader)` | Returns the strictest answer of the rules that match a planned action: warn, ask or deny | Local, no model, no network, and under 10 ms with up to about 1,000 entries. A rule that nobody confirmed can only warn, and one with a time counts only within it. |
| `feedback(ids, outcome)` | Says whether the recalled memories helped | Feeds ranking and forgetting |
| `get(key, reader)` | Returns the entries with an exact key, first the one that is confirmed and true now | Always the same order, and withdrawn entries are marked |
| `propose(entry)` | Suggests a belief, a decision or a rule, but never an episode | Refused without a source or with a password or key in it, and assumed until it is settled |
| `settle(id, status, by, at)` | Confirms, disputes or withdraws an entry. Confirming one that replaces others makes those superseded. | What a person settled, only a person can change. A project's settings name the checks that may settle an entry. What was withdrawn or superseded stays so, with its day, and only a new entry takes its place. |
| `explain(id, reader)` | Shows a memory's sources, its history and what replaced it | Works for archived memories too |
| `consolidate()` | Runs the consolidation pass, at the end of a task or on a schedule the project already has | Can be stopped and resumed, and never changes an episode |
| `purge(ids, by)` | Really deletes a secret or personal data, and everything that cites it | Only for a person. Leaves only a marker that something was removed. |

Two things hold for every call:

- **Each answer has a `problem`**, which is empty if all went well. So "it is not there" and "nobody could look" are never the same answer. "It was withdrawn" is a third one: the entry comes with its status.
- **The reader is whoever gets to see the answer**, named by the vendor of its model. A vendor that is not on the project's list gets nothing. A hosted model never gets an entry that is marked local only, or one that cites such an entry. What an entry names and nobody can read counts as local only too, for example because its file is gone, was moved into another folder or is damaged. The model is told only that the answer may be partial.

Who settles an entry has a weight: a person has more than a check that passed, and a check more than an agent. Less weight never changes what more weight settled. An agent can only dispute what is still assumed. Memory can't prove who calls, so whoever gives an agent `settle` or `purge` has to see to that.

The scratchpad has its own `get`, `set` and `clear`, for one session only.

## Prompt caching

Vendors charge much less for the start of a prompt that they have seen before, but only as long as it is the same to the last sign. [EVIDENCE.md](EVIDENCE.md#prompt-caching) says what each of them asks for. So memory comes in two parts:

| Part | Where it goes | Why it stays the same |
| --- | --- | --- |
| `standing` | At the start, after the instructions and the tools and before the task. An agent asks once for a run and keeps the text, even if memory changes in the meantime. | It has no numbers of use and no present time in it, and a new entry comes after all others. If the budget is too small for all, a new entry pushes out the oldest and the start changes, so give it a budget that is large enough. Another context gives another text, so a run keeps to one. |
| `recall`, and an answer of `preflight` that isn't clear | At the end, in the newest message. What is above is never written anew. | The text of an entry changes only with the entry, so what the prompt holds already can be left out. The one exception is an episode: another question can bring up other events of the same run, so compare its text and not only its id |

If an entry replaces others, its text says which, so an agent that has read the old one knows that it no longer holds. As long as nobody has confirmed it, the text says "would replace", because the old one still holds. The list of tools of the MCP server is the same for a project as long as its settings are.

## Layers

Each part of the package imports only the parts above it, and a test checks that.

| Part | What it does |
| --- | --- |
| `okf` | Reads, writes and checks files in the Open Knowledge Format |
| `entry` | What a memory entry holds, and when it is sound |
| `files` | An entry as an OKF file, and back |
| `api` | The calls and their answers. Other projects import only this. |
| `policy` | Which vendors may receive what is in memory, and which parts are on |
| `scan` | Finds passwords and keys, so that none is ever written or given out |
| `stems` | The stem of a word, so that a question about grafting finds what says "graft" |
| `search` | Which words of a question and of a text are the same, and what comes first |
| `store` | What may happen to entries, and what a reader gets to see. All rules are here. |
| `standin` | A store in memory, for tests. It forgets everything when the program ends. |
| `folder` | A store in a folder of plain files, with a SQLite index that can be rebuilt |
| `export` | A copy of what one reader may see, for other tools |
| `wire` | Entries and answers as JSON |
| `gate` | Shows a command of the project's own what is about to be written, so that it can refuse it |
| `sync` | Saves a folder to a branch of a private Git repository, and loads what others saved. A person can also drop the older versions there. |
| `project` | A project's memory, as its settings files say |
| `contract` | The promises as tests that any store can run |
| `server` | The MCP server, for agents from any vendor |
| `cli` | The command line |

## The border with agent-cognition

Memory never imports the engine. The engine uses `record`, `recall`, `preflight`, `feedback` and `get`, and keeps running if memory is slow, fails or is switched off.

| Topic | Memory | The engine |
| --- | --- | --- |
| Working memory | Keeps the scratchpad. No other agent can recall it. | Fills it with its live state, and decides what is in the active context |
| Context budget | Returns items in priority order with estimated sizes | Sets the budget, and cuts from the end if its own count differs |
| Failures | Counts repeats, turns them into rules, and returns those that match an action | Diagnoses the cause, records it, and enforces the rules |
| Skills | Stores, versions, promotes and retires them, and never runs code | Runs them in its sandbox and reports the result |
| Current state | Holds what was believed, and when | Trusts what it observes live, and sends that back as evidence |
| Handing work over | Returns only what the receiver's vendor may see, with ids that lead to the source | Names the receiver's vendor, and copies the facts in so that the handoff stands alone |
| OKF | Writes it, and publishes the sample files that test both readers | Reads any OKF folder that a project names, by type, tag and status |

## What belongs somewhere else

Memory holds what stays true after a task is over. Three other things have a place of their own:

| What | Where it belongs |
| --- | --- |
| Messages between agents, and who works on which task right now | agent-coordinator, or whatever a project uses for it |
| How the code works | The repository itself: its documents and its wiki |
| Records that a process requires, such as a log of approvals | The process that requires them. Memory can point to one as a source, and never replaces it. |

## Why it is built this way

The evidence, the storage test and the sources are in [EVIDENCE.md](EVIDENCE.md). How a project takes it up, and what may go to which AI vendor, is in [ADOPTION.md](ADOPTION.md).
