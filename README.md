# Agent memory

Memory for AI agents, with any vendor's model: what was decided, what was tried, what is true and what works. A project switches on only the parts that improve its work.

**[Start in a few minutes](docs/START.md)**, on Linux or Windows. It needs Python 3.11 or later, and no service, key or paid model. The guide also says how to take it out again.

Version 0.1 keeps decisions and the log of past runs, finds them again by key or by words, and checks an action against rules, over a command line, an MCP server or a Python library. It never calls a model. An easy start for any agent, remembering without being asked, facts that change over time, search by meaning and learned rules come later, in this order. Until 1.0 a minor version may change how it works, so pin the version that you use.

- How a project uses it, and what may go to which AI vendor: [docs/ADOPTION.md](docs/ADOPTION.md)
- The specification, as the project's owner wrote it: [docs/SPEC.md](docs/SPEC.md)
- The design, and which choices are still proposals: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- What others offer, and what memory costs: [docs/PRODUCT.md](docs/PRODUCT.md)
- The build order and how each version is judged: [docs/ROADMAP.md](docs/ROADMAP.md)
- How the code works, for whoever changes it: [openwiki/quickstart.md](openwiki/quickstart.md)
- The research and measurements behind the design: [docs/EVIDENCE.md](docs/EVIDENCE.md)

Its companion, [agent-cognition](https://github.com/Level5Factory/agent-cognition), runs an agent's live work. Each works without the other.

## Licence

Licensed under either of the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)) or the MIT licence ([LICENSE-MIT](LICENSE-MIT)), at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
