# Rules for agents and contributors working here

What memory must do is in [`docs/SPEC.md`](docs/SPEC.md), the design in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), the work ahead in [`docs/ROADMAP.md`](docs/ROADMAP.md), how a project uses it in [`docs/ADOPTION.md`](docs/ADOPTION.md), and the research in [`docs/EVIDENCE.md`](docs/EVIDENCE.md).

- **These files are the current version.** Work that changes the design or the order changes the file in the same pull request. Only the owner changes the specification.
- **Nothing confidential.** This repository is public. No name, content or detail of a private project appears in its files, commit messages, branch names, issues or pull requests. Examples and test data are invented, and no real memory is ever stored here.
- **The core installs nothing.** Only Python's standard library, from 3.11. Extras are optional installs.
- **No vendor is built in.** No part of the core needs one vendor's model, tool or agent.
- **Memory is built here.** No other project's memory tool is used in its place.
- **"Could not look" is never "nothing found".** An answer says when something went wrong, and memory never gives a permission.
- **Keep the layers.** A part imports only the parts above it in the architecture's table. A new part is added to that table and to the test.
- **Never skip or loosen a test to get a pass.**
- **Licences.** Permissive ones only, such as MIT, BSD, Apache-2.0 or ISC. Code without a licence is not used.
- **Changes.** Each pull request closes its issue. The main branch is never rewritten.
- **Before you say that work is done:** `mypy src tests`, `ruff check .` and `pytest` pass. They need `pip install -e . pytest mypy ruff`.

## Review and merge

Mark a pull request ready when it is finished. Claude then reviews it, and it merges by itself once the review has approved it and every check has passed. As in [all repositories here](https://github.com/Level5Factory/agent-infrastructure-operations#review-and-merge), no kind of file and no size waits for a person. A pull request from a fork does, so leave it open.

Use the commands on that page only if the review approved a change and the workflow could not merge it, as with a change to a workflow, or if the workflow could give no review. They merge only what a fresh reviewer has approved and what has passed every check. Merge in no other way.

Every review costs money. So keep the description short and true, mend everything that a review names in one push, and don't push for remarks that are not in the way.
