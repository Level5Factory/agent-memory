# Roadmap

**Status:** version 0.1.2 keeps decisions and the log of past runs, finds them again, and checks an action against rules that somebody writes. The project's owner approved this order on 27 December 2026. The design is in [ARCHITECTURE.md](ARCHITECTURE.md), and [PRODUCT.md](PRODUCT.md) says what others offer and what memory costs.

Each part is switched on by itself. One that misses its gate is changed once, or left out. Its number is written down before the first result, there is one round for each idea, and nothing is tuned on questions that serve to check.

| Version | What it brings | Gate |
| --- | --- | --- |
| 0.1 Decisions and runs (out) | Plain files in the Open Knowledge Format (OKF) with a SQLite index, lookup by key and by words, sharing settings, command line, MCP server | The contract tests pass, and it beats no memory in the judge |
| 0.2 Any agent, with one command | `agent-memory connect` finds the agents on the machine, shows what it would write into their settings, and writes it after a yes. `disconnect` takes it out. A cloud session fetches the memory at its start and saves it at its end. An install by name, and an estimate of tokens for each vendor | An empty machine gets to a first answer with at most three commands and in 30 seconds, and agents from three vendors each find a decision that another one of them kept |
| 0.3 Remembers by itself | Where an agent has hooks, memory keeps what the person said, what the agent answered at the end, and what failed, without a model. The agent at work writes the few notes worth having, each with a quote that the program looks up in the text. Notes from the agents' own memories can be taken in | None of 200 planted secrets of the known forms is kept, notes and raw text together find at least as much as raw text alone, and a hook takes at most 0.3 seconds |
| 0.4 Facts that change | Two time ranges, merging, sources and confidence. A newer fact closes the older one by its dates, also if the older one is told later. Two that may contradict each other are shown side by side, and memory doesn't guess | On questions that others wrote about facts that change, the newest comes first in 14 of 15. Others lose at most 1 point, and wrong answers in the judge don't rise. A program tries every order in which up to four facts can arrive, and each ends in the same state |
| 0.5 Search by meaning, as an extra install | For short entries first, and for raw text only if it wins there too | 5 points ahead on new questions, with an interval above 0, and at most 2 points more wrong answers in the judge. The [first attempt](EVIDENCE.md#questions-from-outside) missed both |
| 0.6 Learns from failures | Repeated failures become rules, verified runs become skills | Fewer repeated failures, no more tasks broken than saved, and checks under 10 ms also with more than 1,000 entries |
| 1.0 Only what wins (calls frozen) | Links between facts, a page to look through memories, summaries, and an archive for what is old and of no use | Links answer more questions that need several facts. After many cycles, scores are no worse than with raw episodes alone |

**Why facts come before search by meaning:** without them, a better search finds more of what is out of date, as the first attempt did.

**Memory calls no model.** The agent at work draws the facts out, because it has read the text already.

Version 0.6 needs recorded runs with known outcomes, which agent-cognition produces, and runs with real models, whose price the owner sees first.

## The specification, item by item

| Item of the [specification](SPEC.md) | First version | Works when | Version |
| --- | --- | --- | --- |
| 1 Working scratchpad | Session values with an expiry | Values never outlive their session or show up in another | 0.1 |
| 1 Episodic memory | Append-only log of steps, tool results and failures, with decisions as entries of their own | Any past run can be replayed in order | 0.1 |
| 1 Semantic knowledge graph | Facts with their sources in 0.4, and links between them as SQLite tables only if they win | Every fact leads back to an episode | 0.4, 1.0 |
| 1 Procedural skill store | Versioned skills in the Agent Skills format, and rules, each with its tests and its results per model | An older version can always be restored | 0.6 |
| 2 Event-driven extraction | The agent at work writes candidates when a task closes, each with a quote | Precision and recall are measured on a hand-labelled set | 0.3 |
| 2 Entity resolution and deduplication | Exact match, then similar names. The agent at work or a person decides the close calls | Merges can be undone, and wrong merges are counted | 0.4 |
| 2 Sleep and compaction cycles | A command that writes summaries beside the episodes | Scores after many passes are no worse than raw episodes alone | 1.0 |
| 3 Bi-temporal versioning | True from and until, learned and dropped | Every dated question on generated histories is right | 0.4 |
| 3 Contradiction and supersession | Close the old fact and link the new one. If neither clearly wins, mark both disputed. | Facts that depended on the old one are flagged for review | 0.4 |
| 3 Provenance and confidence | Confidence starts from the kind of source and moves with outcomes | A confident-sounding outside text can't outrank a passing test | 0.4 |
| 4 Multi-signal search | Words first, then meaning, then links, merged by rank | Each added signal beats the version without it, or it is left out | 0.1, 0.5, 1.0 |
| 4 Temporal and salience ranking | Recency, use, task fit and confidence | Beats rank merging alone on the same questions | 0.4 |
| 4 Budget-aware packing | Priority order with sizes, cut to the budget, untrusted share capped | Never exceeds the budget, and holds up in a poisoned store | 0.1, 0.3 |
| 5 Failure-to-rule compilation | After three separate tasks fail the same way, a rule is proposed | The rule catches the recorded failures and passes the recorded successes | 0.6 |
| 5 Trajectory promotion | After three verified successes, the steps become a skill with parameters | It passes on a task it was not built from | 0.6 |
| 5 Controlled forgetting and decay | Archive by age, use and outcome. Decisions, rejected approaches and audit records are exempt. | Recall improves or holds, and `explain` still finds archived items | 1.0 |

Three is a starting value, to be tuned on recorded runs.

## Asked for by other projects

These are small additions, apart from the first. None of them may hold a version up.

**The shared shelf**, on which an approved rule reaches every project that opted in. It has no version yet, because it needs an owner's word on who may put something there.

**A list of all that holds**, for a type, a scope or a label, always in the same order. `recall` leaves out what doesn't fit the budget, and `get` needs the exact key.

**Taking over many decisions at once**, for example from a board, each with the person, their exact words and a link. Until then, `propose` takes them one by one.

**A check by somebody else.** Whoever runs `settle` for a check says who it is, `explain` tells it, and the author of an entry is refused. It only stops mistakes, because an agent can give another name.

**Open questions in `problems`.** Two suggestions for one key that nobody has confirmed are listed there as well, apart from two confirmed ones, which contradict each other.

## How it is measured

Memory counts as better only when it solves more tasks than the simpler version at the same token budget, without breaking tasks that worked before.

- **The judge.** `python -m bench` runs any store against three baselines, which are no memory, the full history and plain keyword search: `python -m bench --store agent_memory.standin:InMemory`. It is in this repository and not in the package. The first scores are in [EVIDENCE.md](EVIDENCE.md#what-memory-has-to-beat).
- **Baselines.** The full history is a hard one, because many test histories now fit in one context window.
- **Public tests.** LongMemEval for updated facts and time questions, and MemoryAgentBench for conflicting facts. LoCoMo is left out, for the reason in [EVIDENCE.md](EVIDENCE.md).
- **Questions from outside.** `python -m bench.outside` reads any file in the format of SQuAD, and with `--conversations` those of LongMemEval. The [results with LongMemEval](EVIDENCE.md#questions-from-outside) decided what `recall` puts first. SQuAD and QuAC played no part in that.
- **Tests of its own.** Generated histories with known answers for every date, a store with planted false memories, and agent-cognition's recorded runs.
- **What is reported.** Tasks gained, tasks broken by memory, repeated failures, tokens, cost and response time, for models from at least two vendors.
- **What it costs to use.** `tests/limits.toml` says how many characters the tools and each answer may take, how much of a prompt's start has to stay the same, how many of the judge's questions must be answered from 250 and 500 tokens, and how many may get a wrong answer. A pull request that is worse fails, and one that is more than 2% better writes down the new number.
- **When a difference counts.** Each comparison runs on at least three histories, with a real model at least three times on each, and the gain is larger than the spread between all of these runs.

Every pull request runs the tests that need no model. Tests that call a model run only at a gate, once a small sample has shown the likely cost and the owner has seen it. The judge sends nothing before a limit is set, and asks through any program that reads a prompt and prints an answer.

## Experiments

What is only assumed is in [EVIDENCE.md](EVIDENCE.md#what-is-not-proven). These are the next tests of it, in the order in which they are planned. The measure, the rule and the end of each are written down before it starts, and don't change afterwards.

| Question | Measure | What follows | It ends |
| --- | --- | --- | --- |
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
| Cloud sessions are wiped and take their memory with them | Each session saves its files to Git as it goes. Version 0.2 has to show that such sessions may push to the memory branch. |
| A purged secret lives on in a derived memory or a copy | Every derived memory lists its sources, so a purge follows them. A person also gives the memory branch, which holds no code, a new history with `sync --new-history`. A leaked credential is replaced as well. |
| Drawing out facts costs tokens | The agent at work writes only a few notes, and the raw text costs none |
| OKF changes, or is given up | It is below version 1.0 and one company started it. Everything about it is in one module, each record names its version, and the files stay readable Markdown without it. |
| Private memory reaches a vendor that may train on it | A vendor list for each project, terms checked by account, and entries marked local only |
| Memory turns out not to help, here or in one project | The gates show it early, trials run one part at a time, and version 0.1 is still useful as a searchable history |
