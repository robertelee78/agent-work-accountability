# Agent Work Accountability

A portable skill pack for turning planning documents into GitHub epics and stories, maintaining a trustworthy delivery board, and reconciling requirements with implementation and evidence.

The portable artifact is the complete [`skills/github-work-accountability`](skills/github-work-accountability) directory in the open `SKILL.md` format. Its workflow is independent of any product repository, agent client, communication system, ADR manager, or GitHub owner type. It does not require client APIs, hooks, memory, or orchestration services.

ADRs are read directly from repository Git history. The pack supports byte-zero YAML frontmatter and declared Markdown metadata without imposing a global lifecycle. An ADR write from any tool triggers the same interlock: validate with repository-native rules, compare the exact source blob, and reconcile linked GitHub work before reporting the tracker as current.

Milestone scheduling uses GitHub's live assignment and stable repository milestone number, including after a rename. Release milestones remain titled as their release tags; recorded delivery evidence is independent of later scheduling changes.

After a repository rename, use its current `OWNER/REPO` in commands and retain every historical work key and evidence reference unchanged. awa authenticates the current repository and checks that GitHub resolves each historical name to the same immutable repository node ID. A reused old name, missing redirect, or inaccessible repository fails closed; restore access and the redirect rather than rekeying issues or evidence. See the [reconciliation procedure](skills/github-work-accountability/board/reconcile/GUIDE.md#repository-renames).

Inspect live scheduling without changing it with `awa milestone status --repo OWNER/REPO` (all open and closed milestones), or `awa milestone status "Release name" --repo OWNER/REPO` (one title or number). Use `--` before a title beginning with `-`; ambiguous numeric selectors are refused. The JSON counts and members come from the actual issue list, including epics and unmanaged issues but excluding pull requests. Stale managed Release and undelivered Delivery records are hints, not repairs; historical Delivered evidence is not a scheduling error. No manifests, bindings or Projects are required.

Move only open issues between existing milestones with `awa milestone move --from OLD --to NEW --open-only --reason "scope moved" --dry-run`, then repeat without `--dry-run` to apply. Selectors are titles or repository milestone numbers; the destination must be open. The move includes unmanaged issues and epics, excludes pull requests and closed issues, does not traverse descendants or rewrite historical delivery evidence, and posts a reason comment on each moved issue. The preview does not save the selection: apply selects again and saves it locally. Inspect the JSON receipt, including skipped and conflicted issues, and require `"verified": true`. Retry an interrupted apply with the same reason, the same local state, and selectors that still resolve to the original milestone numbers; new source members are not added.

Rename an existing milestone, open or closed, with `awa milestone rename "Old name" --title "New name" --reason "Planning terminology changed" --dry-run`, then repeat without `--dry-run`. A selector may instead be its repository number; ambiguous selectors and duplicate titles are refused. The reason appears in the receipt, not in GitHub metadata. The operation changes only the milestone title: it does not rewrite issues, proof, Projects, releases or tags. Release milestones still need to match their release tags for release workflows.

Require a verified apply receipt. After a lost response, retry the identical selector, title and reason using the same local state so the original milestone number is recovered even if its old title has been reused; a different live title is a conflict. GitHub has no atomic title compare-and-set, so another writer can still race between the last check and the PATCH.

## Install

The installer requires Bash 3.2 or newer, Git, `tar`, and `diff`. The skill's deterministic inspection and validation helpers require Python 3. GitHub mutations require an authenticated `gh` CLI, but installation itself does not.

The one-line installer places that same artifact in the standard discovery directories for Codex, Claude Code, OpenCode, and compatible Agent Skills clients:

```sh
curl -fsSL https://raw.githubusercontent.com/robertelee78/agent-work-accountability/main/install.sh | bash
```

Restart any running agent sessions so they refresh their skill catalogs. Re-run the same command to update the managed checkout and refresh the links. A successful install prints the source path, install mode, exact source revision and dirty qualification, and the skill-tree digest. Copy installs also carry `.work-accountability-install.json` inside the installed skill.

The installer also adds `awa` to `${WORK_ACCOUNTABILITY_BIN_DIR:-~/.local/bin}`. Future updates use the same command style as Vox and CTM:

```sh
awa update --check
awa update
awa version
awa doctor --user YOUR_GITHUB_LOGIN
awa status --json
awa project visibility ROOT_ISSUE public   # boards are private by default; previews first
awa release plan v0.3.1                     # one release milestone per release, titled as the tag
awa release close v0.3.1                    # after the GitHub Release is published
awa comment 12 --event verdict --actor reviewer-1 --body verdict.md   # evidence comment, read back before its URL is printed
```

`awa update` refuses a dirty checkout or unexpected branch, fast-forwards the configured source branch, and refreshes all four global client links and their short activation guidance. Its default output is one status line plus a restart reminder only when something changed; use `awa update --verbose` for Git and installer details. `awa status` uses one read-only GitHub REST search to detect whether the current repository already contains managed work; it does not spend the GraphQL Projects budget. Use `install.sh --no-cli` when only the portable skill files should be installed, `--no-guidance` to skip client-wide activation guidance, or `--bin-dir PATH` to choose another command directory. Use `awa update --no-guidance` or set `WORK_ACCOUNTABILITY_GUIDANCE=0` to preserve that preference during updates.

## Check GitHub readiness

For the most useful check, run `awa doctor` from the repository whose work the agents will maintain:

```sh
cd /path/to/repository
awa doctor
```

With no options, `awa doctor` uses the active GitHub account. Inside a GitHub repository it derives the Project owner from `origin` and verifies access to that owner's Projects. Outside a repository it checks the installation, account, token scope, and API budget without silently assuming that the account itself is the intended Project owner; pass `--owner OWNER` when an owner-specific check is wanted.

Use `--user LOGIN` to inspect a specific stored GitHub account without permanently changing the active account, and `--json` for automation:

```sh
awa doctor --user robertlee-ioactive
awa doctor --user robertlee-ioactive --owner IOMachines
awa doctor --json
```

Creating and maintaining Projects requires the write-capable `project` OAuth scope. `read:project` is insufficient. When the active account lacks it, `awa doctor` prints this repair:

```sh
gh auth refresh --hostname github.com --scopes project
```

When `--user LOGIN` names an inactive stored account, activate that account before refreshing because `gh auth refresh` operates on the active account:

```sh
gh auth switch --hostname github.com --user LOGIN
gh auth refresh --hostname github.com --scopes project
```

On a headless Linux host, `gh` may print an `xdg-open` failure after displaying a one-time code. Open <https://github.com/login/device> in any browser, enter that code, wait for `Authentication complete`, and run `awa doctor` again. The browser does not need to run on the host being authenticated.

An exported `GH_TOKEN` or `GITHUB_TOKEN` takes precedence over the stored active account unless `--user` selects a stored identity explicitly.

The named presets are path adapters only. They do not install different instructions or behavior for different clients. Select presets or install into any skills directory:

```sh
./install.sh --presets codex,claude
./install.sh --presets opencode
./install.sh --presets none --target-dir /path/to/any/skills-directory
```

The default installation links each skill into:

- `${AGENTS_SKILLS_DIR:-~/.agents/skills}`
- `${CODEX_HOME:-~/.codex}/skills`
- `${CLAUDE_CONFIG_DIR:-~/.claude}/skills`
- `${XDG_CONFIG_HOME:-~/.config}/opencode/skills`

All links point to one managed checkout, so installed clients cannot drift onto different copies. Use `--copy` when a target environment cannot follow symlinks. Re-running an unchanged copy install is idempotent; after the source changes, pass `--replace` so the previous copy is preserved as a backup. `--targets` remains as a compatibility alias for `--presets`.

An Agent Skills installer is not required. A client can load or copy `skills/github-work-accountability/` directly. The optional `agents/openai.yaml` file adds interface metadata for clients that understand it; the skill does not depend on that file.

Verify the loaded path, revision, digest, GitHub actor, CLI version, and current GraphQL budget with:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/github-work-accountability/scripts/reconcile_project.py" \
  --diagnose --user YOUR_GITHUB_LOGIN
```

A running Codex, Claude Code, or OpenCode session keeps the skill instructions it already loaded. Restart it after an update, then run `awa doctor --user YOUR_GITHUB_LOGIN` before live Project work.

## Update ownership and trust

The one-line installer clones a dedicated managed checkout under `${WORK_ACCOUNTABILITY_HOME:-~/.local/share/agent-work-accountability}` and records its exact Git remote and branch inside that clone's Git metadata. `awa update` operates only on this managed channel. It refuses source-development checkouts, a changed remote, a dirty managed checkout, a different branch, non-fast-forward history, and concurrent updates. Global skill and command links point to the managed checkout, so editing a separate development clone cannot break updates.

The managed channel fetches `main` from the recorded HTTPS GitHub repository. TLS, exact remote binding, and fast-forward-only history protect against transport tampering, local remote substitution, accidental downgrade, and local edits. This source channel does not yet carry an independent release signature, so compromise of the GitHub repository or owner account can still publish executable updater code. It is therefore weaker than CTM's pinned Ed25519 release channel; closing that gap requires signed immutable release bundles and a pinned verification key.

## Delivery model

Work moves left to right:

```text
Backlog → Designing → Ready → Executing → Acceptance → Release ready → Done
```

A story the decider rules out goes to **Won't do** from any phase: its issue is closed as not planned and leaves its release milestone.

`Blocked` is a Health value, not a delivery phase. Priority, ownership, attempts, attempt outcomes, and planning-source freshness remain separate facts.

Executing requires a durable attempt-start event with a unique attempt ID, actor, start time, and exact work key. Branches, commits, pull requests, claims, and file changes are observations; none can independently place a story in Executing.

The GitHub storage backend is capability-based:

- organization issue fields when available and authorized;
- Project-local fields for user-owned repositories or repository-local configuration; or
- mutually exclusive repository labels when Projects are unavailable.

The meanings and transition gates remain the same in every profile.

For substantive GitHub repository work, agents first use the read-only managed-work check. In an opted-in repository, they treat accountability updates as part of executing managed work. They discover the matching stable work key at session start, record story-specific attempt, blocker, candidate, verdict, and delivery facts as those events occur, and reconcile before handoff or completion without waiting for a separate tracking prompt. Ambiguous work remains unchanged until it can be bound to one story. The installer adds a short, sentinel-delimited activation rule to the global instruction file for each selected client so this check does not depend only on probabilistic skill routing.

For writable GitHub Projects, the bundled desired-state reconciler keeps **one Project per planning document or independently managed workstream**. A document is a tree: a root epic, optional section and subsection epics that mirror the document's outline, and stories, at most three levels below the root. Only leaf stories carry a Work phase; each epic shows its Health and Progress as rollups of the stories below it. The Project opens on a **Lifecycle** board showing every story in the document by phase, next to a **By section** table grouped by the document's sections. Before reporting success, the reconciler asks GitHub's own filter engine which cards each view shows and requires them to be exactly right.

Several agents can share one document board. Each run starts from `--draft`, which records what GitHub showed; a run that would undo someone else's newer update is refused with nothing written, and fields a run does not change keep their live values.

Documents tracked by 0.7.x as one Project per epic are merged with a documented, resumable migration: it snapshots the old boards, refuses to proceed if any old value disagrees with the manifest, verifies the new board, then closes (never deletes) the old ones with a note pointing to the new board. See [`board/reconcile`](skills/github-work-accountability/board/reconcile/GUIDE.md) for the manifest and commands, and [`board/migrate`](skills/github-work-accountability/board/migrate/GUIDE.md) for the migration procedure.

The skill is a progressive-disclosure tree: one entry [`SKILL.md`](skills/github-work-accountability/SKILL.md) that only routes, over nested `GUIDE.md` files the entry links and a session opens on demand. Each domain (`access`, `model`, `plan`, `board`, `execute`, `release`) teaches one surface, and each leaf teaches one operation with its exact commands, the meaning of every output and exit code, and the GitHub API beneath it. Only the entry file is a registered skill; the leaves are `GUIDE.md` so a recursive skill scanner cannot register them. Every instruction in the tree uses RFC 2119 key words.

## Included skills

- `github-work-accountability` — extract ADRs, PRDs, proposals, and design documents into source-bound GitHub work; maintain phase, health, priority, evidence, acceptance, release, and drift.

## Develop and verify

```sh
./tests/run.sh
```

The tests run the real commands the way an agent would and check what a person sees. The reconciler runs unchanged against `tests/github_sim.py`, a stateful stand-in for the GitHub REST and GraphQL calls it makes, put on `PATH` as `gh`. Scenarios assert which cards sit in which board column, how the section table groups, where issue links point, which old boards are closed, and what the command printed. They include merging a document's per-section boards, refusing conflicting or stale updates, and losing the response to every single write and rerunning. The other suites validate the skill structure, installation in arbitrary and known client directories, source binding for extractions, and repository-native ADR inspection. Nothing touches live GitHub or needs credentials; the reconciler's own board check is the live proof on first use.

Verification proves the approved outcome at the real consumer boundary—not a green suite alone. That includes CLI, UI, API, or public library flows, and reader walkthroughs for guidance-only changes; a walkthrough is not runtime proof of code. Permanent QA stays at that boundary, while internal checks are disposable diagnostics. Follow the portable [verification policy](skills/github-work-accountability/execute/GUIDE.md#verification-policy) for harness reuse, obsolete assertions, inconclusive failures, and candidate-bound independent acceptance. The same policy applies here, without a blanket migration of existing tests.

## Project layout

```text
skills/       Portable Agent Skills
scripts/      Pack validation utilities
tests/        User-level scenarios (github_sim.py stands in for GitHub)
install.sh    Portable installer with optional client path presets
```
