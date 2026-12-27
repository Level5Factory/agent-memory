# Evidence for the design

This file keeps four things apart: what was **measured** here, what was **read** elsewhere, what is only **assumed**, and what is an **opinion**. Whoever finds that one of them is wrong changes it here in the same pull request.

## What is not proven

| What the design rests on | How sure it is |
| --- | --- |
| Memory makes an agent better at real work | **Not known.** Nobody has shown it here with a real model. The [roadmap](ROADMAP.md#experiments) says how it will be tested. |
| The search puts the right text first | **In doubt.** Measured: ahead of BM25 in the judge's histories, and behind it on questions from outside. See [below](#questions-from-outside). |
| The judge's histories are like real work | **Assumed, and partly wrong.** Its questions and its statements were both made here, so they share small words. Asked in keywords, 64% of the questions are answered from 500 tokens, and 84% as they are. See [below](#questions-from-outside). |
| Memory does little harm | **Measured only without a model.** From 500 tokens, a careful reader gets 4.4% of the judge's questions wrong instead of saying that it doesn't know. With BM25 it is 10.9%. How often an agent then does the wrong thing isn't known. |
| No order of saving and loading loses anything | **Measured**, for one run with up to 4 changes on two machines and 3 on three, [in a model](../tests/test_sync_model.py) that calls the real function. Git itself is not in it, and more changes could show more. |
| A second agent that compares the words finds a wrong entry | **Assumed.** Nobody has tried it with wrong entries. |
| A stable start of the prompt saves money | **Read** in the vendors' documents. That the start stays the same is measured, and what it saves isn't. |
| A text has at most a third as many tokens as bytes | **Assumed**, because vendors count differently. An agent makes the last cut itself. |
| Plain files in Git suit people better than a service | **Opinion.** Everybody can read them, correct them and take them elsewhere. |

## What others found

Published results from 2025 and 2026 point the same way: keep the evidence, add structure only where it pays, and never let a model's own summary replace what happened. The figures are the authors' own and have not been rerun here.

| Choice | Evidence |
| --- | --- |
| Keep raw episodes, and make consolidation prove itself | Memories that a model kept rewriting got worse over time. With them, one model failed 54% of puzzles it had already solved without memory, and agents that kept raw episodes did twice as well as agents forced to consolidate ([Zhang et al.](https://arxiv.org/abs/2605.12978)). |
| Link every lesson to its source run | Agents that could check a lesson against its source averaged 90.2, against 79.5 without memory, and memory broke fewer tasks ([WikiTrace](https://arxiv.org/pdf/2611.14320)). |
| Start with keyword and vector search, then add graph hops if they win | Plain keyword search scored 60.5 on retrieval, against 34.3 for the agent-managed MemGPT. A graph-based method scored 65.1, so the graph can pay ([MemoryAgentBench](https://arxiv.org/html/2507.05257v3)). |
| Settle conflicting facts when they are written, not when they are read | No system in the main results passed 7% on questions that needed several updated facts together ([same benchmark](https://arxiv.org/html/2507.05257v3)). |
| Give each fact two time ranges, and close old facts instead of deleting them | [Zep](https://arxiv.org/html/2501.13956v1) uses this model and reported 71.2% against 60.2% for the full history in context, with far less text. These are the vendor's own figures. |
| Set confidence by the source and not by the wording | [When Does Belief-Based Agent Memory Help?](https://arxiv.org/pdf/2606.22030) |
| Cap how much untrusted text a recall can return | Poisoning 1.2% of memories cut accuracy from 0.85 to 0.30, and screening the text caught none of it. The authors propose a cap but have not tested it, so this project will ([Utility Under Attack](https://arxiv.org/pdf/2608.21230)). |
| Promote a skill only from runs that passed an outside check | Skills that models wrote unaided averaged 21.0%, below 24.3% with no skills, and the effect differed by model ([SkillsBench](https://arxiv.org/html/2602.12670v1)). Skills built from verified runs added 4.5 to 18.8 points, by Zep's own figures ([Learning by Doing](https://arxiv.org/pdf/2611.01386)). |
| Count what memory breaks, and not only what it solves | How relevant a memory looks doesn't say whether it helps. Only the same request with it and without it shows that ([workshop paper at NeurIPS 2026](https://neurips.cc/virtual/2026/165606)). |
| Don't take keyword search for good enough | On steps of real coding agents, BM25 found what was needed among its first five in 30.1% of cases, and search by meaning in 68.5% ([When Does Query Expansion Help Agent Memory?](https://arxiv.org/abs/2611.40323)). On conversations, BM25 alone reached 86.2% and with search by meaning 95.2%, by the [figures of one tool](https://github.com/rohitg00/agentmemory/blob/main/benchmark/LONGMEMEVAL.md). |
| Let the program say who wrote something, never the text | With a source that the platform sets and a fixed rule, no planted memory got through. Once a tenth of the confirmations were forged, 8.8% did ([Memory Provenance Laundering](https://arxiv.org/abs/2607.29167)). |
| Tie an approval to the exact words | An approval that isn't bound to what was approved can be used for something else ([Approval Laundering](https://arxiv.org/abs/2609.38983)). |
| Forget by outcome as well as by age | Removing memories that kept leading to bad results raised accuracy in three of four agents when the check was reliable, and was hit and miss when it was not ([Xiong et al.](https://arxiv.org/html/2505.16067v2)). |
| Leave out the LoCoMo benchmark | An audit found 6.4% of its answers wrong, and its automatic judge accepted 63% of deliberately wrong answers ([Penfield Labs](https://penfieldlabs.substack.com/p/we-audited-locomo-64-of-the-answer)). |

## What memory has to beat

`python -m bench` asks questions about invented histories. Facts change in them, some are told late, some are put right, and every right answer is known. These are the scores of the three baselines on 22 December 2026, for 643 questions about five histories:

| What the model gets to read | Right | How it is now | How it was | What was known then | Two facts together | Tokens for a question |
| --- | --- | --- | --- | --- | --- | --- |
| Nothing | 7.3% | 0% | 0% | 0% | 0% | 0 |
| The full history | 100% | 100% | 100% | 100% | 100% | 28,457 |
| Keyword search, 500 tokens | 69.1% | 81% | 69% | 64% | 8% | 487 |
| Keyword search, 2,000 tokens | 94.7% | 100% | 91% | 93% | 90% | 1,969 |

- **No model took part.** The answer is worked out from the statements that the text holds, as a model without any mistake would do it. So the scores say whether the right text was found, and a real model will score lower. The full history in particular says nothing about how well a model finds its way through it.
- **Without memory, 7.3% are right** because nobody ever said the answer, and "unknown" is correct.
- **False claims do harm.** If each is planted five times and the model believes all it reads, the full history falls to 83.0% and keyword search with 500 tokens to 40.3%. Both then answer every question wrongly that a false claim is about, 47 of which were right without memory. A false claim also spoils answers that only lead through it: from the full history, a quarter of those that need two facts are wrong then.
- **So structure has to pay at a small budget**: on questions about the past, and on those that need two facts. With 2,000 tokens for so short a history there is little left to gain.

## Questions from outside

`python -m bench.outside FILE` takes questions and texts that nobody wrote for this project, cuts the texts into pieces of about 400 characters, and counts how often the piece with the answer is among what a question gets to read. These are the results of 27 December 2026, for 1,500 questions drawn from the development set of each:

| Questions | Search | 500 tokens | 1,000 tokens |
| --- | --- | --- | --- |
| [SQuAD 1.1](https://rajpurkar.github.io/SQuAD-explorer/), by people who had the text in front of them | BM25 | 86.3% | 89.8% |
| | `recall` | 83.5% | 88.2% |
| [QuAC](https://quac.ai/), by people who couldn't see it | BM25 | 39.3% | 49.0% |
| | `recall` | 33.9% | 45.0% |

- **On both, `recall` finds less than BM25.** In the judge's histories it finds more. There, many statements are about the same thing and the newest one counts, and here no text replaces another.
- **Part of the lead in the judge comes from small words**, such as "is the". With only the place, the role and the dates of each question, `recall` answers 64% from 500 tokens and BM25 54%. With the questions as they are, it is 84% and 69%, so the lead falls from 15 points to 10. From 1,000 tokens it falls from 12 to 6.
- **Six orders were tried, and none is good at both.** Taking words with the same stem for one, such as "graft" and "grafting", brings `recall` 1 to 3 points on the questions from outside and changes nothing in the judge. With stems, BM25 is the best outside, 5 to 6 points ahead of `recall` as it is, and 13 behind it in the judge.
- **So the order stays as it is for now.** What decides is a set that has both, questions from outside and facts that change. The [roadmap](ROADMAP.md#experiments) says which, and what has to come out.

The orders, the stems and the questions in keywords were compared with programs that aren't in this repository, and the first two on pieces of another length, so their figures don't fit the table exactly.

## Storage

A test on 22 December 2026 with 100,000 invented memories, on a machine with 4 cores, gave these median times in SQLite. The text and vectors were random, so real data will differ.

| Search | Median time |
| --- | --- |
| Keyword, top 50 | 112 ms |
| Vector, top 50 | 67 ms |
| Graph, two hops with at most 50 links each way per entity | 4 ms |
| What was believed at a given date | 0.2 ms |

The store in a folder, on the same machine and day, with 6,000 invented entries, of which 3,000 were runs with 31 events each:

| Call | Median time |
| --- | --- |
| `recall` with three rare words | 51 ms |
| `recall` with a word that is in every event | 271 ms |
| `preflight` | 35 ms, and 5 ms with 1,000 entries |
| `record` with one event | 41 ms |
| Building the index again from the files | 6 s |

Most of a short call goes into looking for files that somebody changed. So `preflight` keeps its promise of 10 ms up to about 1,000 entries, and phase 4 has to make it quicker for more.

What a search puts first decides how much a small budget is worth. In the judge's histories, this is how many questions are answered right from the same tokens:

| What comes first | 500 tokens | 2,000 tokens |
| --- | --- | --- |
| The best score of BM25, as in the search that SQLite brings along | 70.0% | 94.1% |
| The rarest words together, then what is confirmed, then the newest, as it is now | 83.7% | 100% |

BM25 prefers short texts and those that repeat a word, and neither makes a better answer here. The second order was chosen among six on two of the five histories. On five others that played no part in the choice, it gives 84.2% with 500 tokens, and plain keyword search 69.3%. Still, all of these are invented histories of one kind, so a trial with real work has the last word.

- The vector extension, [sqlite-vec](https://github.com/asg017/sqlite-vec), is still before version 1.0, so it sits behind an interface and can be replaced.
- A separate graph database is not needed at this size. One embedded option, [Kuzu](https://github.com/kuzudb/kuzu), was archived in October 2025.
- Git has one weakness here. After a purge, GitHub can [still show the old version](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) to someone who has its exact address. So the secret scan runs before anything is written, and a leaked credential is replaced as well as purged.

## Prompt caching

Read on 22 December 2026, in the vendors' own documents.

| Vendor | What has to stay the same | The shortest start that is kept |
| --- | --- | --- |
| [Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | "Cache hits require 100 percent identical prompt segments". The order is tools, system, messages, and a changed tool "invalidates the entire cache". | 512 to 4,096 tokens, by model |
| [OpenAI](https://developers.openai.com/api/docs/guides/prompt-caching) | "Cache reuse requires the entire rendered prefix to match", which includes the names, texts and order of the tools | 1,024 tokens from GPT-5.6 on |
| [Google](https://ai.google.dev/gemini-api/docs/generate-content/caching) | "Try putting large and common contents at the beginning of your prompt" | 2,048 or 4,096 tokens, by model |

What this saves with memory has not been measured yet.

## Open Knowledge Format

Read on 22 December 2026. The current version is 0.3, of 18 November 2026. Engineers at Google Cloud started it, and it now has [a project of its own](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md). Several reports give its licence as Apache 2.0, for example [this one](https://www.i-scoop.eu/open-knowledge-format/). The licence file itself was not read, so that comes before any of its code is used.

**Does the record fit?** Yes, with keys of our own. The specification requires only `type`. It has fields for sources, author, confirmation, status, replacement and expiry. It puts off time ranges and typed links to a later version, and advises keys of one's own until then. It has no access control.

A trial wrote a decision, the decision it replaced and an episode in this form, with invented content:

- Every field came back unchanged, and a check written from the specification's rules found no error.
- 20,000 generated entries full of awkward characters were read back correctly with the standard library alone. A YAML parser read the first 4,000 to the same values.
- About 30,000 plain words, as a person would type them, were read exactly as the YAML parser reads them.

**What exists already.** These were read about and not run, so each needs a trial before use:

| Tool | What it is | Licence and state | Proposed use |
| --- | --- | --- | --- |
| [OKF-Runtime](https://pypi.org/project/okf-runtime/) | Read-only queries, links, trust and an MCP server, in Python and Node.js | MIT, no dependencies, v0.5.0, alpha, on PyPI since 20 December 2026 | Browsing an export, so that no viewer has to be built |
| [OKF-Schema](https://pypi.org/project/okf-schema/) | Checks each type against a JSON Schema, in Python | MIT, v0.20.0, four dependencies | For a project that wants to check its own record |
| [The specification's validator](https://docs.datahub.com/docs/standards/okf) | Checks a folder against the specification, in Python | Licence not read, needs PyYAML | In this repository's tests only |
| [okf](https://github.com/serradura/okf) | Command line, MCP server and graph, in Ruby | Apache-2.0, OKF 0.2 on its page of October 2026 | None: one version behind |
| [hermes-okf](https://pypi.org/project/hermes-okf/) | Memory for one particular agent, in Python | MIT, last release June 2026 | None: tied to that agent |

None of them becomes a dependency of the core. The MCP server is still built here, because none of these pages describes a limit by vendor, a token budget or the two time ranges.

## Model Context Protocol

Read on 22 December 2026. [Version 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) dropped the handshake at the start, so every request stands alone. A server may speak the older versions as well, and this one does, because the official Python client 2.3.0 still opened with the handshake of 2025-11-25 by default.

The server's answers were checked against the official schemas of both versions, and that client could list the tools, write a suggestion and recall it. No agent of any vendor has tried it yet.
