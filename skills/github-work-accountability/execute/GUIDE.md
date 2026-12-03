---
name: execute
description: Domain for story events during execution. Open to choose a story, record design approval, start or end an attempt, submit a candidate, record a verdict or integration, record a blocker, rule a story out, or list a story's evidence.
---

# Execute: one event, one story

Every event in this domain MUST be recorded with the same three steps:

1. When the event needs a durable reference, the session MUST post a **marker comment** on the story's own
   issue (below).
2. The session MUST **draft** the document's manifest and change **only this story's** phase and evidence.
3. The session MUST **dry run**, read `planned_mutations`, then **apply**, and MUST require
   `"verified": true` ([board/reconcile](../board/reconcile/GUIDE.md)).

## Route

A session MUST open the leaf that the second column names for the event in the first column.

| The event is… | Open |
|---|---|
| Choosing what to start | [pick](pick/GUIDE.md) |
| Design selected or approved: Backlog → Designing → Ready | [approve](approve/GUIDE.md) |
| An attempt starts (Ready → Executing), is released, or another attempt holds the story | [attempt](attempt/GUIDE.md) |
| A candidate is submitted (Executing → Acceptance) | [candidate](candidate/GUIDE.md) |
| An acceptance verdict, or a candidate sent back | [verdict](verdict/GUIDE.md) |
| The accepted change landed (the story MUST carry evidence from Release ready) | [integration](integration/GUIDE.md) |
| A blocker or dependency appears or clears | [blocker](blocker/GUIDE.md) |
| The decider rules the story out | [wont-do](wont-do/GUIDE.md) |
| Checking what evidence a story already has | [evidence](evidence/GUIDE.md) |
| The release shipped (Release ready → Done) | [release/close](../release/close/GUIDE.md) |

## Rules for every event

- A session MUST advance only the exact story the event supports. A branch or pull request that touches
  several stories MUST change a story's phase only when the work or result is explicitly bound to that
  story. PR open, PR merged, file overlap, CI green, agent exit and claim ownership MUST NOT be treated as
  completion verdicts.
- A session MUST NOT edit `observed`, MUST NOT hand-type record lines, and MUST NOT run awa writers in
  parallel.
- Agents usually share one GitHub identity, so the `actor`, `author` and `implementer` strings in evidence
  are what distinguish them. Each MUST name the real agent or person, on one line.

## Verification policy

Verification proves the approved outcome, not compliance with a test suite. Operator-level means the
outcome's consumer boundary, not a particular agent client or the person authorizing work.

- A session MUST verify through the interface the outcome's real consumer uses, for example a CLI, UI,
  API, documented public library interface, or published guidance. For guidance-only changes, a reader
  walkthrough applying the delivered text MUST serve as boundary proof, not runtime proof of any code.
  A session MUST judge a check by the boundary and behavior exercised, not its test-type label.
  A passing check that leaves the required consumer flow broken MUST NOT count as acceptance.
- Permanent verification MUST exercise that consumer boundary. A harness MAY use faithful local
  simulators for external services, but MUST NOT mock away the product behavior being judged.
  Lower-level checks MAY be used as disposable diagnostics; a session MUST NOT add them as permanent
  verification artifacts and MUST remove its temporary diagnostics after use.
- A session MUST reuse an existing operator harness when it covers the outcome. It SHOULD retain a new
  scenario only when it protects a meaningful recurring flow or regression; direct operator evidence MAY
  suffice otherwise. A code change alone MUST NOT create an obligation to add a test file or scenario.
- The approved product contract MUST take precedence over obsolete assertions. As a session touches
  affected behavior, it MAY update or remove conflicting checks without separate permission, provided it
  demonstrates the approved replacement outcome and reports what changed and why. It MUST NOT preserve
  obsolete behavior just to make checks pass, or launch an unrelated test purge.
- A session MUST diagnose a failure at the product boundary to distinguish a product defect from a
  harness or environment defect. An unresolved failure MUST remain inconclusive. When it cannot be
  resolved, the session MUST report it to the operator through existing
  [blocker/health evidence](blocker/GUIDE.md) and the final report; it MUST NOT report either a pass or an
  established product defect without evidence.
  A session MUST NOT skip a failing check, add arbitrary sleeps, or retry an unchanged failure until
  green. Failure alone MUST NOT justify deleting a check.
- Evidence MUST identify the exact candidate, the commands or operator scenarios exercised, observed
  results, and verification gaps, including failed and not-run checks. A session MUST keep this record
  proportional to the work and use existing submission or verdict text and linked output; it MUST NOT
  require new task headings, schema fields, commit stamps, test counts, or approval stages.
  Unverified work MUST be described as unverified, not accepted.

## Marker comments

Every evidence comment a session posts MUST carry a marker as its first line:

```html
<!-- work-accountability:event key=WORK_KEY event=attempt-started|attempt-released|candidate|verdict|delivery|decision|design-approval actor=WHO time=RFC3339 -->
```

The session MUST post it with `awa comment`, which writes the marker, posts the text from a file, reads the
comment back from GitHub, and prints its URL only when the stored body is the one that was sent:

```sh
awa comment N --event verdict --actor reviewer-1 --body verdict.md [--repo OWNER/REPO] [--time RFC3339] [--json]
```

- `N` MUST be a managed issue; the command refuses any other. The marker's `key` is read from the issue;
  there is no option to type it.
- `--body` MUST name a file holding the comment text (`-` reads standard input). The session MUST NOT put a
  marker in the file and MUST NOT interpolate the text into a shell command.
- `--actor` MUST be one word naming the real agent or person (`impl-1`, `github:claude`).
- A rerun with the same issue, event, actor and text posts nothing and prints the existing comment's URL, so
  the session MUST rerun the same command after a lost response rather than post by hand.

The session MUST use the printed URL (`https://github.com/OWNER/REPO/issues/N#issuecomment-ID`) as the
evidence `ref`. An `issue_comment` reference MUST point to the exact story it advances.

| Exit | Output | Means | Required action |
|---|---|---|---|
| 0 | The comment URL on stdout; `awa: posted … read back and verified` on stderr | Posted (or already present) and read back intact. | The session MUST use the URL as the evidence `ref`. |
| 2 | `reconciliation failed: --body FILE holds only '@…', which looks like an unexpanded file placeholder …` | The file holds a path, not the text. Nothing was posted. | The session MUST pass the path to `--body` and keep the text in the file. |
| 2 | `reconciliation failed: #N is not managed by awa …` | The issue carries no work-accountability key. | The session MUST find the story's own issue ([plan/issues](../plan/issues/GUIDE.md)). |
| 2 | `reconciliation failed: posted comment URL on #N, but …` | GitHub stored something other than what was sent. | The session MUST report it and MUST NOT use the URL as evidence. |
| 75 | `temporary failure: …` | A retryable GitHub failure. | The session MUST rerun the same command; a comment that did land is found and nothing is posted twice. |

Reconcile reads every `issue_comment` reference back before it writes. On each story a manifest changes (a
phase move, an attempt release, or a handoff to another attempt), the referenced comment MUST exist, MUST sit
on that story's issue, MUST NOT be the literal text of an `@FILE` placeholder, and MUST carry an event marker
naming that story's key and the event the evidence records; an
event marker from before 0.10.11 that carries only an ID is accepted for history, and awa's own record
comments (release moves, reopenings, status) are not evidence. Otherwise reconcile refuses with
`evidence (nothing was written): #N evidence.verdict names URL, but …`, and the session MUST repost the
evidence with `awa comment` and use the new URL ([board/reconcile](../board/reconcile/GUIDE.md)). A story
the manifest leaves as the draft observed it is not re-read. Only a reference of the form
`https://HOST/OWNER/REPO/issues/N#issuecomment-ID` is a comment reference; a reference in any other form is
not read back.

## Dropping down a level

`awa comment` sends `{"body": …}` as the request body and then fetches the comment by id:

```sh
jq -n --rawfile b comment.md '{body: $b}' > comment.json
gh api repos/OWNER/REPO/issues/N/comments -X POST --input comment.json --jq .html_url
gh api repos/OWNER/REPO/issues/comments/ID --jq .body     # read it back before using the URL
```

A session that posts this way MUST read the comment back and confirm its first line is the marker before
using the URL. It MUST NOT pass the body as `-f body=@FILE`: `-f` is gh's raw string field, so it sends the
text `@FILE` itself, GitHub accepts that as a comment, and the URL looks right. Only `-F body=@FILE` or
`--input FILE` reads a file.
