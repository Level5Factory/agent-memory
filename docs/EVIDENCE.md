# Evidence for the design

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
| Forget by outcome as well as by age | Removing memories that kept leading to bad results raised accuracy in three of four agents when the check was reliable, and was hit and miss when it was not ([Xiong et al.](https://arxiv.org/html/2505.16067v2)). |
| Leave out the LoCoMo benchmark | An audit found 6.4% of its answers wrong, and its automatic judge accepted 63% of deliberately wrong answers ([Penfield Labs](https://penfieldlabs.substack.com/p/we-audited-locomo-64-of-the-answer)). |

## Storage

A test on 22 December 2026 with 100,000 invented memories, on a machine with 4 cores, gave these median times in SQLite. The text and vectors were random, so real data will differ.

| Search | Median time |
| --- | --- |
| Keyword, top 50 | 112 ms |
| Vector, top 50 | 67 ms |
| Graph, two hops with at most 50 links each way per entity | 4 ms |
| What was believed at a given date | 0.2 ms |

- The vector extension, [sqlite-vec](https://github.com/asg017/sqlite-vec), is still before version 1.0, so it sits behind an interface and can be replaced.
- A separate graph database is not needed at this size. One embedded option, [Kuzu](https://github.com/kuzudb/kuzu), was archived in October 2025.
- Git has one weakness here. After a purge, GitHub can [still show the old version](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) to someone who has its exact address. So the secret scan runs before anything is written, and a leaked credential is replaced as well as purged.
