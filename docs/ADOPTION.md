# Using memory in a project

**Status:** version 0.1.2 has the parts "decisions", "runs" and "rules", saving to Git, copies for other tools, the command line and the MCP server. The other parts are the design. See the [roadmap](ROADMAP.md). For the first steps, see [START.md](START.md).

Memory improves an agent's work in one way: the agent stops repeating what was already settled, tried or broken. Each part targets one kind of waste. A part that is off writes no files and makes no calls.

| Part | What goes wrong without it | How the work improves | From version |
| --- | --- | --- | --- |
| Decisions | An agent asks again, or undoes something a person decided | Work follows the current decisions, in the person's words | 0.1 |
| Lessons from past runs | A new session tries the approach that failed last week | Dead ends are visible before the work starts | 0.1 |
| Shared shelf | Two projects follow different rules or do the same work twice | One approved rule reaches every project that opted in | None yet |
| Facts | An agent works from something that was true last month | Answers are correct for the date in question | 0.4 |
| Search by meaning | The right memory exists but uses other words | More of what is known gets found | 0.5 |
| Rules before an action | The same mistake is made and fixed again and again | The mistake is caught before it happens | 0.1 for rules that somebody writes, 0.6 for learned ones |
| Skills | Each session works out the same steps from nothing | A proven procedure is reused, and costs fewer tokens | 0.6 |

## How a project decides

1. **Look back.** Count how often the problem happened in the last 30 days, from Git and pull requests. If it hardly happened, don't take the part.
2. **Pick one part and one measure** before starting.
3. **Alternate.** Run sessions with the part on and off, at least ten of each. Ten is a starting value.
4. **Decide.** Keep the part if its measure improves by more than the normal variation and nothing else gets worse. Otherwise change it or switch it off. The files stay readable either way.

A project checks again when it changes to a different model.

agent-cognition uses the same measures: review rounds before merge, fixes or reverts after merge, the same failure happening again, a decision broken or asked about again, a person's corrections, and tokens and cost per finished task.

## Installing it

- **Three ways in.** A Python library, a command line that speaks JSON, and an MCP server. The last two run in an environment of their own, so a project in any language can use them. The MCP server is read-only until whoever starts it turns writing on.
- **Requirements.** Python 3.11 or later, on Linux or Windows. Every dependency has a permissive licence.
- **Versions.** Semantic versioning from v0.1.0, from a pinned Git tag first and from PyPI later. Until 1.0 a minor version may break things, so pin it.
- **Settings.** Two files at the top of the project. They are found from any folder below in the same Git repository, but never from another one, so a project doesn't get the memory of the one around it. Without a Git repository, they are found only from their own folder. Nothing about a particular project goes into the package.

`memory.toml` says where the memory is and which parts are on. A part that it doesn't name is off:

```toml
folder = "../orchard-memory"    # a path from this file, or one that starts with ~/
parts = ["decisions", "runs"]   # and "rules", for checks before an action
checks = ["process:tests"]      # programs that may confirm an entry; without this line, only a person may
sharing = "private"             # or "sealed"; the shared shelf follows later
# gate = true                   # nothing is written that a check of your own hasn't seen, see below; from 0.1.1 on
```

`agent-policy.toml` lists the AI vendors that may receive the project's private data, with the day on which a person checked the terms of the account:

```toml
[vendors.anthropic]
checked = 2026-12-22
```

If the project is checked out in more than one place, as with Git's worktrees, a path from this file leads to another folder in each. Then give one that starts with `~/`.

A mistake in one of them never opens anything. If it is in `memory.toml`, no call works, and each says why. If it is in `agent-policy.toml`, no hosted model gets anything, and is told why. With `AGENT_MEMORY=off` in its environment, an agent works without memory, for example a reviewer. Any value but `on` switches it off, so a misspelt or an empty one does too. An agent can change its own environment, so this only helps against mistakes. A reviewer that must not get at memory runs where neither `memory.toml` nor the memory's folder is.

Whoever can change these two files decides where the memory is and which vendors may read it. So look at them, as at the code, before an agent works in a repository that somebody else made.

## From the command line

```sh
agent-memory init ../orchard-memory        # makes the folder, and memory.toml here
agent-memory recall "Which rootstock do we graft on?" --vendor anthropic --text
agent-memory propose --author example-agent/1.0 < decision.json
agent-memory settle graft-on-dwarf-stock-1f3a9c confirmed --by human:ada
agent-memory check shell "git push --force" --vendor anthropic
```

`decision.json` holds what the agent knows. Its status, its time and its author come from memory and from the command:

```json
{
  "type": "Decision",
  "title": "Graft on dwarf stock",
  "key": "orchard.rootstock",
  "decided_by": "human:ada",
  "words": "Use the dwarf stock from now on.",
  "sources": [{"resource": "https://example.com/minutes/12", "kind": "person"}]
}
```

- `agent-memory --help` lists all commands: `init`, `recall`, `standing`, `get`, `explain`, `check`, `record`, `propose`, `settle`, `feedback`, `consolidate`, `sync`, `export`, `purge`, `mcp` and `problems`.
- Every command that reads needs `--vendor`, the vendor of the model that will see the answer, or `--here`, if only a person or a model on the same machine will. Memory goes by this name and can't check it. So a text that agents of several vendors read, such as an `AGENTS.md`, tells each to name its own, as in [START.md](START.md#5-give-it-to-an-agent). `problems` only takes `--here`, because it names files that nobody can read, and those may be local only.
- What a command that writes answers never says what is in another entry, but it can name one by its id, also one that is local only. The MCP server doesn't do that.
- `agent-memory standing --text` gives what is confirmed and true now, as far as its budget reaches, for the start of every prompt. It changes only when a confirmed entry comes, goes or changes, or when the time of one begins or ends, so the vendor's prompt cache can keep it. What `recall` finds belongs at the end of the prompt. [ARCHITECTURE.md](ARCHITECTURE.md#prompt-caching) says why.
- Answers are JSON. With `--text`, the calls that read give what a model needs instead, in fewer tokens. `[]` or `null` in the place of what was asked for means that there is nothing. A withdrawn entry comes with its status. If memory could not look, there is a `problem` in its place.
- **No answer has a password or a key in it** that memory knows by its form, however it got into a file. An entry with one is missing from the answer, and `problem` says so. A copy is only made once it is out of the file, and `problems --here` says in which one it is. A password that was in a file has to be replaced as well.
- The exit code is 0 for done, and 2 for not done or only in part, with the reason in `problem`. A script looks at it before it puts an answer into a prompt. For `check`, 0 is clear, 1 is warn, ask or deny, and 2 is not checked. None of them is a permission.
- **What failed gets an entry of its own**, with its own key and a title that says so, such as "Grafting in July fails, because it is too dry". Then `recall` brings it up again with the subject. The approach that works must not replace it, because what was replaced is no longer recalled. If a command is to blame, a rule is better still: `check` warns before it is used again.
- The question of `recall` is compared word by word, without the endings of English words, so "grafting" finds "graft". It doesn't know that two words mean the same. Use the names that are likely to be in the text. A text that shares only small words with it, such as "the", is no answer. Tags count as words too, so `stage-4.2` is "stage", "4" and "2". Labels aren't searched. They say what an entry is for, see [One memory for several roles](#one-memory-for-several-roles).
- A program confirms an entry with `--by process:tests`, if `memory.toml` names it under `checks`. A check that isn't named there can't settle anything, not even dispute an entry, because what a check says has more weight than what an agent says. The text of an answer says "confirmed by a check" or "confirmed by a person". Who that was is only in the JSON and in `explain`.
- What is done in a person's name (`--by human:ada`) that person confirms in a terminal, where they see first what it is about. An author (`--author`) is always a program, so `human:` is refused there. This prevents mistakes. It can't stop a program that means to lie.

## When a person decides in a chat

There is no terminal in a chat, and memory can't know who wrote there. So a decision from a chat isn't confirmed in the person's name. Another agent compares it with what the person wrote, and that counts as a check:

1. The agent that got the decision suggests an entry, with the exact words in `words`, who said them in `decided_by`, and a link to the message as a source.
2. Another agent, which didn't write the entry, opens the link. It looks at who wrote the message, whether the words are the same, and whether the entry says no more than they do.
3. If all of that is so, it runs `agent-memory settle graft-on-dwarf-stock-1f3a9c confirmed --by process:words-compared`. `memory.toml` has to name that under `checks`.

From then on the entry holds, and `standing` gives it as "confirmed by a check". What a person has confirmed in a terminal can't be replaced or dropped like this.

**This finds mistakes, and doesn't stop a lie.** Words that nobody said, or a decision that was made larger than it is, are found by whoever really compares them. But memory doesn't know which agent runs a command, so the one that wrote an entry could also confirm it. It does help to give only one agent the task to compare, and to leave `settle` out of what the others may run. `agent-memory mcp` has no tool that confirms anything.

## One memory for several roles

An agent that plans needs other memories than one that builds. So from version 0.1.1 on, an entry can say in its `labels` what it is for, and a question where in the work it comes from:

```sh
agent-memory propose --author example-agent/1.0 < for-builders.json    # with "labels": {"role": "builder", "stage": "2"}
agent-memory recall "How do we graft?" -c role=builder -c stage=2.3 --vendor anthropic --text
```

- **The names and values are yours.** They are written as in [prompt-engineering](https://github.com/Level5Factory/prompt-engineering/blob/main/docs/context.md), so one context serves both. Upper and lower case make no difference. One thing is different: a prompt for a role waits there until the role is known, and memory gives an entry for a role also if the question names none.
- **A value stands for everything below it.** What is for stage 2 also comes for stage 2.3, and what is for 2.1 doesn't come for 2.10. The other way round, an entry for stage 2.3 doesn't come for stage 2.
- **Several values** are written with commas, as in `builder,planner`, and one of them is enough. If an entry has several names that the context has too, each has to fit.
- **What says nothing comes too.** An entry without the label fits everywhere, and a name that the question leaves out rules nothing out.
- **Where it counts.** For `recall` and `standing`, and in `agent-memory mcp` for all their answers, since whoever sets up the agent names the context there and the model doesn't have to know it. An answer says how many more there are for another place. `get`, `explain` and `check` look at all entries, because an exact name and a rule hold wherever one is. So two entries for two places need two keys.
- **It protects nothing.** Whoever may ask can also ask without a context. Who may see an entry is up to the vendor list and `local_only`.

It gives an agent more of what it needs for the same tokens. In the judge's histories, an agent that asks who has a role at its place, without naming the place, finds the answer in 250 tokens every time with a context, and in 41% of cases without one.

## A check of your own before a write

From version 0.1.1 on, a project can let a program of its own look at everything before it is written, for example to keep names of customers out. Whoever sets up the agent names the program in the environment, as a list in JSON:

```sh
export AGENT_MEMORY_GATE='["python", "tools/check_memory.py"]'
```

It runs in the folder of `memory.toml`, without a shell, and gets on its input what `propose`, `record` or `settle` is about to write, without the fields of an entry that are empty:

```json
{"entries": [{"id": "graft-low", "type": "Decision", "title": "Graft low", "status": "assumed"}], "events": {}}
```

- **The input is UTF-8**, with letters such as ü as they are. But the input is JSON, so the end of a line, a quotation mark and a sign that nobody sees are escaped in it. A program that looks for names should read the JSON first, and then search each text in it. This one does so, and gives them all to a program that searches plain text, which stands after it in `AGENT_MEMORY_GATE`. That one has to end with 0 if it finds nothing, and with another code if it does. `grep` does it the other way round, so it can't stand there by itself:

  ```python
  import json
  import subprocess
  import sys


  def texts(value):
      if isinstance(value, dict):
          for name, inner in value.items():
              yield name
              yield from texts(inner)
      elif isinstance(value, list):
          for inner in value:
              yield from texts(inner)
      else:
          yield str(value)


  given = "\n".join(texts(json.load(sys.stdin)))
  done = subprocess.run(sys.argv[1:], input=given.encode("utf-8", "replace"), stdout=subprocess.DEVNULL)
  if done.returncode:
      print("the search found something, or could not be done")
      sys.exit(1)
  ```

  If a program in Python reads files of its own, it reads them as UTF-8 too unless it names another encoding, because memory sets `PYTHONUTF8`.

- **An id spells names in another way.** It has only small letters, digits, dots and dashes, so "Example Labs Zürich" may be `example-labs-zurich` or `example-labs-zuerich` there. A list of names needs these spellings too, because an id also becomes the name of a file.
- **With exit code 0** all of it is written. **With 1** nothing is, and the first 300 characters that the program prints say why. The agent gets to read them, so they shouldn't quote what is local only. A Python program that breaks ends with 1 as well, and then there is no reason.
- **Anything else refuses too**: a program that isn't there, ends with another code, or takes longer than 10 seconds. So a broken check never lets something through.
- **`gate = true` in `memory.toml`** makes sure that nobody writes without it. Where the environment names no program, every write is refused and says so, and reading goes on.
- **`memory.toml` can't name the program**, because it would then run on the machine of everybody who uses memory in a repository that they only looked at. For the same reason, name it for the agent of this project and not for the whole machine, or with its full path.
- **The program can't use this memory**, because memory waits for its answer. All it needs is in its input.
- **What it doesn't see.** A purge and `feedback` never ask, so what has to go can always go. What `sync` loads was written elsewhere, and what somebody changes in the files by hand is up to them.

## Over MCP

An agent that supports the [Model Context Protocol](https://modelcontextprotocol.io/) starts this command and talks to it over standard input and output:

```sh
agent-memory mcp --vendor anthropic --project /path/to/orchard
```

- **Who names the vendor.** Whoever sets up the agent, in the command. The model can't change it.
- **What it offers.** `recall` and `explain`, `standing` and `get` if the part "decisions" or "rules" is on, and `check` if the part "rules" is on.
- **Writing.** Off by default. With `--write --author example-agent/1.0`, the agent can also suggest an entry in that name if the part "decisions" or "rules" is on, dispute one that is only assumed, and say whether a memory helped. No tool confirms, withdraws or purges anything.
- **If memory can't be used**, because a settings file has a mistake or `AGENT_MEMORY` is off, all tools for reading are there, and each says why.
- **Settings count from its start.** The server reads `memory.toml` and `agent-policy.toml` once. After a change, such as a vendor that is taken out, start the agent again.
- **Versions of the protocol.** 2026-07-28, and the older ones back to 2024-11-05, because agents don't all change at the same time.

## Saving to Git

The memory's folder can be a Git repository of its own, on a branch that holds nothing else. That keeps it for the next session, also when each session starts on a new machine. The repository has to be private, and the package can't check that.

```sh
agent-memory sync --remote https://example.com/orchard-memory.git    # the first time on each machine
agent-memory sync                                                    # saves, and loads what others saved
```

The first line makes the memory's folder a repository with the branch `agent-memory`. If the folder isn't there yet, it loads the memory from that branch, and looks for links and for files of anything else before it writes a single file. So it takes the place of `git clone`. A session runs `agent-memory sync` before its work, and again each time a task is done.

- **All of the memory is saved**, also what is local only, because that is kept from hosted models and not from the service that has the repository. A sealed project can be saved like this too, because the repository is the place of its memory and no copy for others.
- **Whoever may push to the repository can change any entry**, also one that a person has confirmed. So only those get this right who may decide for the project.
- **Parallel sessions don't get in each other's way**, because each run and each entry has files of its own. If two of them change the same entry, nothing is loaded or saved until somebody says which one holds: the one in this folder with `sync --keep mine`, or the other with `sync --keep theirs`. The two are never mixed, and a run's entry and its log go together. This holds for all entries that were changed on both sides, so look at them first: `sync --here` shows both versions of each. It is for somebody on this machine, because a hosted model may have no right to know them. If both sides confirm an entry for the same key, `sync` says so.
- **An agent can't drop what a person has settled.** That takes `--by human:ada` as well, and that person has to type yes in a terminal.
- **Nothing is sent that looks like a password or a key**, also if a person wrote it into a file by hand.
- **Each `sync` sends one commit at most, and it names nobody.** Its author is always `agent-memory`, its time zone is UTC, and it isn't signed. Commits that were made in the folder in the meantime, by hand or while there was no network, are not sent themselves. So a version that is gone again when the folder is saved, for example because it was purged, never leaves the machine.
- **Nothing half done is saved.** If somebody has begun a merge by hand, `sync` waits until it is taken back.
- **Git's hooks still run**, because one of them may be a check that you rely on. If it says no, `sync` does too. What a hook writes into the message of a commit isn't sent.
- **Nothing of the memory is left out in silence.** If Git was told to ignore one of its files, `sync` stops and says so. Only what isn't part of a memory stays on this machine, such as an editor's backup copy of an entry. If somebody has committed one, the next `sync` takes it off the branch, and only a [new history](#purging-older-versions-too) takes it out of the older versions there. A purge doesn't find such copies, so look for them yourself.
- **What was purged stays away.** A purge holds against every change of the same entry on another machine, whatever `--keep` says, and its file is never sent again.

### Purging older versions too

After a purge, older commits still hold what was purged. A person removes it there as well:

```sh
agent-memory sync --new-history --by human:ada
```

The branch then has one commit with the files as they are now, and nothing can be brought back to an older version. This is the only time that `sync` replaces what is on the branch, and it stops if somebody else saves in the same moment. The next `sync` on each other machine goes over to the new history. It takes along what wasn't saved there yet, and not the older commits. If it can't tell what is new in a folder, it leaves the folder alone and says how to load the memory into another one. If another machine wrote about the same thing in the meantime, that has to be purged as well, and then this is done once more.

Two places still have the older commits, and only people can clear them:

- **Each machine**, until somebody runs `git reflog expire --expire=now --all` and then `git gc --prune=now` in the memory's folder. If that is a worktree, this also clears what no branch holds any more in the rest of its repository.
- **The service that has the repository**, which may keep them for a while and show them to whoever knows their number. Ask it to remove them. Only a new repository has surely none.

A password or a key that got out always has to be replaced.

## A copy for other tools

Many tools read the Open Knowledge Format, but none of them knows who may see what. So they get a copy that is made for one reader, and never the memory's own folder:

```sh
agent-memory export ../orchard-copy --vendor anthropic
```

The copy holds only what that vendor may see, with a list in each folder. Nothing in it shows that something was left out for being local only. It doesn't change with the memory, so make a new one when it is needed. Like the memory, it stays out of public repositories. A sealed project makes no copies.

## Keeping projects apart

Each project chooses one setting. Private is the default.

| Setting | Can its memories leave? | Can it read the shared shelf? |
| --- | --- | --- |
| Private | No | No |
| Shared shelf | Only single entries that a person approves | Yes, in its own organization |
| Sealed | Never. A copy or a promotion is refused, even if someone asks for it. | No |

An entry on the shelf keeps its source and the name of whoever approved it. Taking it off removes it for every project that reads it.

## Working with any vendor's AI

An agent that can read a file, run a command or call an MCP tool can use the same memories, and agents from different vendors can share one project's memory.

| Part of memory | Vendor-neutral choice |
| --- | --- |
| The record | Markdown files in Git, in the [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) |
| Access for agents | Command line and MCP. The server offers tools only, because [GitHub's Copilot cloud agent](https://docs.github.com/en/enterprise-cloud@latest/copilot/concepts/agents/coding-agent/mcp-and-coding-agent) doesn't support the other MCP features. [OpenAI's Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) supports MCP servers too. |
| Skills | The open Agent Skills format, [run by the Agentic AI Foundation](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation) |
| Telling an agent to use memory | A few lines in [AGENTS.md](https://agents.md/), which many coding agents read |
| Model calls inside memory | None. The agent at work has read the text already, so it writes the notes, and a program checks what can be checked. |
| Token counts | Estimates, because vendors count differently. The caller makes the final cut. |

Skills and rules are measured per model, because one that helps one model can hurt another.

## What private memory may go to which vendor

Whatever an agent recalls goes to the vendor of its model. So each project has a file, `agent-policy.toml`, that lists the vendors allowed to receive its memory, as shown above. agent-cognition reads the same file, and an optional key `paths` in it is for agent-cognition alone.

- If the list is missing, memory answers no hosted model and says why. A person, or a model on the same machine, can still read it.
- A caller that names a vendor not on the list is refused. Memory's own model calls follow the same list.
- An entry marked "local only" never goes to a hosted model, and neither does one that cites it.
- Other tools that read the Open Knowledge Format don't know this list. Give them an export made for one vendor, not the record.
- The caller names its own vendor, so this prevents mistakes. It can't stop an agent that lies. Real protection is not giving that agent access to the repository.

The account matters as much as the vendor, so a person checks its terms before the vendor goes on the list, and writes down the date. These are the terms as read on 22 December 2026:

| Vendor | Does not train on your content | May train on it |
| --- | --- | --- |
| [Anthropic](https://code.claude.com/docs/en/data-usage) | Team, Enterprise and API. Personal plans with the improvement setting off. Usually kept for 30 days. | Personal plans with the setting on, kept for 5 years |
| [OpenAI](https://developers.openai.com/api/docs/guides/your-data) | API, unless you opt in. Abuse logs are kept for up to 30 days. | Other products were not checked for this plan |
| [Google](https://ai.google.dev/gemini-api/terms) | Paid Gemini API | Unpaid Gemini API and unpaid AI Studio, where people may also read it |
