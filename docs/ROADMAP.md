# Roadmap

**Status:** v0.1.0 has phase 0 and the parts of phase 1 that one project needs. From phase 4 it has the checks before an action, with rules that somebody writes. The shared shelf, the trial with agents from two vendors, and rules that come from failures are still to come. The project's owner approved the start on 22 December 2026. The later phases are proposed. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

Other projects can use memory from phase 1. A phase that misses its gate is fixed, simplified or dropped, and is not merged into the default path.

| Phase | What it brings | Gate |
| --- | --- | --- |
| 0 Contract and measuring | Typed calls, contract tests, a stand-in store, and the test harness with its baselines | The stand-in passes the contract tests, and the baseline scores repeat |
| 1 Decisions, episodes and scratchpad (v0.1.0) | Plain files in the Open Knowledge Format (OKF) with a SQLite index, exact and keyword lookup, sharing settings, command line, MCP | Two projects in different organizations and agents from two vendors use it, and it beats no memory |
| 2 Beliefs (v0.2.0) | Fact extraction, merging duplicates, two time ranges, conflicts, sources and confidence | Every dated question is right, and questions on updated facts beat phase 1 |
| 3 Hybrid recall (v0.3.0) | Vector search, graph hops, ranking, packing to a budget, a cap on untrusted text | Beats phase 2 at the same token budget, and holds up in a poisoned store |
| 4 Rules and skills (v0.4.0) | Repeated failures become rules, verified runs become skills, checks before an action | Fewer repeated failures, checks under 10 ms also with more than 1,000 entries, and no rise in tasks that memory breaks |
| 5 Sleep and forgetting (v1.0.0, calls frozen) | Compaction, decay, archive, full rebuild from the record | After many cycles, scores are no worse than with raw episodes alone |

Phase 4 needs recorded runs with known outcomes, which agent-cognition produces from its milestone 2.

## The specification, item by item

| Item of the [specification](SPEC.md) | First version | Works when | Phase |
| --- | --- | --- | --- |
| 1 Working scratchpad | Session values with an expiry | Values never outlive their session or show up in another | 1 |
| 1 Episodic memory | Append-only log of steps, tool results and failures, with decisions as entries of their own | Any past run can be replayed in order | 1 |
| 1 Semantic knowledge graph | Entities and relations as SQLite tables | Every fact leads back to an episode | 2 |
| 1 Procedural skill store | Versioned skills in the Agent Skills format, and rules, each with its tests and its results per model | An older version can always be restored | 4 |
| 2 Event-driven extraction | Runs when a task closes, and stores candidates only | Precision and recall are measured on a hand-labelled set | 2 |
| 2 Entity resolution and deduplication | Exact match, then similar names, then a model for the close calls | Merges can be undone, and wrong merges are counted | 2 |
| 2 Sleep and compaction cycles | A command that writes summaries beside the episodes | Scores after many passes are no worse than raw episodes alone | 5 |
| 3 Bi-temporal versioning | True from and until, learned and dropped | Every dated question on generated histories is right | 2 |
| 3 Contradiction and supersession | Close the old fact and link the new one. If neither clearly wins, mark both disputed. | Facts that depended on the old one are flagged for review | 2 |
| 3 Provenance and confidence | Confidence starts from the kind of source and moves with outcomes | A confident-sounding outside text can't outrank a passing test | 2 |
| 4 Multi-signal search | Keyword in phase 1, then vector and graph hops, merged by rank | Each added signal beats the version without it, or it is left out | 1, 3 |
| 4 Temporal and salience ranking | Recency, use, task fit and confidence | Beats rank merging alone on the same questions | 3 |
| 4 Budget-aware packing | Priority order with sizes, cut to the budget, untrusted share capped | Never exceeds the budget, and holds up in a poisoned store | 3 |
| 5 Failure-to-rule compilation | After three separate tasks fail the same way, a rule is proposed | The rule catches the recorded failures and passes the recorded successes | 4 |
| 5 Trajectory promotion | After three verified successes, the steps become a skill with parameters | It passes on a task it was not built from | 4 |
| 5 Controlled forgetting and decay | Archive by age, use and outcome. Decisions, rejected approaches and audit records are exempt. | Recall improves or holds, and `explain` still finds archived items | 5 |

Three is a starting value, to be tuned on recorded runs.

## First issues

These cover phases 0 and 1. Each becomes a pull request that can be reviewed in one go.

1. Package skeleton for Python 3.11 to 3.13 on Linux and Windows, with checks that every dependency has a permissive licence and that the core imports no vendor's package.
2. Types for the calls and the memory record, with an interface version.
3. Contract tests, and an in-memory stand-in store that passes them.
4. Test harness with three baselines: no memory, full history in context, and keyword search over raw episodes.
5. The record in OKF 0.3: a JSON Schema for each type, a reader and a writer in the standard library, sample files that agent-cognition can test with, and a secret scan before anything is written. The specification's own validator runs in the tests.
6. SQLite index that can be rebuilt from the files.
7. Decision entries: who decided, their exact words, status, what they replace, and exact lookup.
8. `record` in batches with task boundaries, and `feedback`.
9. Settings: a switch for each part, the three sharing settings and the vendor list, with tests that nothing leaks between projects, organizations or vendors.
10. `recall` with keyword search and a token budget.
11. Scratchpad with expiry, `explain` and `purge`.
12. Command line with JSON in and out and clear exit codes.
13. MCP server over the same calls, tools only and read-only by default, tried with agents from two vendors.
14. OKF export for one vendor or for the shared shelf, with tests that nothing hidden gets out.
15. Saving to and loading from the Git branch, then release v0.1.0.

## Right after v0.1.0

These are small additions that other projects asked for, the first one first. None of them may hold v0.1.0 up.

**Recall for one place in the work.** Done: `recall` and `standing` take a context, such as `{"stage": "2.3", "role": "reviewer"}`, and give what is for it. [ADOPTION.md](ADOPTION.md#one-memory-for-several-roles) says how. It stays as long as recall is better with it than without, at the same token budget, which [every pull request measures](../tests/limits.toml).

**A check of the project's own before a write.** Done: a program of the project sees what is about to be written and may refuse it. [ADOPTION.md](ADOPTION.md#a-check-of-your-own-before-a-write) says how. The environment names the program, and no file in the repository can, so nothing runs on the machine of somebody who only looks at a project.

**A list of all that holds**, for a type, a scope or a label, always in the same order. `recall` leaves out what doesn't fit the budget, and `get` needs the exact key.

**Taking over many decisions at once**, for example from a board, each with the person, their exact words and a link. Until then, `propose` takes them one by one.

**A check by somebody else.** Whoever runs `settle` for a check says who it is, `explain` tells it, and the author of an entry is refused. It only stops mistakes, because an agent can give another name.

**Open questions in `problems`.** Two suggestions for one key that nobody has confirmed are listed there as well, apart from two confirmed ones, which contradict each other.

## How it is measured

Memory counts as better only when it solves more tasks than the simpler version at the same token budget, without breaking tasks that worked before.

- **The judge.** `python -m bench` runs any store against the three baselines in issue 4: `python -m bench --store agent_memory.standin:InMemory`. It is in this repository and not in the package. The first scores are in [EVIDENCE.md](EVIDENCE.md#what-memory-has-to-beat).
- **Baselines.** The full history is a hard one, because many test histories now fit in one context window.
- **Public tests.** LongMemEval for updated facts and time questions, and MemoryAgentBench for conflicting facts. LoCoMo is left out, for the reason in [EVIDENCE.md](EVIDENCE.md).
- **Questions from outside.** `python -m bench.outside` reads any file in the format of SQuAD. There, `recall` finds [less than BM25](EVIDENCE.md#questions-from-outside), other than in the judge.
- **Tests of its own.** Generated histories with known answers for every date, a store with planted false memories, and agent-cognition's recorded runs.
- **What is reported.** Tasks gained, tasks broken by memory, repeated failures, tokens, cost and response time, for models from at least two vendors.
- **What it costs to use.** `tests/limits.toml` says how many characters the tools and each answer may take, how much of a prompt's start has to stay the same, how many of the judge's questions must be answered from 250 and 500 tokens, and how many may get a wrong answer. A pull request that is worse fails, and one that is more than 2% better writes down the new number.
- **When a difference counts.** Each comparison runs on at least three histories, with a real model at least three times on each, and the gain is larger than the spread between all of these runs.

Every pull request runs the tests that need no model. Tests that call a model run only at a gate, once a small sample has shown the likely cost and the owner has seen it. The judge sends nothing before a limit is set, and asks through any program that reads a prompt and prints an answer.

## Experiments

What is only assumed is in [EVIDENCE.md](EVIDENCE.md#what-is-not-proven). These are the next tests of it, in the order in which they are planned. The measure, the rule and the end of each are written down before it starts, and don't change afterwards.

| Question | Measure | What follows | It ends |
| --- | --- | --- | --- |
| Which order finds most, where people really talk and facts change? | [LongMemEval-S](https://github.com/xiaowu0162/LongMemEval): how often all the evidence is in 500 and in 1,000 tokens, for `recall`, BM25, and both with stems | The best one becomes the order of `recall` if it is ahead by 3 points or more, and `wrong_share` doesn't rise by more than 2 points | After six orders at most, compared on one half and checked once on the other |
| Does memory help an agent, or harm it? | The same tasks with memory and without, three times each, with models of two vendors: tasks gained, tasks lost, tokens for each solved task | A part that loses as many tasks as it gains is off unless a project asks for it | At the cost that the owner has set |
| Does an entry that is out of date, or is for another place, lead an agent astray? | Tasks of the same kind with such an entry planted: tasks lost | If more than one in twenty is lost, the text of an answer has to say more, or `recall` less | With the run above, since both use the same tasks |
| Is a short `standing` as good as a long one? | The same tasks with 500 and with 2,000 tokens | The smaller one becomes the default if it loses no more tasks than chance would explain | With the run above |
| Does a second agent find a wrong entry? | 40 decisions, 20 of which say something else or more than the message does: how many are found, and how many right ones are refused | The guide recommends it only if 18 of the 20 are found, and at most 2 right ones refused | After one run with one model of each of two vendors |

**When to stop mending.** If three reviews in a row find a fault in the same place, it isn't mended a fourth time the same way. A test with many inputs or all orders of steps comes first, or a smaller promise.

## Risks

| Risk | What limits it |
| --- | --- |
| Private work leaks into a public repository | Memory files only in private repositories, no function that crosses organizations, a secret scan before anything is written, invented test data |
| False or planted memories steer the agent | Source kinds set by the caller's identity, a cap on untrusted text, and a gate with a poisoned store |
| Consolidation slowly makes memory worse | Episodes are never edited, and summaries have to match raw episodes on the tests |
| A learned rule blocks good work | New rules start as warnings, are tested against recorded successes, and retire if they keep misfiring |
| Cloud sessions are wiped and take their memory with them | Each session saves its files to Git as it goes. Phase 1 also has to show that such sessions may push to the memory branch. |
| A purged secret lives on in a derived memory or a copy | Every derived memory lists its sources, so a purge follows them. A person also gives the memory branch, which holds no code, a new history with `sync --new-history`. A leaked credential is replaced as well. |
| Extraction runs up model costs | It runs only when a task closes, under a spending cap set per project |
| OKF changes, or is given up | It is below version 1.0 and one company started it. Everything about it is in one module, each record names its version, and the files stay readable Markdown without it. |
| Private memory reaches a vendor that may train on it | A vendor list for each project, terms checked by account, and entries marked local only |
| Memory turns out not to help, here or in one project | The gates show it early, trials run one part at a time, and phase 1 is still useful as a searchable history |
