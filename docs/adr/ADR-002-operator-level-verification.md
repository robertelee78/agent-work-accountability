# ADR-002: Operator-level verification without test-suite bureaucracy

**Decision status:** Accepted
**Date:** 2026-12-02
**Updated:** 2026-12-02
**Target release:** v0.10.19

## Context

Agents can optimize for green internal tests while a user's actual workflow remains broken. Retained tests coupled to implementation details then obstruct legitimate product changes. The operator wants permanent QA harnesses that use a product as its consumer would, not mandatory unit tests or new process machinery.

The operator-approved PM Q&A selected operator-boundary verification, disposable lower-level diagnostics, opportunistic replacement of obsolete checks, and reuse before retaining new scenarios. The primary audience is repositories using the portable awa skill; this repository follows the same policy. The initial working-tree implementation and issue [#64](https://github.com/robertelee78/agent-work-accountability/issues/64) are drafts, not proof of completed design review, acceptance, integration, or publication.

The verification discussion [circulated by Addy Osmani](https://x.com/addyosmani/status/2122590683055993308) motivates outcome evidence and protected judgment. This decision does not adopt its commit-stamp machinery, automatic gate bypass after repeated blocks, or deletion of unexplained flaky tests.

## Decision

### 1. Consumer-boundary proof

- Permanent verification MUST exercise the interface the outcome's real consumer uses: for example a CLI, UI, API, documented public library interface, or published guidance. For guidance-only changes, a reader walkthrough applying the delivered text MUST serve as boundary proof, not runtime proof for any code. Eligibility MUST depend on the boundary and behavior exercised, not a framework's unit/integration/end-to-end label. In this policy, operator-level means consumer-boundary verification, not a particular agent client or the person authorizing work.
- A harness MAY use faithful local simulators for external services, but MUST NOT replace the product behavior being judged with mocks. A passing check MUST NOT support acceptance when the required operator flow is broken.
- Lower-level checks MAY be used as disposable diagnostics. Agents MUST NOT add them as permanent verification artifacts and MUST remove their temporary diagnostics after use.
- Agents MUST reuse an existing operator harness when it covers the outcome. A new retained scenario SHOULD protect a meaningful recurring flow or regression; direct operator evidence MAY suffice otherwise. A code change alone MUST NOT require a new test file or scenario.

### 2. Contract changes and failure attribution

- The approved product contract MUST take precedence over obsolete assertions. As affected behavior is touched, agents MAY update or remove conflicting checks without another permission request, provided they demonstrate the approved replacement outcome and report what changed and why. Agents MUST NOT preserve obsolete behavior for a green suite or launch an unrelated test purge.
- Agents MUST diagnose failures at the product boundary to distinguish product, harness, and environment defects. An unresolved failure MUST remain inconclusive and MUST be reported to the operator through existing blocker/health evidence and the final report when it cannot be resolved; it MUST NOT be reported as a pass or an established product defect.
- Agents MUST NOT skip a failing check, add arbitrary sleeps, retry an unchanged failure until green, or delete a check merely because it fails.

### 3. Lightweight, independent judgment

- Existing task Acceptance and Validation text MUST identify the consumer flow, what determines correctness, material failure or compatibility cases implied by the work, and expected evidence. Agents MUST NOT add speculative scope, exhaustive checklists, separate QA plans, or a generic tests-pass substitute for outcome proof.
- Candidate submissions MUST identify the exact immutable candidate, commands or scenarios exercised, observed results, and failed or not-run checks. Records MUST remain proportional and use the existing candidate marker comment with linked output where useful; the candidate evidence reference MUST remain the immutable result, not the comment. An inconclusive candidate MAY enter Acceptance for independent testing, but MUST NOT be presented as verified or accepted.
- Independent acceptance MUST judge the approved requirement and exact candidate. Governing review rules MUST come from a recorded trusted base/default-branch revision, not candidate changes. A candidate MUST NOT authorize its own changes to criteria or judging rules; those changes MUST receive separate approval from the appropriate authority. Legitimate check updates MUST be assessed against the approved contract, not prohibited categorically.
- Unresolved required verification MUST NOT support acceptance. A changed candidate MUST receive renewed evidence and an independent verdict for that candidate, rechecking affected criteria rather than automatically inheriting an old verdict.
- This change MUST NOT introduce new schema fields, lifecycle phases or gates, task headings, mandatory test counts, commit stamps, or approval stages. Existing independent design and acceptance authorities remain in force.

### 4. Portable guidance and repository adoption

- The implementation MUST centralize verification policy in `skills/github-work-accountability/execute/GUIDE.md`, connect planning extraction and issue-writing guidance to it, and apply it in candidate and verdict guidance. Existing extraction and project schemas MUST remain unchanged.
- The implementation MUST update repository contributor guidance and README to use the same policy. Existing checks MUST be migrated only opportunistically when affected behavior is touched, not through a blanket inventory cleanup.
- The implementation MUST preserve client, transport, product-repository, and GitHub-owner independence. Runtime command semantics and authorization boundaries MUST remain unchanged.

## Validation and delivery

- Design review MUST use a model other than the implementing model, resolve material findings, and remain distinct from operator approval and implementation acceptance.
- Validation MUST exercise the actual guidance on a broken CLI flow despite green helpers, a public-library check labeled unit, an obsolete assertion after an approved change, an unexplained harness failure, candidate-edited review rules, one-off direct proof without a new test file, and a guidance-only reader workflow. Model-driven walkthroughs MUST be identified as instruction checks, not runtime product proof.
- The pack validator, canonical ADR inspector, source-bound extraction validator, and repository release command `./tests/run.sh` MUST pass after the final applicable edits before publication. Independent acceptance MUST name the exact immutable candidate and observed evidence.
- The existing work identity for issue #64 MUST be retained and bound to this ADR's exact committed bytes. Tasks MUST be assigned to v0.10.19 and made Ready only after the decision and technical design are approved. Draft implementation work MUST NOT be represented as prior compliance with that sequence.
- Delivery MUST mean a published, non-draft, non-pre-release GitHub Release v0.10.19 containing the accepted landing commit, followed by verified awa release closure. Editing guidance, committing, a green process, or closing an issue alone MUST NOT establish delivery.

## Alternatives and consequences

Retaining mandatory lower-level tests is rejected because passing isolated units does not establish the product outcome and implementation-coupled assertions create maintenance work unrelated to product value. Banning test frameworks by name is also rejected: a check at a public library boundary can be useful even when its runner calls it a unit test.

The policy does not guarantee operator harnesses are infallible. Inconclusive failures remain visible, trusted review rules protect judgment, and independent reviewers assess proof against the approved contract. Faithful simulators keep local QA isolated; any real-service proof still needs the repository's normal authorization and evidence.

No historical test-suite rewrite, new executable gate, commit bypass, broad task split, or blanket requirement for a permanent scenario is authorized. For this documentation-sized change, one implementation story with one acceptance boundary is sufficient; design review and release checks are evidence for that story, not artificial extra deliverables.

## Review and approval

The operator accepted this decision, the single-story plan retaining #64, its dedicated private Project and task move, and publication of v0.10.19 after independent technical review by Claude Opus (anthropic/claude-opus-5-5). Opus found and re-reviewed the consumer-boundary amendment for guidance-only changes and approved the design for task decomposition. Its remaining implementation findings must be resolved in #64. This approval authorizes the judging-rule changes against the v0.10.18 base revision `fbe8fc9491e8f4febaaa74d91a6b662a0ffbb1c5`; it does not accept an implementation candidate or prove integration or delivery. The initial draft must still pass the approved execution, independent acceptance, and release process.
