# Rules for agents and contributors working here

What memory must do is in [`docs/SPEC.md`](docs/SPEC.md), the design in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), the work ahead in [`docs/ROADMAP.md`](docs/ROADMAP.md), how a project uses it in [`docs/START.md`](docs/START.md) and [`docs/ADOPTION.md`](docs/ADOPTION.md), and the research in [`docs/EVIDENCE.md`](docs/EVIDENCE.md).

- **These files are the current version.** Work that changes the design or the order changes the file in the same pull request. Only the owner changes the specification.
- **Nothing confidential.** This repository is public. No name, content or detail of a private project appears in its files, commit messages, branch names, issues or pull requests. Examples and test data are invented, and no real memory is ever stored here. The same holds for how the work runs: costs, limits, use of tokens, logs, results of trials elsewhere, and details of a machine or a session. What is measured about this package itself is not meant.
- **Before anything goes to a public repository, three separate checks pass:** the leak guard, your own reading, and a second reader who looks only for leaks. This holds for code, commits with their messages, names of branches, everything written in issues and pull requests, and what a workflow is written to print or post. If one fails or can't run, push and post nothing. Report a leak that may be out already to the owner in private, never in public. How it is done: [going-public.md](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/going-public.md).
- **The core installs nothing.** Only Python's standard library, from 3.11. Extras are optional installs.
- **No vendor is built in.** No part of the core needs one vendor's model, tool or agent.
- **Memory is built here.** No other project's memory tool is used in its place.
- **"Could not look" is never "nothing found".** An answer says when something went wrong, and memory never gives a permission.
- **Every store keeps every promise.** A new store runs all of `agent_memory.contract`. A new promise is added there, with a planted fault in `tests/test_contract.py` that the case has to catch. A change to a call or a promise raises `INTERFACE`.
- **The judge stays honest.** `bench` never depends on how a store works inside, and a change to what it asks makes older scores useless, so say so in `docs/EVIDENCE.md`. A run with a real model costs money, and only the owner decides on it.
- **Keep the layers.** A part imports only the parts above it in the architecture's table. A new part is added to that table, which the test reads.
- **Few tokens, and nothing found less.** `tests/limits.toml` has a limit for what memory adds to a prompt, and for how much it finds. A change that needs more says why beside the new limit.
- **Never skip or loosen a test to get a pass.**
- **Licences.** Permissive ones only, such as MIT, BSD, Apache-2.0 or ISC. Code without a licence is not used.
- **Changes.** Each pull request closes its issue. The main branch is never rewritten.
- **Before you say that work is done:** `mypy src tests bench`, `ruff check .` and `pytest` pass. They need `pip install -e . pytest mypy ruff`.

## Review and merge

Mark a pull request ready when it is finished. Claude then reviews it, and it merges by itself once the review has approved it and every check has passed. As in [all repositories here](https://github.com/Level5Factory/agent-infrastructure-operations#review-and-merge), no kind of file and no size waits for a person. A pull request from a fork does, so leave it open.

Use the commands on that page only if the review approved a change and the workflow could not merge it, as with a change to a workflow, or if the workflow could give no review. They merge only what a fresh reviewer has approved and what has passed every check. Merge in no other way.

Every review costs money. So keep the description short and true, mend everything that a review names in one push, and don't push for remarks that are not in the way.

## Wiki

[`openwiki/`](openwiki/quickstart.md) says how the code works now, for whoever changes it. Change it only with `tools/wiki.py` of common-agent-infrastructure-operations, as [its guide](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/documentation.md#keep-the-wiki-true) says. Run `wiki.py due` once a week or after a larger change, not after each pull request. It says whether an update is worth it, and what to do then.

OpenWiki writes the section below. Where it asks for the narrowest validation, that is meant for the time while you work. Before you say that work is done, all the commands above have to pass.

<!-- OPENWIKI:START -->

## OpenWiki

This repository has a generated `openwiki/` evidence index. It is optional just-in-time context, not required startup reading.

- Do not enumerate, preload, or search wikis at task start. Use retrieval when the user asks for it, when unfamiliar architecture or dependency behavior materially affects the task, or when source inspection leaves an important uncertainty. Stop once the question is grounded.
- When those conditions apply and OpenWiki retrieval tools are available, use `openwiki_search` for just-in-time context and `openwiki_read` for the relevant complete sections. If search returns `workspace_required`, ask which listed workspace to use and retry with its ID.
- Use `openwiki_list_workspaces` or `openwiki_list_wikis` when workspace membership itself needs to be discovered.
- If the retrieval tools are unavailable, read `openwiki/quickstart.md` and follow its links to the relevant pages.
- Treat source code and tests as authoritative. A brief's unknowns and review items are verification gaps, not automatic requirements.
- Prefer the narrowest quiet validation that proves the changed behavior. Preserve complete failure output.

Use the repository's documented maintenance process to refresh generated pages after source changes. Check its configuration and completed runs before relying on automatic updates. Do not hand-edit generated OpenWiki pages unless explicitly asked; prefer updating source code/docs and letting OpenWiki regenerate.

<!-- OPENWIKI:END -->
