# Agent Work Accountability contributor guidance

- Keep every skill independent of a particular product repository, company, GitHub organization, agent client, and communication transport.
- Treat `skills/<name>/` as the complete portable artifact. Client-specific discovery paths and metadata are optional adapters; the core workflow must not call client APIs, require client hooks, or fork its behavior by client.
- Preserve one logical work model across GitHub storage profiles. Detect user-owned versus organization-owned repositories and available capabilities before choosing APIs.
- Keep epics and stories repository-bound by default. Model cross-repository contracts with separate work items and an explicit shared contract identity.
- Treat planning intent, execution attempts, acceptance verdicts, and releases as separate authorities. Claims, branches, pull requests, and process exits do not prove completion.
- Treat canonical planning files and Git as the authority for ADR content. ADR managers, indexes, memory stores, and orchestration tools are optional adapters; none may silently impose a lifecycle or bypass GitHub reconciliation after an ADR write.
- Make installation idempotent and non-destructive. Never replace an existing skill without an explicit installer option and a backup.
- Follow the portable [consumer-boundary verification policy](skills/github-work-accountability/execute/GUIDE.md#verification-policy), including reader walkthroughs for guidance-only changes, disposable internal diagnostics, failure attribution, and independently approved judging rules. Do not duplicate it with a separate testing convention.
- Keep local QA deterministic and credential-free. Drive the real commands against `tests/github_sim.py`, a faithful external GitHub simulator, and observe boards, columns, groups, issue links, receipts, and errors. Put checks requiring real GitHub inside the tool's own verified run.
- Deliver substantive planned changes through the canonical ADR, independent design review, source-bound tasks, release milestone, approved Ready state, execution, independent candidate acceptance, landing, publication, and verified release closure. Editing guidance or reporting green checks is not delivery.
- Run `./tests/run.sh` before publishing changes.
