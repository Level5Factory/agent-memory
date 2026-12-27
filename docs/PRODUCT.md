# What this product is for, and what it costs

agent-memory is a product of its own: anybody can add memory to any agent, from any lab. It runs alone, without a server, a key, a model or any other project. What comes next is in the [roadmap](ROADMAP.md).

Each figure says where it comes from: **measured** here, **read** in somebody else's work, **estimated**, or **assumed**.

## Against others

[XERJ](https://xerj.org/), [Mem0](https://github.com/mem0ai/mem0), [Cognee](https://github.com/topoteretes/cognee), [Graphiti](https://github.com/getzep/graphiti) and [EverOS](https://github.com/EverMind-AI/EverOS) do the same job. This is what their code and documents said in December 2026, for the parts that anybody can run. No code of theirs was run here. A second reader tried to refute each statement, and the table has what was left. If something in it is wrong or has changed, please open an issue.

| | agent-memory 0.1.2 | XERJ 1.0 rc.107 | Mem0 2.2.1 | Cognee 1.6.19 | Graphiti 1.0.1 | EverOS 1.8.0 |
| --- | --- | --- | --- | --- | --- | --- |
| **Needs, to run** | Python 3.11 | Its server | A model for text and one for meaning | The same, or a local model with PyTorch | The same, and a graph database | A server, and a model |
| **Model calls to remember something** | None | None | 1 each time | 1 for each 2,048 tokens, and more to improve | About 7 to 13 for a text with 5 new facts | About 6 for each part of a conversation |
| **The record** | Plain files | Its own format | Rows in a vector store | Databases and the raw files | A graph database | Markdown, and a part only in SQLite |
| **A fact that changes** | The old one is closed and kept, once somebody says so | Start and end dates by hand | Both stay side by side | A model marks which one is current | A model finds it, and dates close it | Only in the user's profile |
| **Search** | Words | Words, meaning | Meaning, helped by words | Meaning, helped by words and links | Words, meaning, links | Words, meaning |
| **Remembers without being asked** | No | With hooks | With plugins | With plugins | No | With plugins |
| **Learns skills** | No | No | No | Suggests changes to a skill | No | Yes |
| **Checks before an action** | Yes | None found | None found | None found | None found | None found |
| **Limits which AI vendor may read** | Yes | None found | None found | None found | None found | None found |
| **Secrets kept out** | Before anything is written | Some personal data, in sessions only | In plugins only | In part | No | In one tool only |
| **Keeps to a token budget** | Yes | Yes | In plugins only | In part | No | In a plugin only |
| **Screen to look at memories** | No | Not for memories | Yes | Yes | No | No |

- **What we want to keep:** plain files as the record, no model needed, a person's exact words, checks before an action, the list of vendors that may read, and the token budget.
- **What we lack:** an easy start, remembering without being asked, facts that change, and questions in other words than the entry. The roadmap takes them in this order.
- **Agents have a memory of their own too**, such as Claude Code, Codex, GitHub Copilot, Gemini CLI and Grok Build (read in their documents). Each keeps short notes for its own agent. A separate product is for the rest: one memory for agents of all vendors, a person's confirmation, checks before an action, search in what really happened, and deletion that is complete.

## What it costs

Measured in December 2026 with Python 3.13, on an ordinary cloud machine. Where two figures stand, the second one is for a memory with 300 decisions and 300 runs with 9,300 events, and the first one for a small memory. The tokens are those of five open models. Current Claude models count about 1.6 times as many.

| | Tokens | Time | Working memory | On disk |
| --- | --- | --- | --- | --- |
| First install, from GitHub | 0 | 4.2 s, then 0.8 s | | 8 MB |
| Tools for reading, over MCP | 660 to 680 in every prompt, which vendors can cache | 0.1 s to start | 25 to 32 MB while it runs | |
| Tools for reading and writing | 1,410 to 1,440 | the same | the same | |
| The command line in place of MCP | about 240, as lines in `AGENTS.md` | 0.14 to 0.23 s for a call | 24 to 30 MB during the call | |
| What stands, at the start | up to about 1,650 | 0.17 to 0.22 s, or 4 to 18 ms over MCP | | |
| One recall, with the usual budget | up to about 770 | 0.15 to 0.20 s, or 7 to 59 ms over MCP | | |
| First call after a clone, which builds the index | 0 | 0.25 s small, 2 s larger | 28 to 36 MB | 7 MB of files and 18 MB of index for the larger one |

**Where it stops being small.** The index grows with the memory, and an empty machine builds it anew. At 100,000 events that would take about 20 seconds (estimated from 2 s for 9,300). From then on, the finished index should be kept between sessions, or old runs left out of it.

## Work on another machine

Nothing that is built or planned up to version 0.4 needs one. Three jobs could use one later: reading a large memory by meaning for the first time, tidying up at night, and long runs of the benchmark. These rules hold for them:

1. **A job is files in, one command, files out**, with the exact version of the program. Nothing stays behind afterwards.
2. **The same job is never paid for twice.** Its name comes from its content, and a finished result is used again.
3. **Each job has limits on time and money**, and stops when it reaches them.
4. **It is never needed.** If the other machine is away, memory goes on with words, and says so.
5. **What may leave is decided before it leaves.** The search for secrets runs first, and an entry marked `local_only` never goes to a hosted model or another service. Only the private repository in which a project keeps its memory has it too.

Who could then read a private memory depends on the place. A workflow in that repository adds nobody, because the files are there already. A rented server adds the company that rents it out, so it is for public or invented data until a project's owner decides otherwise. [This guide](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/offload.md) shows how a workflow runs one command.
