#!/usr/bin/env python3
"""User-level scenarios for one GitHub Project per planning document.

Every test runs the real reconciler CLI against github_sim and checks what a
person or agent actually sees afterwards: which cards sit in which board
column, how the section table groups, where issue links point, which old
boards are closed, and what the command printed.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
import shutil
import subprocess
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import github_sim as sim  # noqa: E402
from scenario import PRIORITIES, REPO, ROOT, World, evidence, legacy_board, release_document, release_evidence, v3_manifest  # noqa: E402


KEY = f"{REPO}:PRD-001"
MARKER_TIME = "2026-10-20T10:00:00Z"


def marker(key: str, event: str, actor: str = "impl-1", time: str = MARKER_TIME) -> str:
    """The first line of an evidence comment, as `awa comment` writes it."""
    return f"<!-- work-accountability:event key={key} event={event} actor={actor} time={time} -->"


def prd_with_section_boards(world: World) -> dict[str, int]:
    """PRD-001 as the 0.7.3 skill left it: three section epics, no root, one board each."""
    state = world.state
    n: dict[str, int] = {}
    n["s1"] = sim.add_issue(state, REPO, "PRD-001 §3.1: Direct mode", work_key=f"{KEY}:S3.1")
    n["a"] = sim.add_issue(state, REPO, "Direct handshake", work_key=f"{KEY}:S3.1:handshake", parent=n["s1"])
    n["b"] = sim.add_issue(state, REPO, "Direct rekey", work_key=f"{KEY}:S3.1:rekey", parent=n["s1"])
    n["s2"] = sim.add_issue(state, REPO, "PRD-001 §3.2: Relay mode", work_key=f"{KEY}:S3.2")
    n["c"] = sim.add_issue(state, REPO, "Relay fallback", work_key=f"{KEY}:S3.2:fallback", parent=n["s2"],
                           labels=["phase/acceptance", "area/relay"])
    n["s3"] = sim.add_issue(state, REPO, "PRD-001 §3.3: Anchors", work_key=f"{KEY}:S3.3")
    n["d"] = sim.add_issue(state, REPO, "Anchor store", work_key=f"{KEY}:S3.3:store", parent=n["s3"])
    n["e"] = sim.add_issue(state, REPO, "Anchor quota removal", work_key=f"{KEY}:S3.3:quota", parent=n["s3"])
    quota = sim.issue(state, REPO, n["e"])
    quota["body"] = quota["body"].replace(
        "<!-- work-accountability:end -->", "Blocked reason: waiting on the vendor's quota decision\n<!-- work-accountability:end -->"
    )
    n["other"] = sim.add_issue(state, REPO, "ADR-9 unrelated epic", work_key=f"{REPO}:ADR-9")
    boards = {
        "s1": legacy_board(world, "vox — §3.1", n["s1"], f"{KEY}:S3.1", {
            n["a"]: {"Work phase": "Ready", "Health": "On track", "Source freshness": "Current", "Priority": "High", "Rank": 1},
            n["b"]: {"Work phase": "Executing", "Health": "At risk", "Source freshness": "Current", "Priority": "High", "Rank": 2},
        }),
        "s2": legacy_board(world, "vox — §3.2", n["s2"], f"{KEY}:S3.2", {
            n["c"]: {"Work phase": "Acceptance", "Health": "On track", "Source freshness": "Current", "Priority": "Medium", "Rank": 1},
        }),
        "s3": legacy_board(world, "vox — §3.3", n["s3"], f"{KEY}:S3.3", {
            n["d"]: {"Work phase": "Done", "Health": "On track", "Source freshness": "Current", "Priority": "Low", "Rank": 1},
            n["e"]: {"Work phase": "Ready", "Health": "Blocked", "Source freshness": "Current", "Priority": "Low", "Rank": 2},
        }),
    }
    for name, board in boards.items():
        n[f"board_{name}"] = board["number"]
    world.bases = []  # type: ignore[attr-defined]
    for section, stories in (
        ("s1", {n["a"]: (f"{KEY}:S3.1:handshake", "Ready"), n["b"]: (f"{KEY}:S3.1:rekey", "Executing")}),
        ("s2", {n["c"]: (f"{KEY}:S3.2:fallback", "Acceptance")}),
        ("s3", {n["d"]: (f"{KEY}:S3.3:store", "Done"), n["e"]: (f"{KEY}:S3.3:quota", "Ready")}),
    ):
        key = {"s1": f"{KEY}:S3.1", "s2": f"{KEY}:S3.2", "s3": f"{KEY}:S3.3"}[section]
        path = world.write_manifest(v3_manifest(key, n[section], stories), f"v3-{section}.json")
        world.bases.append(str(path))  # type: ignore[attr-defined]
    world.save()
    return n


def create_root(world: World) -> int:
    """What the vox agent does first: create the PRD-001 root epic issue."""
    number = sim.add_issue(world.state, REPO, "PRD-001: Legitimate transport modes", work_key=KEY)
    world.save()
    return number


def base_args(world: World) -> list[str]:
    args: list[str] = []
    for path in world.bases:  # type: ignore[attr-defined]
        args += ["--base", path]
    return args


def migrate(world: World, n: dict[str, int]) -> tuple[dict, dict]:
    root = create_root(world)
    n["root"] = root
    draft = world.draft(root, "--include", f"{n['s1']},{n['s2']},{n['s3']}", *base_args(world))
    receipt = world.apply(draft, "--attach-parents")
    return draft, receipt


class PrdMigrationTest(unittest.TestCase):
    """The vox PRD-001 case: merge per-section boards into one document board."""

    def setUp(self) -> None:
        self.world = World()
        self.n = prd_with_section_boards(self.world)

    def tearDown(self) -> None:
        self.world.close()

    def test_one_board_shows_every_story_by_phase_and_old_boards_close(self) -> None:
        world, n = self.world, self.n
        draft, receipt = migrate(world, n)
        self.assertTrue(receipt["verified"], receipt)
        self.assertEqual(sorted(draft["supersedes"]), sorted([n["board_s1"], n["board_s2"], n["board_s3"]]))

        board = receipt["project_number"]
        # A person opening the new board sees every story in its phase column, and no epics.
        self.assertEqual(
            world.board(board, "Lifecycle"),
            {
                "Ready": [n["a"], n["e"]],
                "Executing": [n["b"]],
                "Acceptance": [n["c"]],
                "Done": [n["d"]],
            },
        )
        # The section table lists every story under its section, signed in or out,
        # and each group header carries the section's progress.
        groups = world.board(board, "By section")
        self.assertEqual(groups["§3.1: Direct mode"], [n["a"], n["b"]])
        self.assertEqual(groups["§3.2: Relay mode"], [n["c"]])
        self.assertEqual(groups["§3.3: Anchors"], [n["d"], n["e"]])
        headers = {o["name"]: o["description"] for o in sim.field_by_name(world.project(board), "Section")["options"]}
        self.assertTrue(headers["§3.3: Anchors"].startswith("1/2 Done · 1 blocked · section managed by github-work-accountability"))
        self.assertNotIn("PRD-001 (general)", groups, "the root epic never swallows the table")
        self.assertEqual(world.value(board, n["s3"], "Progress"), "1/2 Done · 1 blocked")
        self.assertEqual(world.value(board, n["s3"], "Health"), "Blocked")
        self.assertEqual(world.value(board, n["root"], "Progress"), "1/5 Done · 1 blocked · 1 at risk")
        # Lifecycle is the first tab; GitHub's empty starter table is gone.
        views = [v["name"] for v in world.project(board)["views"]]
        self.assertEqual(views, ["Lifecycle", "By section", "By release"])

        # The sections now sit under the root on GitHub.
        for section in ("s1", "s2", "s3"):
            self.assertEqual(world.issue(n[section])["parent"], n["root"])
        # Every issue links to the new board; human prose and unrelated labels survive.
        for key in ("root", "s1", "a", "b", "s2", "c", "s3", "d", "e"):
            self.assertIn(f"Project: {receipt['lifecycle_url']}", world.issue(n[key])["body"])
        self.assertIn("Human description of Relay fallback.", world.issue(n["c"])["body"])
        self.assertEqual(world.issue(n["c"])["labels"], ["area/relay"])

        # Old boards are closed, not deleted, and say where the work went.
        for section in ("s1", "s2", "s3"):
            old = world.project(n[f"board_{section}"])
            self.assertTrue(old["closed"])
            self.assertIn(f"Superseded by {receipt['project_url']}", old["readme"])
            self.assertTrue(old["items"], "old board items must be untouched")
        self.assertEqual(len(receipt["snapshots"]), 3)
        for snapshot in receipt["snapshots"]:
            self.assertTrue(Path(snapshot["path"]).exists())

        # Running the same manifest again changes nothing, and a dry run says so.
        again = world.apply(draft, "--attach-parents")
        self.assertTrue(again["verified"])
        self.assertEqual(again["applied_mutations"], [])
        dry = world.reconcile("--manifest", str(world.write_manifest(draft)))
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], [])

    def test_reconcile_preserves_closed_project_with_and_without_metadata_changes(self) -> None:
        world, n = self.world, self.n
        draft, receipt = migrate(world, n)
        number = receipt["project_number"]
        title = world.project(number)["title"]
        columns = copy.deepcopy(world.board(number))
        for change_title in (False, True):
            with self.subTest(change_title=change_title):
                project = world.project(number)
                project["closed"] = True
                if change_title:
                    project["title"] = "Outdated project title"
                world.save()
                preview = world.reconcile("--manifest", str(world.write_manifest(draft)))
                self.assertEqual(preview.returncode, 0, preview.stderr)
                planned = json.loads(preview.stdout)["planned_mutations"]
                self.assertEqual(bool(planned), change_title, planned)
                result = world.apply(draft)
                self.assertTrue(result["verified"], result)
                self.assertTrue(world.project(number)["closed"])
                self.assertEqual(world.project(number)["title"], title)
                self.assertEqual(world.board(number), columns)


    def test_disagreeing_old_board_stops_before_any_write(self) -> None:
        world, n = self.world, self.n
        root = create_root(world)
        draft = world.draft(root, "--include", f"{n['s1']},{n['s2']},{n['s3']}", *base_args(world))
        story = next(i for i in draft["items"] if i["number"] == n["c"])
        story["work_phase"] = "Executing"  # the old board says Acceptance
        story["evidence"]["attempt"]["state"] = "active"
        del story["evidence"]["candidate"]
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(draft)), "--apply", "--attach-parents")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"Project #{n['board_s2']} #{n['c']} Work phase: old board shows 'Acceptance', manifest wants 'Executing'", result.stderr)
        self.assertIn("nothing was written", result.stderr)
        self.assertEqual(world.mutations(), before)
        self.assertFalse(any(world.project(n[f"board_{s}"])["closed"] for s in ("s1", "s2", "s3")))
        self.assertIsNone(world.issue(n["s1"])["parent"])

    def test_acknowledged_change_moves_the_story_on_the_new_board(self) -> None:
        world, n = self.world, self.n
        root = create_root(world)
        draft = world.draft(root, "--include", f"{n['s1']},{n['s2']},{n['s3']}", *base_args(world))
        story = next(i for i in draft["items"] if i["number"] == n["b"])
        story["work_phase"] = "Ready"  # the recorded attempt was abandoned
        story["evidence"] = {"design_approval": story["evidence"]["design_approval"]}
        draft["acknowledged_changes"] = [{
            "project": n["board_s1"], "number": n["b"], "field": "Work phase",
            "from": "Executing", "to": "Ready", "reason": "attempt abandoned; no durable attempt event",
        }]
        receipt = world.apply(draft, "--attach-parents")
        self.assertEqual(world.board(receipt["project_number"])["Ready"], [n["a"], n["b"], n["e"]])

    def test_a_crash_after_any_write_resumes_to_the_same_board(self) -> None:
        baseline_world = World()
        try:
            baseline_n = prd_with_section_boards(baseline_world)
            _draft, receipt = migrate(baseline_world, baseline_n)
            expected = {
                "lifecycle": baseline_world.board(receipt["project_number"], "Lifecycle"),
                "section": baseline_world.board(receipt["project_number"], "By section"),
            }
            total = baseline_world.state["write_calls"]
        finally:
            baseline_world.close()

        def crash_then_resume(crash_at: int) -> tuple[int, str | None]:
            world = World()
            try:
                n = prd_with_section_boards(world)
                root = create_root(world)
                draft = world.draft(root, "--include", f"{n['s1']},{n['s2']},{n['s3']}", *base_args(world))
                world.state["write_calls"] = 0
                world.state["crash_at"] = crash_at
                path = world.write_manifest(draft)
                first = world.reconcile("--manifest", str(path), "--apply", "--attach-parents")
                if first.returncode == 0:
                    return crash_at, "the injected crash did not surface as a failure"
                second = world.reconcile("--manifest", str(path), "--apply", "--attach-parents")
                if second.returncode != 0:
                    return crash_at, second.stderr
                project = json.loads(second.stdout)["project_number"]
                seen = {"lifecycle": world.board(project, "Lifecycle"), "section": world.board(project, "By section")}
                if seen != expected:
                    return crash_at, f"board differs: {seen}"
                open_boards = [p["number"] for p in world.state["projects"] if not p["closed"]]
                if open_boards != [project]:
                    return crash_at, f"open boards after resume: {open_boards}"
                return crash_at, None
            finally:
                world.close()

        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            results = list(pool.map(crash_then_resume, range(1, total + 1)))
        failures = [f"write {n}: {problem}" for n, problem in results if problem]
        self.assertEqual(failures, [], "\n".join(failures))

    def test_old_board_edited_mid_migration_keeps_old_boards_open(self) -> None:
        world, n = self.world, self.n
        root = create_root(world)
        draft = world.draft(root, "--include", f"{n['s1']},{n['s2']},{n['s3']}", *base_args(world))
        world.state["write_calls"] = 0
        world.state["crash_at"] = 1  # interrupted right after the first write
        path = world.write_manifest(draft)
        self.assertNotEqual(world.reconcile("--manifest", str(path), "--apply", "--attach-parents").returncode, 0)
        board = world.project(n["board_s1"])  # someone reorders the old board meanwhile
        item = next(i for i in board["items"] if i["number"] == n["a"])
        sim.set_value(board, item, "Rank", 9)
        result = world.reconcile("--manifest", str(path), "--apply", "--attach-parents")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"old boards changed after they were checked: Project #{n['board_s1']} #{n['a']}", result.stderr)
        self.assertFalse(any(world.project(n[f"board_{s}"])["closed"] for s in ("s1", "s2", "s3")))

    def test_stale_agent_board_for_a_section_is_caught(self) -> None:
        world, n = self.world, self.n
        _draft, receipt = migrate(world, n)
        # A session still running 0.7.3 makes a new per-section board.
        stray = legacy_board(world, "vox — §3.1 again", n["s1"], f"{KEY}:S3.1", {})
        world.save()
        again = world.draft(n["root"])
        result = world.reconcile("--manifest", str(world.write_manifest(again)), "--apply")
        self.assertEqual(result.returncode, 0, result.stderr)  # the draft lists it in supersedes
        self.assertIn(stray["number"], again["supersedes"])
        self.assertTrue(world.project(stray["number"])["closed"])
        # Without listing it, the run refuses and names the stray board.
        stray2 = legacy_board(world, "vox — §3.2 again", n["s2"], f"{KEY}:S3.2", {})
        world.save()
        again["supersedes"] = []
        result = world.reconcile("--manifest", str(world.write_manifest(again)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{stray2['number']} ({KEY}:S3.2)", result.stderr)
        self.assertEqual(receipt["project_number"], json.loads(world.reconcile(
            "--manifest", str(world.write_manifest(world.draft(n["root"]))), "--apply").stdout)["project_number"])

    def test_a_section_cannot_get_its_own_board_again(self) -> None:
        world, n = self.world, self.n
        migrate(world, n)
        section_manifest = {
            "schema": "github-work-accountability/project-v4",
            "repository": REPO,
            "scope": {"root_number": n["s1"], "root_work_key": f"{KEY}:S3.1"},
            "project": {"owner": "acme", "priority_options": PRIORITIES},
            "observed": {str(n["s1"]): {}, str(n["a"]): {}, str(n["b"]): {}},
            "items": [
                {"number": n["s1"], "work_key": f"{KEY}:S3.1", "kind": "epic"},
                {"number": n["a"], "work_key": f"{KEY}:S3.1:handshake", "parent": f"{KEY}:S3.1", "work_phase": "Backlog"},
                {"number": n["b"], "work_key": f"{KEY}:S3.1:rekey", "parent": f"{KEY}:S3.1", "work_phase": "Backlog"},
            ],
        }
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(section_manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['s1']} belongs to managed epic #{n['root']}", result.stderr)
        self.assertEqual(world.mutations(), before)


class TwoAgentsTest(unittest.TestCase):
    """The lost-update guard, seen from two agents sharing one document board."""

    def setUp(self) -> None:
        self.world = World()
        self.n = prd_with_section_boards(self.world)
        _draft, self.receipt = migrate(self.world, self.n)
        self.board = self.receipt["project_number"]

    def tearDown(self) -> None:
        self.world.close()

    def test_older_manifest_cannot_undo_newer_progress(self) -> None:
        world, n = self.world, self.n
        agent_a = world.draft(n["root"], *base_args(world))
        agent_b = world.draft(n["root"], *base_args(world))
        # Agent B starts story a.
        story = next(i for i in agent_b["items"] if i["number"] == n["a"])
        story["work_phase"] = "Executing"
        story["health"] = "At risk"
        story["evidence"] = evidence(story["work_key"], "Executing", attempt="attempt-b-1")
        world.apply(agent_b)
        self.assertIn(n["a"], world.board(self.board)["Executing"])
        # Agent A, working from its older read, marks story e as no longer blocked.
        story = next(i for i in agent_a["items"] if i["number"] == n["e"])
        story["health"] = "On track"
        receipt = world.apply(agent_a)
        self.assertIn(n["a"], world.board(self.board)["Executing"], "A must not move a back to Ready")
        self.assertEqual(world.value(self.board, n["e"], "Health"), "On track")
        self.assertTrue(any(f"#{n['a']} Work phase stays 'Executing'" in note for note in receipt["kept_live_values"]))
        # The section header counts the kept values, exactly like the section epic's Progress.
        parent = next(i for i in agent_a["items"] if i["number"] == n["a"])["parent"]
        epic = next(i for i in agent_a["items"] if i["work_key"] == parent)
        header = next(o["description"] for o in sim.field_by_name(world.project(self.board), "Section")["options"]
                      if o["name"] == epic["section_label"])
        self.assertIn("2 at risk", world.value(self.board, epic["number"], "Progress"))
        self.assertTrue(header.startswith(world.value(self.board, epic["number"], "Progress") + " · "), header)
        # Agent A now tries to change story a itself from its stale read: refused, nothing written.
        story = next(i for i in agent_a["items"] if i["number"] == n["a"])
        story["priority"] = "Low"
        story["work_phase"] = "Designing"
        story["evidence"] = {}
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(agent_a)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['a']} Work phase: you read 'Ready', GitHub now shows 'Executing', you want 'Designing'", result.stderr)
        self.assertIn("Re-run --draft", result.stderr)
        self.assertEqual(world.mutations(), before)

    def test_people_keep_their_own_views_and_renamed_sections_keep_their_cards(self) -> None:
        world, n = self.world, self.n
        board = world.project(self.board)
        sim.add_view(world.state, board, "My triage", "TABLE_LAYOUT")
        world.save()
        manifest = world.draft(n["root"], *base_args(world))
        section = next(i for i in manifest["items"] if i["number"] == n["s2"])
        section["section_label"] = "§3.2: Relay and fallback"
        world.apply(manifest)
        self.assertEqual([v["name"] for v in world.project(self.board)["views"]], ["Lifecycle", "By section", "By release", "My triage"])
        groups = world.board(self.board, "By section")
        self.assertEqual(groups["§3.2: Relay and fallback"], [n["c"]])
        self.assertNotIn("§3.2: Relay mode", groups)


class NewDocumentTest(unittest.TestCase):
    """A planning document tracked from scratch, with a subsection and a general story."""

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        n = self.n = {}
        n["root"] = sim.add_issue(state, REPO, "ADR-12: Release hardening", work_key=f"{REPO}:ADR-12")
        n["general"] = sim.add_issue(state, REPO, "Write the threat model", work_key=f"{REPO}:ADR-12:threats", parent=n["root"])
        n["sec"] = sim.add_issue(state, REPO, "ADR-12 §2: Signing", work_key=f"{REPO}:ADR-12:S2", parent=n["root"])
        n["sub"] = sim.add_issue(state, REPO, "§2.1 Key custody", work_key=f"{REPO}:ADR-12:S2.1", parent=n["sec"])
        n["deep"] = sim.add_issue(state, REPO, "Rotate keys", work_key=f"{REPO}:ADR-12:S2.1:rotate", parent=n["sub"])
        n["sign"] = sim.add_issue(state, REPO, "Sign releases", work_key=f"{REPO}:ADR-12:S2:sign", parent=n["sec"])
        n["drafted"] = sim.add_issue(state, REPO, "Unmanaged note", work_key=None)
        world.save()

    def tearDown(self) -> None:
        self.world.close()

    def test_dry_run_writes_nothing_then_apply_builds_the_board(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        before = world.mutations()
        dry = world.reconcile("--manifest", str(world.write_manifest(manifest)))
        self.assertEqual(dry.returncode, 0, dry.stderr)
        plan = json.loads(dry.stdout)
        self.assertIn("create document Project linked to repository", plan["planned_mutations"])
        self.assertEqual(world.mutations(), before)
        self.assertEqual(world.state["projects"], [])

        for item in manifest["items"]:
            if item["number"] == n["deep"]:
                item["work_phase"] = "Ready"
                item["evidence"] = evidence(item["work_key"], "Ready")
        receipt = world.apply(manifest)
        board = receipt["project_number"]
        self.assertEqual(world.board(board), {"Backlog": [n["general"], n["sign"]], "Ready": [n["deep"]]})
        groups = world.board(board, "By section")
        self.assertEqual(groups["ADR-12 (general)"], [n["general"]])
        self.assertEqual(groups["§2: Signing"], [n["deep"], n["sign"]])
        self.assertEqual(world.value(board, n["sub"], "Progress"), "0/1 Done")
        self.assertEqual(world.value(board, n["root"], "Progress"), "0/3 Done")

    def test_a_dry_run_after_apply_previews_nothing_until_something_drifts(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        receipt = world.apply(manifest)
        self.assertTrue(receipt["verified"])

        def preview() -> list[str]:
            result = world.reconcile("--manifest", str(world.write_manifest(manifest)))
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["planned_mutations"]

        before = world.mutations()
        self.assertEqual(preview(), [])
        # Someone breaks one issue's Lifecycle link.
        record = world.issue(n["sign"])
        record["body"] = record["body"].replace(receipt["lifecycle_url"], receipt["project_url"] + "/views/99")
        world.save()
        self.assertEqual(preview(), [f"bind issue #{n['sign']} to Project fields"])
        self.assertEqual(world.mutations(), before, "a dry run never writes")
        again = world.apply(manifest)
        self.assertTrue(again["verified"])
        self.assertEqual(again["applied_mutations"], [f"bind issue #{n['sign']} to Project fields"])
        self.assertIn(f"Project: {receipt['lifecycle_url']}", world.issue(n["sign"])["body"])
        self.assertEqual(preview(), [])

    def test_a_person_adding_an_unmanaged_card_does_not_break_the_board(self) -> None:
        world, n = self.world, self.n
        receipt = world.apply(world.draft(n["root"]))
        board = world.project(receipt["project_number"])
        sim.add_item(world.state, board, REPO, n["drafted"])
        board["items"].append({"id": "PVTI_draft", "draft": "Call the lawyer", "repository": None, "number": None, "archived": False, "values": {}})
        world.save()
        again = world.apply(world.draft(n["root"]))
        self.assertTrue(again["verified"])
        self.assertIn("DraftIssue Call the lawyer", again["unmanaged_items"])

    def test_tree_deeper_than_three_levels_is_refused(self) -> None:
        world, n = self.world, self.n
        n["too_deep"] = sim.add_issue(world.state, REPO, "Too deep", work_key=f"{REPO}:ADR-12:S2.1:rotate:x", parent=n["deep"])
        world.save()
        manifest = world.draft(n["root"])
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['too_deep']} sits 4 levels below the root", result.stderr)

    def test_manifest_must_match_the_github_tree(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        item = next(i for i in manifest["items"] if i["number"] == n["sign"])
        item["parent"] = f"{REPO}:ADR-12:S2.1"
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['sign']} is under #{n['sec']} on GitHub, manifest says #{n['sub']}", result.stderr)
        manifest = world.draft(n["root"])
        manifest["items"] = [i for i in manifest["items"] if i["number"] != n["sign"]]
        del manifest["observed"][str(n["sign"])]
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"omits native sub-issues of its epics: #{n['sign']} (under #{n['sec']})", result.stderr)

    def test_low_budget_stops_before_writing(self) -> None:
        world, n = self.world, self.n
        world.state["rate"]["graphql"] = 60
        result = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))), "--apply")
        self.assertEqual(result.returncode, 75)
        self.assertIn("rerun after reset", result.stderr)
        self.assertEqual(world.state["projects"], [])


class LegacyEpicBoardTest(unittest.TestCase):
    """An ADR tracked by 0.7.3 as one epic with direct stories upgrades in place."""

    def test_upgrade_keeps_values_and_replaces_the_lifecycle_filter(self) -> None:
        world = World()
        try:
            state = world.state
            root = sim.add_issue(state, REPO, "ADR-59: Sync", work_key=f"{REPO}:ADR-59")
            one = sim.add_issue(state, REPO, "Sync engine", work_key=f"{REPO}:ADR-59:engine", parent=root)
            two = sim.add_issue(state, REPO, "Sync UI", work_key=f"{REPO}:ADR-59:ui", parent=root)
            old = legacy_board(world, "vox — ADR-59", root, f"{REPO}:ADR-59", {
                one: {"Work phase": "Executing", "Health": "On track", "Source freshness": "Current", "Priority": "High", "Rank": 1},
                two: {"Work phase": "Backlog", "Health": "On track", "Source freshness": "Current", "Priority": "Low", "Rank": 2},
            })
            base = world.write_manifest(v3_manifest(f"{REPO}:ADR-59", root, {
                one: (f"{REPO}:ADR-59:engine", "Executing"), two: (f"{REPO}:ADR-59:ui", "Backlog")}), "v3.json")
            world.save()
            stale = world.reconcile("--manifest", str(base), "--apply")
            self.assertEqual(stale.returncode, 2)
            self.assertIn("is no longer accepted; regenerate it as 'github-work-accountability/project-v4' with --draft", stale.stderr)

            manifest = world.draft(root, "--base", str(base))
            self.assertEqual(manifest["supersedes"], [])
            receipt = world.apply(manifest)
            self.assertEqual(receipt["project_number"], old["number"])
            self.assertEqual(world.board(old["number"]), {"Executing": [one], "Backlog": [two]})
            names = [v["name"] for v in world.project(old["number"])["views"]]
            self.assertEqual(names, ["Lifecycle", "By section", "By release"])
            lifecycle = next(v for v in world.project(old["number"])["views"] if v["name"] == "Lifecycle")
            self.assertEqual(lifecycle["filter"], "has:work-phase")
            self.assertIn(f"Project: {receipt['lifecycle_url']}", world.issue(one)["body"])
            self.assertTrue(any("outdated filter 'parent-issue:" in note for note in receipt["notes"]))
        finally:
            world.close()


def legacy_adr(world: World) -> tuple[int, int, int, dict]:
    """An ADR board as 0.7.3 left it: its only view is the direct-child Lifecycle board."""
    state = world.state
    root = sim.add_issue(state, REPO, "ADR-59: Sync", work_key=f"{REPO}:ADR-59")
    one = sim.add_issue(state, REPO, "Sync engine", work_key=f"{REPO}:ADR-59:engine", parent=root)
    two = sim.add_issue(state, REPO, "Sync UI", work_key=f"{REPO}:ADR-59:ui", parent=root)
    old = legacy_board(world, "vox — ADR-59", root, f"{REPO}:ADR-59", {
        one: {"Work phase": "Executing", "Health": "On track", "Source freshness": "Current", "Priority": "High", "Rank": 1},
        two: {"Work phase": "Backlog", "Health": "On track", "Source freshness": "Current", "Priority": "Low", "Rank": 2},
    })
    base = world.write_manifest(v3_manifest(f"{REPO}:ADR-59", root, {
        one: (f"{REPO}:ADR-59:engine", "Executing"), two: (f"{REPO}:ADR-59:ui", "Backlog")}), "v3.json")
    world.save()
    return root, one, two, {"project": old, "base": str(base)}


class LegacyUpgradeTest(unittest.TestCase):
    """Upgrading a board whose only view is the old Lifecycle (GitHub keeps at least one view)."""

    def test_the_upgrade_survives_a_crash_after_any_write(self) -> None:
        baseline = World()
        try:
            root, one, two, legacy = legacy_adr(baseline)
            baseline.apply(baseline.draft(root, "--base", legacy["base"]))
            total = baseline.state["write_calls"]
        finally:
            baseline.close()

        def crash_then_resume(crash_at: int) -> str | None:
            world = World()
            try:
                root, one, two, legacy = legacy_adr(world)
                path = world.write_manifest(world.draft(root, "--base", legacy["base"]))
                world.state["write_calls"] = 0
                world.state["crash_at"] = crash_at
                if world.reconcile("--manifest", str(path), "--apply").returncode == 0:
                    return f"write {crash_at}: the injected crash did not surface"
                second = world.reconcile("--manifest", str(path), "--apply")
                if second.returncode != 0:
                    return f"write {crash_at}: {second.stderr}"
                number = legacy["project"]["number"]
                names = [v["name"] for v in world.project(number)["views"]]
                if names != ["Lifecycle", "By section", "By release"]:
                    return f"write {crash_at}: views {names}"
                if world.board(number) != {"Executing": [one], "Backlog": [two]}:
                    return f"write {crash_at}: board {world.board(number)}"
                return None
            finally:
                world.close()

        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            failures = [problem for problem in pool.map(crash_then_resume, range(1, total + 1)) if problem]
        self.assertEqual(failures, [], "\n".join(failures))

    def test_a_board_left_by_0_8_1_gets_a_filter_the_web_page_accepts(self) -> None:
        world = World()
        try:
            root, one, two, legacy = legacy_adr(world)
            world.apply(world.draft(root, "--base", legacy["base"]))
            number = legacy["project"]["number"]
            # 0.8.0-0.8.1 wrote a quoted filter the web page rejects (blank page in Safari).
            lifecycle = next(v for v in world.project(number)["views"] if v["name"] == "Lifecycle")
            lifecycle["filter"] = 'has:"Work phase"'
            world.save()
            with self.assertRaises(sim.WebFilterRejected):
                world.board(number)
            receipt = world.apply(world.draft(root, "--base", legacy["base"]))
            self.assertTrue(any("outdated filter 'has:\"Work phase\"'" in note for note in receipt["notes"]))
            self.assertEqual(world.board(number), {"Executing": [one], "Backlog": [two]})
            views = world.project(number)["views"]
            self.assertEqual([v["name"] for v in views], ["Lifecycle", "By section", "By release"])
            self.assertEqual(views[0]["filter"], "has:work-phase")
            self.assertIn(f"Project: {receipt['lifecycle_url']}", world.issue(one)["body"])
        finally:
            world.close()

    def test_a_guard_view_someone_added_is_left_alone(self) -> None:
        world = World()
        try:
            root, one, two, legacy = legacy_adr(world)
            project = world.project(legacy["project"]["number"])
            sim.add_view(world.state, project, "Temporary guard", "TABLE_LAYOUT")
            world.save()
            receipt = world.apply(world.draft(root, "--base", legacy["base"]))
            self.assertTrue(receipt["verified"])
            names = [v["name"] for v in world.project(legacy["project"]["number"])["views"]]
            self.assertEqual(names, ["Temporary guard", "Lifecycle", "By section", "By release"])
            again = world.apply(world.draft(root, "--base", legacy["base"]))
            self.assertEqual(again["applied_mutations"], [])
        finally:
            world.close()


class EvidenceGateTest(unittest.TestCase):
    """Progress without required evidence is refused without GitHub mutations."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.root = sim.add_issue(state, REPO, "ADR-1: Widget", work_key=f"{REPO}:ADR-1")
        self.one = sim.add_issue(state, REPO, "One", work_key=f"{REPO}:ADR-1:one", parent=self.root)
        self.two = sim.add_issue(state, REPO, "Two", work_key=f"{REPO}:ADR-1:two", parent=self.root)
        self.world.save()
        self.manifest = self.world.draft(self.root)

    def tearDown(self) -> None:
        self.world.close()

    def story(self, manifest: dict, number: int) -> dict:
        return next(i for i in manifest["items"] if i["number"] == number)

    def refused(self, manifest: dict, message: str) -> None:
        mutations = self.world.mutations()
        result = self.world.reconcile("--manifest", str(self.world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(self.world.mutations(), mutations, "a rejected claim must not mutate GitHub")

    def test_progress_claims_need_their_evidence(self) -> None:
        m = copy.deepcopy(self.manifest)
        self.story(m, self.one)["work_phase"] = "Executing"
        self.story(m, self.one)["evidence"] = evidence(f"{REPO}:ADR-1:one", "Ready")
        self.refused(m, "Executing requires evidence: attempt")

        m = copy.deepcopy(self.manifest)
        story = self.story(m, self.one)
        story["work_phase"] = "Executing"
        story["evidence"] = evidence(story["work_key"], "Executing")
        story["evidence"]["attempt"]["ref"] = f"https://github.com/{REPO}/commit/{'b' * 40}"
        self.refused(m, "must name the attempt-start event, not an implementation commit")

        m = copy.deepcopy(self.manifest)
        for number in (self.one, self.two):
            story = self.story(m, number)
            story["work_phase"] = "Executing"
            story["evidence"] = evidence(story["work_key"], "Executing", attempt="shared")
        self.refused(m, "attempt_id is reused across stories")

        m = copy.deepcopy(self.manifest)
        story = self.story(m, self.one)
        story["work_phase"] = "Executing"
        story["evidence"] = evidence(story["work_key"], "Executing")
        story["evidence"]["attempt"].update(ref_kind="issue_comment", ref=f"https://github.com/{REPO}/issues/{self.two}#issuecomment-1")
        self.refused(m, f"must name an issue comment on #{self.one}")

        m = copy.deepcopy(self.manifest)
        story = self.story(m, self.one)
        story["work_phase"] = "Release ready"
        story["evidence"] = evidence(story["work_key"], "Release ready")
        story["evidence"]["verdict"]["author"] = "builder"
        self.refused(m, "verdict is not independent")

        m = copy.deepcopy(self.manifest)
        self.story(m, self.root)["work_phase"] = "Ready"
        self.refused(m, "epic Work phase must be omitted")

        m = copy.deepcopy(self.manifest)
        self.story(m, self.root)["health"] = "At risk"
        self.refused(m, f"epic #{self.root} declares Health 'At risk', but its stories make it 'On track'")

        m = copy.deepcopy(self.manifest)
        del m["observed"]
        self.refused(m, "run --draft to produce it")


class SafetyTest(unittest.TestCase):
    """Situations where the safe answer is to refuse or to leave people's things alone."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.root = sim.add_issue(state, REPO, "ADR-3: Search", work_key=f"{REPO}:ADR-3")
        self.story = sim.add_issue(state, REPO, "Index", work_key=f"{REPO}:ADR-3:index", parent=self.root)
        self.world.save()

    def tearDown(self) -> None:
        self.world.close()

    def run_draft(self, *extra: str):
        manifest = self.world.draft(self.root)
        return self.world.reconcile("--manifest", str(self.world.write_manifest(manifest)), "--apply", *extra)

    def test_a_field_of_the_wrong_type_is_reported_not_replaced(self) -> None:
        board = sim.add_project(self.world.state, "search", readme=legacy_readme_for(self.world, f"{REPO}:ADR-3", self.root), repositories=[REPO])
        sim.add_field(self.world.state, board, "Rank", "TEXT")
        before = self.world.mutations()
        result = self.run_draft()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Project field 'Rank' has type TEXT, expected NUMBER", result.stderr)
        self.assertEqual(self.world.mutations(), before)
        self.assertEqual([f["name"] for f in self.world.project(board["number"])["fields"]].count("Rank"), 1)

    def test_two_boards_claiming_one_document_stop_the_run(self) -> None:
        for title in ("first", "second"):
            sim.add_project(self.world.state, title, readme=legacy_readme_for(self.world, f"{REPO}:ADR-3", self.root), repositories=[REPO])
        result = self.run_draft()
        self.assertEqual(result.returncode, 2)
        self.assertIn("multiple canonical Projects found", result.stderr)

    def test_a_persons_board_is_only_used_when_named(self) -> None:
        mine = sim.add_project(self.world.state, "my search board", repositories=[REPO])
        receipt = json.loads(self.run_draft().stdout)
        self.assertNotEqual(receipt["project_number"], mine["number"])
        self.assertEqual(self.world.project(mine["number"])["items"], [])
        other = sim.add_project(self.world.state, "team board", repositories=[REPO])
        self.world.save()
        # Adoption applies only while the document has no board of its own.
        result = self.run_draft("--adopt-project", str(other["number"]))
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"--adopt-project {other['number']} conflicts with marked Project {receipt['project_number']}", result.stderr)

    def test_another_documents_issue_leaves_this_board(self) -> None:
        receipt = json.loads(self.run_draft().stdout)
        stray = sim.add_issue(self.world.state, REPO, "ADR-4 story", work_key=f"{REPO}:ADR-4:x")
        board = self.world.project(receipt["project_number"])
        sim.add_item(self.world.state, board, REPO, stray)
        self.world.save()
        again = self.run_draft()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn(f"remove out-of-scope managed issue #{stray}", json.loads(again.stdout)["applied_mutations"])
        self.assertNotIn(stray, [i["number"] for i in self.world.project(receipt["project_number"])["items"]])

    def test_duplicate_work_keys_stop_the_run(self) -> None:
        sim.add_issue(self.world.state, REPO, "Copy of Index", work_key=f"{REPO}:ADR-3:index")
        self.world.save()
        result = self.world.reconcile("--draft", "--repo", REPO, "--root", str(self.root))
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"work key {REPO}:ADR-3:index occurs in issues #{self.story} and #", result.stderr)


def legacy_readme_for(world: World, key: str, root: int) -> str:
    from scenario import legacy_readme

    return legacy_readme(world.state, key, root)


class VisibilityTest(unittest.TestCase):
    """Boards are private unless someone deliberately makes one public."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.root = sim.add_issue(state, REPO, "ADR-7: Sync", work_key=f"{REPO}:ADR-7")
        self.story = sim.add_issue(state, REPO, "Sync engine", work_key=f"{REPO}:ADR-7:engine", parent=self.root)
        self.world.save()
        self.receipt = self.world.apply(self.world.draft(self.root))
        self.number = self.receipt["project_number"]

    def tearDown(self) -> None:
        self.world.close()

    def board(self) -> dict:
        return self.world.project(self.number)

    def test_a_new_board_is_private_even_though_github_would_make_it_public(self) -> None:
        self.assertFalse(self.board()["public"])
        self.assertIsNone(sim.render_anonymous(self.world.state, self.number))
        self.assertIn("Visibility: private", self.board()["readme"])
        self.assertEqual(self.receipt["visibility"], "private")

    def test_going_public_previews_and_needs_confirmation(self) -> None:
        world = self.world
        board = self.board()
        board["items"].append({"id": "PVTI_d", "draft": "Call the lawyer", "repository": None, "number": None, "archived": False, "values": {}})
        world.save()
        before = world.mutations()
        refused = world.awa("project", "visibility", str(self.root), "public", "--repo", REPO)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("anyone on the internet will see", refused.stderr)
        self.assertIn("1 draft issues, fully visible: Call the lawyer", refused.stderr)
        self.assertIn("Not changed yet: Project #", refused.stderr)
        self.assertIn("rerun with --yes to make it public", refused.stderr)
        self.assertNotIn("failed", refused.stderr)
        self.assertEqual(world.mutations(), before)
        self.assertFalse(self.board()["public"])

        done = world.awa("project", "visibility", str(self.root), "public", "--repo", REPO, "--yes")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["verified"])
        outsider = sim.render_anonymous(world.state, self.number)
        self.assertIn(f"{REPO}#{self.story}", outsider["cards"])
        self.assertIn("Visibility: public", self.board()["readme"])

    def test_an_older_manifest_keeps_a_board_awa_made_public(self) -> None:
        world = self.world
        older = world.draft(self.root)
        world.awa("project", "visibility", str(self.root), "public", "--repo", REPO, "--yes")
        receipt = world.apply(older)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["visibility"], "public")
        self.assertTrue(self.board()["public"])
        fresh = world.draft(self.root)
        dry = world.reconcile("--manifest", str(world.write_manifest(fresh)))
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], [])
        back = world.awa("project", "visibility", str(self.root), "private", "--repo", REPO)
        self.assertEqual(back.returncode, 0, back.stderr)
        self.assertIsNone(sim.render_anonymous(world.state, self.number))

    def test_a_board_flipped_in_github_stops_the_next_run(self) -> None:
        world = self.world
        self.board()["public"] = True  # someone used GitHub's settings page
        world.save()
        manifest = world.draft(self.root)  # a routine draft must not legitimize it
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"Project #{self.number} is public on GitHub, but awa last set it private; it was changed outside awa", result.stderr)
        self.assertEqual(world.mutations(), before)
        self.assertTrue(self.board()["public"])
        accepted = world.awa("project", "visibility", str(self.root), "public", "--repo", REPO, "--yes")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertTrue(world.apply(manifest)["verified"])

    def test_a_manifest_cannot_publish_a_board_by_itself(self) -> None:
        world = self.world
        manifest = world.draft(self.root)
        manifest["project"]["visibility"] = "public"
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn("visibility is not a manifest setting", result.stderr)
        self.assertFalse(self.board()["public"])

    def test_organization_policy_refusal_leaves_the_board_private(self) -> None:
        world = self.world
        world.state["forbid_visibility_change"] = True
        result = world.awa("project", "visibility", str(self.root), "public", "--repo", REPO, "--yes")
        self.assertEqual(result.returncode, 2)
        self.assertIn("organization policy or missing Project admin rights", result.stderr)
        self.assertIn("Only organization owners can change the visibility", result.stderr)
        self.assertFalse(self.board()["public"])

    def test_a_private_repository_shows_outsiders_only_hidden_cards(self) -> None:
        world = self.world
        world.state["repositories"][REPO]["private"] = True
        url = f"https://github.com/users/acme/projects/{self.number}"
        preview = world.awa("project", "visibility", url, "public")
        self.assertEqual(preview.returncode, 2, preview.stderr)
        self.assertIn("all hidden from outsiders because acme/vox is private", preview.stderr)
        applied = world.awa("project", "visibility", url, "public", "--yes")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertTrue(json.loads(applied.stdout)["verified"])
        self.assertEqual(sim.render_anonymous(world.state, self.number)["cards"], ["hidden item", "hidden item"])

    def test_a_board_github_creates_public_never_shows_the_document(self) -> None:
        world = World()
        try:
            root = sim.add_issue(world.state, REPO, "ADR-8: Secret plan", work_key=f"{REPO}:ADR-8")
            sim.add_issue(world.state, REPO, "Step", work_key=f"{REPO}:ADR-8:step", parent=root)
            path = world.write_manifest(world.draft(root))
            world.state["write_calls"] = 0
            world.state["crash_at"] = 1  # the response to creating the board is lost
            self.assertNotEqual(world.reconcile("--manifest", str(path), "--apply").returncode, 0)
            created = world.state["projects"][-1]
            self.assertTrue(created["public"])
            self.assertTrue(created["title"].startswith("work-accountability setup "))
            self.assertNotIn("Secret", created["title"])
            self.assertEqual(created["items"], [])
            resumed = world.reconcile("--manifest", str(path), "--apply")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            board = sim.project_by(world.state, number=created["number"])
            self.assertFalse(board["public"])
            self.assertEqual(json.loads(resumed.stdout)["project_number"], created["number"])
            self.assertNotEqual(board["title"], created["title"])
        finally:
            world.close()

    def test_doctor_points_out_private_boards_on_a_public_repository(self) -> None:
        world = self.world
        checkout = world.path / "checkout"
        checkout.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
        subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{REPO}.git"], cwd=checkout, check=True)
        result = world.awa("doctor", cwd=checkout)
        self.assertIn(f"NOTE: {REPO} is public but its document Projects #{self.number} are private", result.stdout)


class MilestoneStatusTest(unittest.TestCase):
    """Read actual membership and scheduling hints without local plans or writes."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.number = sim.rest(state, "POST", f"repos/{REPO}/milestones", {
            "title": "Current", "due_on": "2027-02-01T00:00:00Z",
        })["number"]
        self.closed_milestone = sim.rest(state, "POST", f"repos/{REPO}/milestones", {
            "title": "Closed", "state": "closed",
        })["number"]
        self.dash = sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": "--special"})["number"]

    def tearDown(self) -> None:
        self.world.close()

    def status(self, *selector: str):
        return self.world.awa("milestone", "status", "--repo", REPO, "--user", "builder", *selector)

    def test_all_pages_live_counts_and_managed_block_hints(self) -> None:
        state = self.world.state
        epic = sim.add_issue(state, REPO, "Epic", work_key=f"{REPO}:EPIC")
        stale = sim.add_issue(state, REPO, "Stale scheduling", work_key=f"{REPO}:EPIC:stale", parent=epic)
        historical = sim.add_issue(state, REPO, "Delivered", work_key=f"{REPO}:EPIC:delivered", parent=epic)
        isolated = sim.add_issue(state, REPO, "Prose is not a record", work_key=f"{REPO}:EPIC:prose", parent=epic)
        unmanaged = sim.add_issue(state, REPO, "Unmanaged", body="Release: wrong\nDelivery: release wrong\n")
        pr = sim.add_issue(state, REPO, "Pull request")
        self.world.issue(pr)["pull_request"] = {"url": "https://api.github.com/pulls/1"}
        self.world.issue(stale)["body"] = self.world.issue(stale)["body"].replace(
            "<!-- work-accountability:end -->",
            "Release: Old\nDelivery: release Old\n<!-- work-accountability:end -->",
        )
        self.world.issue(historical)["body"] = self.world.issue(historical)["body"].replace(
            "<!-- work-accountability:end -->",
            "Release: Current\nDelivery: release Old\n"
            f"Delivered: https://github.com/{REPO}/releases/tag/Old\n<!-- work-accountability:end -->",
        )
        self.world.issue(isolated)["body"] += "\nRelease: Outside\nDelivery: release Outside\n"
        self.world.issue(isolated)["body"] = self.world.issue(isolated)["body"].replace(
            "<!-- work-accountability:end -->", "Delivery: release next\n<!-- work-accountability:end -->"
        )
        for number in (epic, stale, historical, isolated, unmanaged, pr):
            self.world.issue(number)["milestone"] = self.number
        self.world.issue(historical)["state"] = "closed"
        self.world.issue(pr)["state"] = "closed"
        for index in range(103):
            number = sim.add_issue(state, REPO, f"Page member {index}")
            self.world.issue(number)["milestone"] = self.number
            if index % 2:
                self.world.issue(number)["state"] = "closed"
        other = sim.add_issue(state, REPO, "Closed milestone member")
        self.world.issue(other)["milestone"] = self.closed_milestone
        self.world.issue(other)["state"] = "closed"
        repo = state["repositories"][REPO]
        for index in range(100):
            sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": f"Extra milestone {index}"})
        for milestone in repo["milestones"]:
            sim.counter(repo, milestone)
        sim.milestone_by_number(repo, self.number)["counter"] = {"open_issues": 999, "closed_issues": 999}
        before_repo = copy.deepcopy(repo)
        before_projects = copy.deepcopy(state["projects"])
        before = self.world.mutations()
        result = self.status()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["schema"], "github-work-accountability/milestone-status-v1")
        self.assertEqual(receipt["repository"], REPO)
        milestones = {m["number"]: m for m in receipt["milestones"]}
        self.assertEqual(len(milestones), 103)
        self.assertEqual(milestones[self.closed_milestone]["state"], "closed")
        self.assertEqual(milestones[self.closed_milestone]["issues"], {"open": 0, "closed": 1})
        current = milestones[self.number]
        self.assertEqual((current["title"], current["state"], current["due_on"]),
                         ("Current", "open", "2027-02-01T00:00:00Z"))
        self.assertEqual(current["issues"], {"open": 56, "closed": 52})
        members = {member["number"]: member for member in current["members"]}
        self.assertEqual(len(members), 108)
        self.assertNotIn(pr, members)
        self.assertTrue({epic, stale, historical, isolated, unmanaged}.issubset(members))
        self.assertEqual({hint["record"] for hint in members[stale]["stale"]}, {"Release", "Delivery"})
        self.assertTrue(all(hint["expected"] == "Current" and "Old" in hint["value"]
                            for hint in members[stale]["stale"]))
        for number in (epic, historical, isolated, unmanaged):
            self.assertEqual(members[number]["stale"], [])
        self.assertEqual(self.world.mutations(), before)
        self.assertEqual(self.world.state["repositories"][REPO], before_repo)
        self.assertEqual(self.world.state["projects"], before_projects)

    def test_single_name_number_escaped_missing_and_ambiguous(self) -> None:
        before = self.world.mutations()
        for selector, expected in ((("Current",), self.number), ((str(self.closed_milestone),), self.closed_milestone),
                                   (("--", "--special"), self.dash)):
            with self.subTest(selector=selector):
                result = self.status(*selector)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([m["number"] for m in json.loads(result.stdout)["milestones"]], [expected])
        self.assertNotEqual(self.status("not found").returncode, 0)
        sim.rest(self.world.state, "POST", f"repos/{REPO}/milestones", {"title": str(self.number)})
        before = self.world.mutations()
        result = self.status(str(self.number))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ambigu", result.stderr.lower())
        self.assertEqual(self.world.mutations(), before)

    def test_help_is_available_without_writes(self) -> None:
        before = self.world.mutations()
        result = self.world.awa("milestone", "status", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status", result.stdout)
        self.assertEqual(self.world.mutations(), before)


class MilestoneMoveTest(unittest.TestCase):
    """The public milestone move command against GitHub's observable state."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.source = sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": "Old"})["number"]
        self.target = sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": "New"})["number"]
        self.other = sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": "Other"})["number"]
        self.epic = sim.add_issue(state, REPO, "Epic", work_key=f"{REPO}:OLD")
        self.story = sim.add_issue(
            state, REPO, "Historical story", work_key=f"{REPO}:OLD:story", parent=self.epic,
            body="Human prose \u2603\n<!-- work-accountability:begin -->\n"
                 "Delivery: release v0.1\nAttempt: old evidence\n<!-- work-accountability:end -->\n",
            labels=["phase/executing", "area/legacy"],
        )
        self.unmanaged = sim.add_issue(state, REPO, "Unmanaged")
        self.closed = sim.add_issue(state, REPO, "Closed")
        self.pr = sim.add_issue(state, REPO, "Pull request")
        self.child = sim.add_issue(state, REPO, "Child in another milestone", parent=self.epic)
        for number in (self.epic, self.story, self.unmanaged, self.closed, self.pr):
            sim.issue(state, REPO, number)["milestone"] = self.source
        sim.issue(state, REPO, self.closed)["state"] = "closed"
        sim.issue(state, REPO, self.pr)["pull_request"] = {"url": "https://api.github.com/pulls/5"}
        sim.issue(state, REPO, self.child)["milestone"] = self.other
        sim.add_comment(state, REPO, self.story, "Existing evidence must survive.")
        self.world.save()

    def tearDown(self) -> None:
        self.world.close()

    def move(self, *extra: str, source: str = "Old", target: str = "New"):
        return self.world.awa(
            "milestone", "move", "--from", source, "--to", target, "--open-only",
            "--reason", "Scope shifted", "--repo", REPO, "--user", "builder", *extra,
        )

    def test_dry_run_and_apply_preserve_issue_content_without_manifests(self) -> None:
        world = self.world
        numbers = [self.epic, self.story, self.unmanaged]
        before = {n: copy.deepcopy(world.issue(n)) for n in numbers + [self.closed, self.pr, self.child]}
        mutations = world.mutations()
        dry = self.move("--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        preview = json.loads(dry.stdout)
        self.assertEqual(sorted(preview["selected"]), sorted(numbers))
        self.assertIn(self.closed, preview["skipped_closed"])
        self.assertGreaterEqual(preview["estimated_writes"], 2 * len(numbers))
        self.assertEqual(world.mutations(), mutations)
        self.assertEqual({n: world.issue(n) for n in before}, before)

        result = self.move(source=str(self.source), target=str(self.target))
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"], receipt)
        self.assertEqual(sorted(receipt["verified_moves"]), sorted(numbers))
        for number in numbers:
            after = copy.deepcopy(world.issue(number))
            self.assertEqual(after.pop("milestone"), self.target)
            comments = after.pop("comments")
            original = before[number]
            original.pop("milestone")
            prior_comments = original.pop("comments")
            self.assertEqual(after, original)
            self.assertEqual(comments[:len(prior_comments)], prior_comments)
            self.assertEqual(sum("Scope shifted" in c["body"] for c in comments), 1)
        for number in (self.closed, self.pr, self.child):
            self.assertEqual(world.issue(number), before[number])

    def test_preview_reads_all_pages(self) -> None:
        for index in range(103):
            number = sim.add_issue(self.world.state, REPO, f"Extra {index}")
            self.world.issue(number)["milestone"] = self.source
        dry = self.move("--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(len(json.loads(dry.stdout)["selected"]), 106)

    def test_invalid_selectors_and_closed_destination_write_nothing(self) -> None:
        for source, target in (("Old", "Old"), ("missing", "New"), ("Old", "missing")):
            with self.subTest(source=source, target=target):
                before = self.world.mutations()
                result = self.move(source=source, target=target)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.world.mutations(), before)
        next(m for m in self.world.state["repositories"][REPO]["milestones"] if m["number"] == self.target)["state"] = "closed"
        before = self.world.mutations()
        result = self.move()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.world.mutations(), before)

    def test_silent_permission_drop_is_not_verified(self) -> None:
        self.world.state["no_push"] = True
        result = self.move()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.world.issue(self.epic)["milestone"], self.source)
        if result.stdout.strip():
            self.assertFalse(json.loads(result.stdout)["verified"])

    def test_lost_write_response_resumes_exact_selection_without_duplicate_reasons(self) -> None:
        world = self.world
        world.state["crash_at"] = world.state.get("write_calls", 0) + 1
        first = self.move()
        self.assertNotEqual(first.returncode, 0)
        new_source = sim.add_issue(world.state, REPO, "Added after interruption")
        world.issue(new_source)["milestone"] = self.source
        unrelated = sim.add_issue(world.state, REPO, "Already in destination")
        world.issue(unrelated)["milestone"] = self.target
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"], receipt)
        self.assertEqual(sorted(receipt["selected"]), sorted([self.epic, self.story, self.unmanaged]))
        for number in (self.epic, self.story, self.unmanaged):
            self.assertEqual(world.issue(number)["milestone"], self.target)
            self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)
        self.assertEqual(world.issue(new_source)["milestone"], self.source)
        self.assertEqual(world.issue(unrelated)["comments"], [])
        again = self.move()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(sorted(json.loads(again.stdout)["already_applied"]),
                         sorted([self.epic, self.story, self.unmanaged]))
        for number in (self.epic, self.story, self.unmanaged):
            self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)

    def test_lost_assignment_response_then_closure_finishes_reason(self) -> None:
        world = self.world
        world.state["crash_at"] = world.state.get("write_calls", 0) + 1
        first = self.move()
        self.assertNotEqual(first.returncode, 0)
        moved = [n for n in (self.epic, self.story, self.unmanaged) if world.issue(n)["milestone"] == self.target]
        self.assertEqual(len(moved), 1)
        number = moved[0]
        world.issue(number)["state"] = "closed"
        world.issue(number)["state_reason"] = "completed"
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"], receipt)
        self.assertIn(number, receipt["verified_moves"] + receipt["already_applied"])
        self.assertEqual(world.issue(number)["state"], "closed")
        self.assertEqual(world.issue(number)["state_reason"], "completed")
        self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)
        again = self.move()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)

    def test_closure_after_assignment_before_readback_finishes_reason(self) -> None:
        world = self.world
        world.state["close_after_milestone_patch"] = self.epic
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"], receipt)
        self.assertIn(self.epic, receipt["verified_moves"])
        self.assertEqual(world.issue(self.epic)["state"], "closed")
        self.assertEqual(world.issue(self.epic)["milestone"], self.target)
        self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(self.epic)["comments"]), 1)
        again = self.move()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(self.epic)["comments"]), 1)

    def test_resume_refuses_changed_source_assignment(self) -> None:
        world = self.world
        world.state["crash_at"] = world.state.get("write_calls", 0) + 1
        first = self.move()
        self.assertNotEqual(first.returncode, 0)
        remaining = next(n for n in (self.epic, self.story, self.unmanaged) if world.issue(n)["milestone"] == self.source)
        world.issue(remaining)["milestone"] = self.other
        resumed = self.move()
        self.assertNotEqual(resumed.returncode, 0)
        self.assertEqual(world.issue(remaining)["milestone"], self.other)
        if resumed.stdout.strip():
            self.assertIn(remaining, json.loads(resumed.stdout)["conflicted"])

    def test_resume_skips_issue_closed_after_selection(self) -> None:
        world = self.world
        world.state["crash_at"] = world.state.get("write_calls", 0) + 1
        self.assertNotEqual(self.move().returncode, 0)
        remaining = next(n for n in (self.epic, self.story, self.unmanaged) if world.issue(n)["milestone"] == self.source)
        world.issue(remaining)["state"] = "closed"
        resumed = self.move()
        receipt = json.loads(resumed.stdout)
        self.assertIn(remaining, receipt["skipped_closed"])
        self.assertEqual(world.issue(remaining)["milestone"], self.source)
        self.assertFalse(any("Scope shifted" in c["body"] for c in world.issue(remaining)["comments"]))

    def test_required_scope_reason_and_ambiguous_selector_are_refused(self) -> None:
        world = self.world
        base = ["milestone", "move", "--from", "Old", "--to", "New", "--repo", REPO]
        for suffix in (["--reason", "Scope shifted"], ["--open-only"], ["--open-only", "--reason", "   "]):
            with self.subTest(suffix=suffix):
                before = world.mutations()
                result = world.awa(*base, *suffix)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(world.mutations(), before)
        sim.rest(world.state, "POST", f"repos/{REPO}/milestones", {"title": str(self.target)})
        before = world.mutations()
        result = self.move(target=str(self.target))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ambig", result.stderr.lower())
        self.assertEqual(world.mutations(), before)

    def test_lost_comment_response_does_not_duplicate_reason(self) -> None:
        world = self.world
        world.state["crash_at"] = world.state.get("write_calls", 0) + 2
        first = self.move()
        self.assertNotEqual(first.returncode, 0)
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["verified"])
        for number in (self.epic, self.story, self.unmanaged):
            self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)

    def test_concurrent_identical_moves_do_not_duplicate_comments(self) -> None:
        world = self.world
        world.save()
        command = [
            "bash", str(ROOT / "bin/awa"), "milestone", "move", "--from", "Old", "--to", "New",
            "--open-only", "--reason", "Scope shifted", "--repo", REPO, "--user", "builder",
        ]
        def run():
            return subprocess.run(command, env=world.env(), cwd=world.path, stdin=subprocess.DEVNULL,
                                  text=True, capture_output=True, timeout=600, check=False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: run(), range(2)))
        world.reload()
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["verified"])
        for number in (self.epic, self.story, self.unmanaged):
            self.assertEqual(world.issue(number)["milestone"], self.target)
            self.assertEqual(sum("Scope shifted" in c["body"] for c in world.issue(number)["comments"]), 1)

    def test_insufficient_api_budget_stops_before_writes(self) -> None:
        self.world.state["rate"]["core"] = 1
        before = self.world.mutations()
        result = self.move()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.world.mutations(), before)


class MilestoneRenameTest(unittest.TestCase):
    """Rename through the public CLI without changing any other GitHub object."""

    def setUp(self) -> None:
        self.world = World()
        state = self.world.state
        self.number = sim.rest(state, "POST", f"repos/{REPO}/milestones", {
            "title": "Old planning name", "description": "Human description",
            "due_on": "2027-02-01T00:00:00Z",
        })["number"]
        self.other = sim.rest(state, "POST", f"repos/{REPO}/milestones", {"title": "Another title"})["number"]
        self.open_issue = sim.add_issue(state, REPO, "Open story", work_key=f"{REPO}:story",
                                        body="Historical delivery and proof, without local manifests.")
        self.closed_issue = sim.add_issue(state, REPO, "Closed story")
        for number in (self.open_issue, self.closed_issue):
            sim.issue(state, REPO, number)["milestone"] = self.number
        sim.issue(state, REPO, self.closed_issue)["state"] = "closed"
        sim.add_comment(state, REPO, self.open_issue, "Immutable historical proof")
        state["repositories"][REPO]["releases"].append({"tag_name": "v0.1", "name": "Historical release"})
        state["repositories"][REPO]["refs"]["tags/v0.1"] = "historical-commit"

    def tearDown(self) -> None:
        self.world.close()

    def milestone(self):
        return sim.milestone_by_number(self.world.state["repositories"][REPO], self.number)

    def rename(self, *extra, selector="Old planning name", title="A normal new title", reason="Name clarified"):
        return self.world.awa("milestone", "rename", selector, "--title", title, "--reason", reason,
                              "--repo", REPO, "--user", "builder", *extra)

    def test_preview_and_apply_preserve_open_and_closed_metadata_and_membership(self) -> None:
        for state in ("open", "closed"):
            with self.subTest(state=state):
                # Independent worlds also prove closed milestones do not require release history.
                if state == "closed":
                    self.world.close()
                    self.setUp()
                self.milestone()["state"] = state
                before_milestone = copy.deepcopy(self.milestone())
                before_issues = copy.deepcopy(self.world.state["repositories"][REPO]["issues"])
                before_projects = copy.deepcopy(self.world.state["projects"])
                before_releases = copy.deepcopy(self.world.state["repositories"][REPO]["releases"])
                before_refs = copy.deepcopy(self.world.state["repositories"][REPO]["refs"])
                before = self.world.mutations()
                dry = self.rename("--dry-run")
                self.assertEqual(dry.returncode, 0, dry.stderr)
                preview = json.loads(dry.stdout)
                self.assertEqual(preview["milestone"]["number"], self.number)
                self.assertEqual(preview["old_title"], "Old planning name")
                self.assertEqual(preview["new_title"], "A normal new title")
                self.assertEqual(preview["reason"], "Name clarified")
                self.assertTrue(preview["dry_run"])
                self.assertEqual(self.world.mutations(), before)
                result = self.rename(selector=str(self.number))
                self.assertEqual(result.returncode, 0, result.stderr)
                receipt = json.loads(result.stdout)
                self.assertTrue(receipt["verified"], receipt)
                self.assertEqual(receipt["reason"], "Name clarified")
                self.assertEqual(receipt["milestone"]["number"], self.number)
                after = copy.deepcopy(self.milestone())
                after.pop("counter", None)
                before_milestone.pop("counter", None)
                self.assertEqual(after, {**before_milestone, "title": "A normal new title"})
                self.assertEqual(self.world.state["repositories"][REPO]["issues"], before_issues)
                self.assertEqual(self.world.state["projects"], before_projects)
                self.assertEqual(self.world.state["repositories"][REPO]["releases"], before_releases)
                self.assertEqual(self.world.state["repositories"][REPO]["refs"], before_refs)
                self.assertEqual(self.world.state["milestone_patches"], [
                    {"number": self.number, "data": {"title": "A normal new title"}}
                ])

    def test_same_title_is_a_verified_no_op(self) -> None:
        before = self.world.mutations()
        result = self.rename(title="Old planning name")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["applied_mutations"], [])
        self.assertEqual(self.world.mutations(), before)

    def test_invalid_input_duplicate_and_ambiguous_selectors_do_not_write(self) -> None:
        sim.rest(self.world.state, "POST", f"repos/{REPO}/milestones", {"title": str(self.number)})
        for selector, title, reason in (
            ("missing", "New", "Reason"),
            (str(self.number), "New", "Reason"),
            ("Old planning name", "Another title", "Reason"),
            ("Old planning name", "  ", "Reason"),
            ("Old planning name", "New", "  "),
        ):
            with self.subTest(selector=selector, title=title, reason=reason):
                before = self.world.mutations()
                result = self.rename(selector=selector, title=title, reason=reason)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.world.mutations(), before)
        for args in (("--title", "New"), ("--reason", "Reason")):
            before = self.world.mutations()
            result = self.world.awa("milestone", "rename", "Old planning name", *args, "--repo", REPO)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.world.mutations(), before)

    def test_budget_and_silent_drop_do_not_report_success(self) -> None:
        self.world.state["rate"]["core"] = 1
        before = self.world.mutations()
        self.assertNotEqual(self.rename().returncode, 0)
        self.assertEqual(self.world.mutations(), before)
        self.world.state["rate"]["core"] = 5000
        self.world.state["no_push"] = True
        result = self.rename()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.milestone()["title"], "Old planning name")
        if result.stdout.strip():
            self.assertFalse(json.loads(result.stdout)["verified"])

    def test_lost_response_retries_original_name_even_when_reused(self) -> None:
        self.world.state["crash_at"] = self.world.state.get("write_calls", 0) + 1
        self.assertNotEqual(self.rename().returncode, 0)
        self.assertEqual(self.milestone()["title"], "A normal new title")
        replacement = sim.rest(self.world.state, "POST", f"repos/{REPO}/milestones",
                               {"title": "Old planning name"})["number"]
        before = self.world.mutations()
        result = self.rename()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["milestone"]["number"], self.number)
        self.assertEqual(sim.milestone_by_number(self.world.state["repositories"][REPO], replacement)["title"],
                         "Old planning name")
        self.assertEqual(self.world.mutations(), before)

    def test_third_title_after_interruption_is_a_conflict(self) -> None:
        self.world.state["crash_at"] = self.world.state.get("write_calls", 0) + 1
        self.assertNotEqual(self.rename().returncode, 0)
        self.milestone()["title"] = "Concurrent change"
        before = self.world.mutations()
        result = self.rename()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.milestone()["title"], "Concurrent change")
        self.assertEqual(self.world.mutations(), before)

    def test_concurrent_change_before_readback_is_not_verified(self) -> None:
        self.world.state["milestone_title_after_patch"] = "Concurrent change"
        result = self.rename()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.milestone()["title"], "Concurrent change")
        if result.stdout.strip():
            self.assertFalse(json.loads(result.stdout)["verified"])

    def test_option_prefixed_titles_are_selectable_after_terminator(self) -> None:
        for index, title in enumerate(("-Backlog", "--help")):
            with self.subTest(title=title):
                number = sim.rest(self.world.state, "POST", f"repos/{REPO}/milestones",
                                  {"title": title})["number"]
                new_title = f"Renamed backlog {index}"
                result = self.world.awa(
                    "milestone", "rename", "--title", new_title, "--reason", "Clarify",
                    "--repo", REPO, "--user", "builder", "--", title,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                receipt = json.loads(result.stdout)
                self.assertTrue(receipt["verified"], receipt)
                self.assertEqual(receipt["milestone"]["number"], number)
                self.assertEqual(sim.milestone_by_number(
                    self.world.state["repositories"][REPO], number)["title"], new_title)

    def test_concurrent_metadata_changes_are_not_verified_or_overwritten(self) -> None:
        changes = (("description", "Concurrent description"),
                   ("due_on", "2028-03-01T00:00:00Z"), ("state", "closed"))
        for index, (field, value) in enumerate(changes):
            with self.subTest(field=field):
                if index:
                    self.world.close()
                    self.setUp()
                self.world.state["milestone_metadata_after_patch"] = {field: value}
                result = self.rename()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.milestone()[field], value)
                self.assertEqual(self.milestone()["title"], "A normal new title")
                self.assertEqual(self.world.state["milestone_patches"], [
                    {"number": self.number, "data": {"title": "A normal new title"}}
                ])
                if result.stdout.strip():
                    self.assertFalse(json.loads(result.stdout)["verified"])

    def test_retry_after_lost_response_detects_changed_metadata(self) -> None:
        changes = (("description", "Concurrent description"),
                   ("due_on", "2028-03-01T00:00:00Z"), ("state", "closed"))
        for index, (field, value) in enumerate(changes):
            with self.subTest(field=field):
                if index:
                    self.world.close()
                    self.setUp()
                self.world.state["crash_at"] = self.world.state.get("write_calls", 0) + 1
                self.assertNotEqual(self.rename().returncode, 0)
                self.milestone()[field] = value
                before = self.world.mutations()
                result = self.rename()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.milestone()[field], value)
                self.assertEqual(self.world.mutations(), before)
                if result.stdout.strip():
                    self.assertFalse(json.loads(result.stdout)["verified"])


class ReleaseMilestoneTest(unittest.TestCase):
    """Release milestones, seen the way a release manager sees them."""

    def setUp(self) -> None:
        self.world = World()
        self.n = release_document(self.world)
        plan = self.world.awa("release", "plan", "v1.1.0", "--repo", REPO, "--description", "Sync engine")
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.manifest = self.world.draft(self.n["root"])
        self.set_story("a", "Release ready", {"kind": "release", "release": "v1.1.0"})
        self.set_story("b", "Release ready", {"kind": "release", "release": "v1.1.0"})
        self.set_story("c", "Executing", {"kind": "release", "release": "v1.1.0"})
        self.set_story("d", "Ready", {"kind": "merge"})
        self.set_story("e", "Release ready", {"kind": "release", "release": "next"})
        self.receipt = self.world.apply(self.manifest)
        self.board = self.receipt["project_number"]

    def tearDown(self) -> None:
        self.world.close()

    def item(self, name: str, manifest: dict | None = None) -> dict:
        number = self.n[name]
        return next(i for i in (manifest or self.manifest)["items"] if i["number"] == number)

    def set_story(self, name: str, phase: str, delivery: dict, manifest: dict | None = None) -> dict:
        item = self.item(name, manifest)
        item["work_phase"] = phase
        item["delivery"] = delivery
        item["milestone"] = delivery.get("release") if delivery.get("kind") == "release" and delivery.get("release") != "next" else None
        item["evidence"] = release_evidence(item["work_key"], phase, str(self.n[f"sha_{name}"]), attempt=f"att-{name}")
        return item

    def publish(self, tag: str = "v1.1.0", **extra) -> None:
        sim.add_tag(self.world.state, REPO, tag)
        sim.add_release(self.world.state, REPO, tag, published_at="2026-09-20T12:00:00Z", **extra)
        self.world.save()

    def close(self, *extra: str):
        return self.world.awa("release", "close", "v1.1.0", "--repo", REPO, *extra)

    def test_planned_stories_land_in_the_release_milestone(self) -> None:
        page = sim.render_milestone(self.world.state, REPO, "v1.1.0")
        # Closed means accepted: the bar shows accepted work before the release ships.
        self.assertEqual(page["closed"], sorted([self.n["a"], self.n["b"]]))
        self.assertEqual(page["open"], [self.n["c"]])
        self.assertEqual(page["progress"], 67)
        self.assertEqual(page["description"], "Sync engine")
        for name in ("a", "b"):
            issue = self.world.issue(self.n[name])
            self.assertEqual((issue["state"], issue["state_reason"]), ("closed", "completed"))
            self.assertIn("awaiting-release", issue["labels"])
        self.assertNotIn("awaiting-release", self.world.issue(self.n["c"])["labels"])
        groups = self.world.board(self.board, "By release")
        self.assertEqual(groups["v1.1.0"], [self.n["a"], self.n["b"], self.n["c"]])
        body = self.world.issue(self.n["a"])["body"]
        self.assertIn("Release: v1.1.0", body)
        self.assertIn("Delivery: release v1.1.0", body)
        self.assertIn(f"Integration: {self.n['sha_a']}", body)
        dry = self.world.reconcile("--manifest", str(self.world.write_manifest(self.world.draft(self.n["root"]))))
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], [])

    def test_a_release_move_needs_a_reason_and_redraft_respects_a_ui_move(self) -> None:
        world, n = self.world, self.n
        moved = world.draft(n["root"])
        story = self.item("c", moved)
        story["milestone"] = "v1.2.0"
        story["delivery"]["release"] = "v1.2.0"
        result = world.reconcile("--manifest", str(world.write_manifest(moved)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['c']} moves from release v1.1.0 to 'v1.2.0'; a release move needs milestone_change_reason", result.stderr)
        story["milestone_change_reason"] = "scope cut by the decider"
        world.apply(moved)
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.2.0")["open"], [n["c"]])
        comments = [c["body"] for c in world.issue(n["c"])["comments"]]
        self.assertEqual(sum("Release target moved from v1.1.0 to v1.2.0: scope cut by the decider" in c for c in comments), 1)
        world.apply(moved)  # a rerun posts no second comment
        self.assertEqual(len(world.issue(n["c"])["comments"]), len(comments))
        # A GitHub move is authoritative on the next draft, even when the
        # managed Release line and saved evidence still name the old target.
        repo = world.state["repositories"][REPO]
        target = next(m["number"] for m in repo["milestones"] if m["title"] == "v1.2.0")
        world.issue(n["b"])["milestone"] = target
        world.save()
        fresh = world.draft(n["root"])
        self.assertEqual(self.item("b", fresh)["milestone"], target)
        self.assertEqual(fresh["observed"][str(n["b"])]["Milestone"], target)
        world.apply(fresh)
        self.assertEqual(world.issue(n["b"])["milestone"], target)
        self.assertIn("Release: v1.2.0", world.issue(n["b"])["body"])

    def test_stale_release_line_does_not_restore_an_unassigned_story(self) -> None:
        world, n = self.world, self.n
        issue = world.issue(n["c"])
        self.assertIn("Release: v1.1.0", issue["body"])
        issue["milestone"] = None
        world.save()
        fresh = world.draft(n["root"])
        self.assertIsNone(self.item("c", fresh)["milestone"])
        self.assertIsNone(fresh["observed"][str(n["c"])]["Milestone"])
        world.apply(fresh)
        self.assertIsNone(world.issue(n["c"])["milestone"])
        self.assertNotIn("Release: v1.1.0", world.issue(n["c"])["body"])

    def test_renamed_milestone_keeps_identity_without_recreating_old_title(self) -> None:
        world, n = self.world, self.n
        old_plan = world.draft(n["root"])
        repo = world.state["repositories"][REPO]
        milestone = next(m for m in repo["milestones"] if m["title"] == "v1.1.0")
        number = milestone["number"]
        milestone["title"] = "v1.1.1"
        world.save()
        fresh = world.draft(n["root"])
        self.assertEqual(self.item("c", fresh)["milestone"], number)
        self.assertEqual(fresh["observed"][str(n["c"])]["Milestone"], number)
        world.apply(fresh)
        world.apply(old_plan)
        repo = world.state["repositories"][REPO]
        self.assertEqual([(m["number"], m["title"]) for m in repo["milestones"]], [(number, "v1.1.1")])
        self.assertEqual(world.issue(n["c"])["milestone"], number)
        self.assertIn("Release: v1.1.1", world.issue(n["c"])["body"])

    def test_release_commands_resolve_renamed_milestone_by_name_and_number(self) -> None:
        world = self.world
        milestone = next(m for m in world.state["repositories"][REPO]["milestones"] if m["title"] == "v1.1.0")
        number = milestone["number"]
        self.publish()
        renamed = world.awa("milestone", "rename", "v1.1.0", "--title", "v1.1.1",
                            "--reason", "Correct the release target", "--repo", REPO, "--user", "builder")
        self.assertEqual(renamed.returncode, 0, renamed.stderr)
        self.publish("v1.1.1")
        for selector in ("v1.1.1", str(number)):
            with self.subTest(selector=selector):
                planned = world.awa("release", "plan", selector, "--repo", REPO)
                self.assertEqual(planned.returncode, 0, planned.stderr)
                self.assertEqual(json.loads(planned.stdout)["milestone"]["number"], number)
                self.assertEqual(json.loads(planned.stdout)["applied_mutations"], [])
                status = world.awa("release", "status", selector, "--repo", REPO)
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertEqual(json.loads(status.stdout)["issues"], {"open": 1, "closed": 2})
        for selector in ("v1.1.1", str(number)):
            closed = world.awa("release", "close", selector, "--repo", REPO, "--move-open-to", "v1.2.0")
            self.assertEqual(closed.returncode, 0, closed.stderr)
            self.assertTrue(json.loads(closed.stdout)["verified"])
        repo = world.state["repositories"][REPO]
        self.assertEqual([(m["number"], m["title"]) for m in repo["milestones"] if m["number"] == number],
                         [(number, "v1.1.1")])
        self.assertNotIn("v1.1.0", [m["title"] for m in repo["milestones"]])
        self.assertIn("v1.1.0", [release["tag_name"] for release in repo["releases"]])
        self.assertIn("v1.1.1", [release["tag_name"] for release in repo["releases"]])

    def test_milestone_selectors_resolve_names_numbers_and_reject_ambiguity(self) -> None:
        world, n = self.world, self.n
        result = world.awa("release", "plan", "v1.2.0", "--repo", REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        # GitHub permits a numeric title that collides with a different number.
        sim.rest(world.state, "POST", f"repos/{REPO}/milestones", {"title": "2"})
        world.save()
        repo = world.state["repositories"][REPO]
        number = next(m["number"] for m in repo["milestones"] if m["title"] == "v1.2.0")
        self.assertEqual(number, 2)
        manifest = world.draft(n["root"])
        story = self.item("c", manifest)
        story["milestone"] = "2"
        story["milestone_change_reason"] = "reschedule"
        before = world.mutations()
        refused = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("ambig", refused.stderr.lower())
        self.assertEqual(world.mutations(), before)
        story["milestone"] = "v1.2.0"
        story["delivery"]["release"] = "v1.2.0"
        world.apply(manifest)
        self.assertEqual(world.issue(n["c"])["milestone"], number)
        again = world.draft(n["root"])
        original = next(m["number"] for m in world.state["repositories"][REPO]["milestones"] if m["title"] == "v1.1.0")
        story = self.item("c", again)
        story["milestone"] = original
        story["delivery"]["release"] = "v1.1.0"
        story["milestone_change_reason"] = "restore schedule"
        world.apply(again)
        self.assertEqual(world.issue(n["c"])["milestone"], original)

    def test_stale_and_legacy_plans_never_restore_a_newer_assignment(self) -> None:
        world, n = self.world, self.n
        for title in ("v1.2.0", "v1.3.0"):
            result = world.awa("release", "plan", title, "--repo", REPO)
            self.assertEqual(result.returncode, 0, result.stderr)
        repo = world.state["repositories"][REPO]
        target = next(m["number"] for m in repo["milestones"] if m["title"] == "v1.2.0")
        current = next(m["number"] for m in repo["milestones"] if m["title"] == "v1.3.0")
        stale = world.draft(n["root"])
        story = self.item("c", stale)
        story["milestone"] = target
        story["milestone_change_reason"] = "reschedule"
        world.issue(n["c"])["milestone"] = current
        world.save()
        before = world.mutations()
        refused = world.reconcile("--manifest", str(world.write_manifest(stale)), "--apply")
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(world.mutations(), before)
        self.assertEqual(world.issue(n["c"])["milestone"], current)
        legacy = copy.deepcopy(stale)
        legacy["observed"][str(n["c"])].pop("Milestone")
        result = world.reconcile("--manifest", str(world.write_manifest(legacy)), "--apply")
        self.assertIn(result.returncode, (0, 2), result.stderr)
        self.assertEqual(world.issue(n["c"])["milestone"], current)

    def test_done_delivery_evidence_survives_later_milestone_rename(self) -> None:
        world, n = self.world, self.n
        self.publish()
        closed = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(closed.returncode, 0, closed.stderr)
        issue = world.issue(n["a"])
        delivered = "Delivered: https://github.com/acme/vox/releases/tag/v1.1.0"
        self.assertIn(delivered, issue["body"])
        milestone = next(m for m in world.state["repositories"][REPO]["milestones"] if m["title"] == "v1.1.0")
        number = milestone["number"]
        milestone["title"] = "v1.1.1"
        world.save()
        fresh = world.draft(n["root"])
        story = self.item("a", fresh)
        self.assertEqual(story["milestone"], number)
        self.assertEqual(story["delivery"]["release"], "v1.1.0")
        world.apply(fresh)
        self.assertEqual(world.issue(n["a"])["milestone"], number)
        self.assertIn("Delivery: release v1.1.0", world.issue(n["a"])["body"])
        self.assertIn(delivered, world.issue(n["a"])["body"])

    def decide_wont_do(self, reason: str | None = "the README already covers sync") -> tuple[dict, dict]:
        decision = sim.add_comment(
            self.world.state, REPO, self.n["c"],
            f"{marker(f'{REPO}:ADR-30:c', 'decision', 'dana')}\n"
            "Decision: we won't write separate sync docs; the README already covers sync.", login="dana",
        )
        manifest = self.world.draft(self.n["root"])
        story = self.item("c", manifest)
        story["work_phase"] = "Won't do"
        story["evidence"] = {"decision": {
            "ref": decision["html_url"], "work_key": story["work_key"], "requirement": story["work_key"],
            "author": "dana", **({"reason": reason} if reason else {}),
        }}
        return manifest, decision

    def test_wont_do_closes_as_not_planned_and_leaves_the_release(self) -> None:
        world, n = self.world, self.n
        manifest, _ = self.decide_wont_do(reason=None)
        refused = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("evidence.decision needs reason: why it won't be done", refused.stderr)

        manifest, decision = self.decide_wont_do()
        receipt = world.apply(manifest)
        self.assertTrue(receipt["verified"])
        issue = world.issue(n["c"])
        self.assertEqual((issue["state"], issue["state_reason"]), ("closed", "not_planned"))
        self.assertIn(f"Won't do: the README already covers sync (decided by @dana: {decision['html_url']})", issue["body"])
        self.assertNotIn("Release: v1.1.0", issue["body"])
        self.assertTrue(any(
            "Release target moved from v1.1.0 to no release: won't do: the README already covers sync" in c["body"]
            for c in issue["comments"]
        ))
        page = sim.render_milestone(world.state, REPO, "v1.1.0")
        self.assertEqual(page["open"], [], "won't-do work no longer holds the release open")
        self.assertEqual(page["closed"], sorted([n["a"], n["b"]]))
        self.assertEqual(page["progress"], 100)
        self.assertEqual(world.board(self.board)["Won't do"], [n["c"]])
        self.assertEqual(world.value(self.board, n["root"], "Progress"), "0/4 Done · 1 won't do")
        dry = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))))
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], [])

        self.publish()
        closed = self.close()
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertNotIn(n["c"], json.loads(closed.stdout)["delivered"])
        issue = world.issue(n["c"])
        self.assertEqual((issue["state"], issue["state_reason"]), ("closed", "not_planned"))
        notes = world.state["repositories"][REPO]["releases"][-1]["body"]
        self.assertNotIn("Sync docs", notes)

    def test_taking_a_story_back_from_wont_do_reopens_it(self) -> None:
        world, n = self.world, self.n
        world.apply(self.decide_wont_do()[0])
        back = world.draft(n["root"])
        self.set_story("c", "Executing", {"kind": "release", "release": "v1.1.0"}, back)
        world.apply(back)
        issue = world.issue(n["c"])
        self.assertEqual(issue["state"], "open")
        self.assertNotIn("Won't do:", issue["body"])
        self.assertTrue(any(
            "Reopened: this story went back to Executing after it was marked won't do." in c["body"]
            for c in issue["comments"]
        ))
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["open"], [n["c"]])
        self.assertEqual(world.board(self.board)["Executing"], [n["c"]])

    def test_a_board_made_before_wont_do_gets_the_column_and_nothing_else(self) -> None:
        world, n = self.world, self.n
        phase = sim.field_by_name(world.project(self.board), "Work phase")
        phase["options"] = [o for o in phase["options"] if o["name"] != "Won't do"]
        world.save()
        views = [(v["id"], v["name"]) for v in world.project(self.board)["views"]]
        bodies = {i["number"]: i["body"] for i in world.state["repositories"][REPO]["issues"]}
        manifest = world.draft(n["root"])
        dry = world.reconcile("--manifest", str(world.write_manifest(manifest)))
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], ["add options to field Work phase: Won't do"])
        receipt = world.apply(manifest)
        self.assertEqual(receipt["applied_mutations"], ["add options to field Work phase: Won't do"])
        self.assertEqual([(v["id"], v["name"]) for v in world.project(self.board)["views"]], views)
        self.assertEqual({i["number"]: i["body"] for i in world.state["repositories"][REPO]["issues"]}, bodies)
        self.assertEqual(world.board(self.board)["Executing"], [n["c"]])

    def test_a_big_release_close_writes_each_issue_once_and_reports_progress(self) -> None:
        world, n = self.world, self.n
        stories = []
        for index in range(12):
            number = sim.add_issue(world.state, REPO, f"Sync shard {index}", work_key=f"{REPO}:ADR-30:shard-{index}", parent=n["root"])
            n[f"sha_shard{index}"] = sim.add_commit(world.state, REPO, f"Sync shard {index}\n\nWork-item: #{number}")
            n[f"shard{index}"] = number
            stories.append(number)
        world.save()
        manifest = world.draft(n["root"])
        for index in range(12):
            self.set_story(f"shard{index}", "Release ready", {"kind": "release", "release": "v1.1.0"}, manifest)
        world.apply(manifest)
        self.publish()
        start = len(world.reload()["calls"])
        closed = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertIn("awa: issues 10/", closed.stderr)
        writes = [c["endpoint"] for c in world.reload()["calls"][start:] if c["method"] == "PATCH" and "/issues/" in c["endpoint"]]
        for number in stories:
            self.assertEqual(writes.count(f"repos/{REPO}/issues/{number}"), 1, f"#{number} is written once")
            issue = world.issue(number)
            self.assertEqual((issue["state"], issue["state_reason"]), ("closed", "completed"))
            self.assertNotIn("awaiting-release", issue["labels"])
            self.assertIn("Delivered: https://github.com/acme/vox/releases/tag/v1.1.0", issue["body"])

    def logged_writes(self) -> int:
        log = self.world.path / "state" / "agent-work-accountability" / "writes" / f"github.com_{self.world.state['login'].casefold()}.log"
        return len(log.read_text().split()) if log.exists() else 0

    def test_the_write_estimate_matches_what_a_run_writes(self) -> None:
        world, n = self.world, self.n
        for index in range(30):
            sim.add_issue(world.state, REPO, f"Sync task {index}", work_key=f"{REPO}:ADR-30:task-{index}", parent=n["root"])
        world.save()
        manifest = world.draft(n["root"])
        for item in manifest["items"]:
            if item["work_key"].startswith(f"{REPO}:ADR-30:task-"):
                item["delivery"] = {"kind": "release", "release": "v1.3.0"}
                item["milestone"] = "v1.3.0"
                item["blocked_by"] = [f"{REPO}:ADR-30:a"]
        story = self.item("c", manifest)
        story["milestone_change_reason"] = "scope cut"
        story["delivery"]["release"] = story["milestone"] = "v1.2.0"
        path = str(world.write_manifest(manifest))
        estimate = json.loads(world.reconcile("--manifest", path).stdout)["estimated_writes"]
        before = self.logged_writes()
        receipt = world.apply(manifest)
        actual = self.logged_writes() - before
        self.assertEqual(receipt["estimated_writes"], estimate)
        self.assertGreaterEqual(estimate, actual, "the estimate never undercounts")
        self.assertLessEqual(estimate, actual + 5, "batched writes are not counted one by one")

    def test_a_run_that_would_pass_the_hourly_write_limit_stops_before_writing(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        self.set_story("c", "Acceptance", {"kind": "release", "release": "v1.1.0"}, manifest)
        path = str(world.write_manifest(manifest))
        os.environ["WORK_ACCOUNTABILITY_HOURLY_WRITES"] = "20"  # setUp already made more writes than this
        try:
            dry = world.reconcile("--manifest", path)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertTrue(any(note.startswith("write budget: GitHub write limit: applying this needs about")
                                for note in json.loads(dry.stdout)["notes"]))
            before = world.mutations()
            refused = world.reconcile("--manifest", path, "--apply")
            self.assertEqual(refused.returncode, 75)
            self.assertIn("GitHub write limit: this run needs about", refused.stderr)
            self.assertRegex(refused.stderr, r"Run it at \d\d:\d\d UTC or later")
            self.assertIn("Nothing was written", refused.stderr)
            self.assertEqual(world.mutations(), before)
            self.publish()
            close = self.close("--move-open-to", "v1.2.0")
            self.assertEqual(close.returncode, 75)
            self.assertIn("GitHub write limit: closing v1.1.0 needs about", close.stderr)
            self.assertEqual(world.mutations(), before)
            os.environ["WORK_ACCOUNTABILITY_HOURLY_WRITES"] = "45o"
            typo = world.reconcile("--manifest", path, "--apply")
            self.assertEqual(typo.returncode, 2)
            self.assertIn("WORK_ACCOUNTABILITY_HOURLY_WRITES must be a positive whole number, not '45o'", typo.stderr)
            self.assertEqual(world.mutations(), before)
        finally:
            del os.environ["WORK_ACCOUNTABILITY_HOURLY_WRITES"]
        world.apply(manifest)
        self.assertEqual(world.board(self.board)["Acceptance"], [n["c"]])
        self.assertEqual(self.close("--move-open-to", "v1.2.0").returncode, 0)

    def test_a_board_from_before_the_hierarchy_fix_gets_filters_in_place(self) -> None:
        world, n = self.world, self.n
        project = world.project(self.board)
        for view in project["views"]:
            if view["name"] in ("By section", "By release"):
                view["filter"] = None  # as 0.10.6 and earlier made them
        before = {v["name"]: v["number"] for v in project["views"]}
        next(v for v in project["views"] if v["name"] == "By release")["name"] = "Releases"  # renamed by a person
        world.save()
        # What people saw: every story folded under the root epic.
        self.assertEqual(list(world.board(self.board, "Releases")), ["No Milestone"])
        self.assertEqual(world.board(self.board, "Releases")["No Milestone"][0], n["root"])
        manifest = world.draft(n["root"])
        dry = json.loads(world.reconcile("--manifest", str(world.write_manifest(manifest))).stdout)
        self.assertEqual(sorted(dry["planned_mutations"]), sorted([
            f"filter By release #{before['By release']} to stories, so GitHub's hierarchy cannot fold them under the root",
            f"filter By section #{before['By section']} to stories, so GitHub's hierarchy cannot fold them under the root",
        ]))
        receipt = world.apply(manifest)
        self.assertEqual(sorted(receipt["applied_mutations"]), sorted(dry["planned_mutations"]))
        after = {v["name"]: v["number"] for v in world.project(self.board)["views"]}
        self.assertEqual(after["Releases"], before["By release"], "links keep working")
        self.assertEqual(after["By section"], before["By section"])
        groups = world.board(self.board, "Releases")
        self.assertEqual(groups["v1.1.0"], [n["a"], n["b"], n["c"]])
        self.assertNotIn(n["root"], [row for rows in groups.values() for row in rows])
        self.assertNotIn(n["root"], [row for rows in world.board(self.board, "By section").values() for row in rows])

    def test_a_card_people_add_does_not_stop_the_run(self) -> None:
        world, n = self.world, self.n
        typo = sim.add_issue(world.state, REPO, "Fix a typo in the README")  # not managed by awa
        project = world.project(self.board)
        card = sim.add_item(world.state, project, REPO, typo)
        phase = sim.field_by_name(project, "Work phase")
        card["values"][phase["id"]] = next(o["id"] for o in phase["options"] if o["name"] == "Executing")
        world.save()
        receipt = world.apply(world.draft(n["root"]))
        self.assertTrue(receipt["verified"])
        self.assertIn(typo, world.board(self.board, "By release")["No Milestone"])

    def test_a_table_people_made_with_awas_name_is_not_taken_over(self) -> None:
        world, n = self.world, self.n
        project = world.project(self.board)
        mine = next(v for v in project["views"] if v["name"] == "By release")
        copy_view = dict(mine, id=f"PVTV_{sim.next_id(world.state)}", number=99, filter="label:urgent", position=len(project["views"]))
        project["views"].append(copy_view)
        world.save()
        refused = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))), "--apply")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("an unrecorded view named 'By release' (#99) is not the managed release table", refused.stderr)
        self.assertIn(99, [v["number"] for v in world.project(self.board)["views"]])

    def test_many_other_status_posts_do_not_cause_a_duplicate(self) -> None:
        world, n = self.world, self.n
        project = world.project(self.board)
        for index in range(60):
            project["status_updates"].append({
                "id": f"PVTSU_x{index}", "status": "ON_TRACK", "body": f"Standup note {index}",
                "createdAt": f"2026-10-02T{index // 60:02d}:{index % 60:02d}:00Z", "creator": {"login": "dana"},
            })
        world.save()
        world.apply(world.draft(n["root"]))
        mine = [u for u in world.project(self.board)["status_updates"] if "work-accountability:status" in u["body"]]
        self.assertEqual(len(mine), 1, "awa found its own post past the first page")

    def test_planned_delivery_from_an_extraction_lands_in_its_release(self) -> None:
        world, n = self.world, self.n
        key = f"{REPO}:ADR-30:metrics"
        story = sim.add_issue(world.state, REPO, "Sync metrics", parent=n["root"], body=(
            "<!-- work-accountability:begin -->\n"
            f"<!-- work-accountability:key {key} -->\n"
            "Storage profile: `project-fields`\n"
            "Delivery boundary: Shipped with the next sync engine release.\n"
            "Planned delivery: release v1.2.0\n"
            "<!-- work-accountability:end -->\n"
        ))
        world.save()
        draft = world.reconcile("--draft", "--repo", REPO, "--root", str(n["root"]))
        item = next(i for i in json.loads(draft.stdout)["items"] if i["number"] == story)
        self.assertEqual(item["milestone"], "v1.2.0")
        self.assertEqual(item["delivery"], {"kind": "release", "release": "v1.2.0"}, "no guessing from the boundary text")
        self.assertNotIn("proposed delivery from boundary text", draft.stderr)
        world.apply(json.loads(draft.stdout))
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.2.0")["open"], [story])
        self.assertIn("Delivery: release v1.2.0", world.issue(story)["body"])
        # The plan later says v1.3.0: awa keeps what it recorded and says so.
        record = world.issue(story)
        record["body"] = record["body"].replace("Planned delivery: release v1.2.0", "Planned delivery: release v1.3.0")
        world.save()
        again = world.reconcile("--draft", "--repo", REPO, "--root", str(n["root"]))
        item = next(i for i in json.loads(again.stdout)["items"] if i["number"] == story)
        self.assertEqual(item["delivery"]["release"], "v1.2.0")
        self.assertIn(f"#{story}: its `Planned delivery: release v1.3.0` line disagrees with awa's record `release v1.2.0`", again.stderr)
        # A board from before awa recorded deliveries has only `Release:`; that record wins, with the same note.
        record = world.issue(story)
        record["body"] = record["body"].replace("Delivery: release v1.2.0\n", "")
        world.save()
        older = world.reconcile("--draft", "--repo", REPO, "--root", str(n["root"]))
        item = next(i for i in json.loads(older.stdout)["items"] if i["number"] == story)
        self.assertEqual(item["delivery"], {"kind": "release", "release": "v1.2.0"})
        self.assertIn(f"#{story}: its `Planned delivery: release v1.3.0` line disagrees with awa's record `release v1.2.0`", older.stderr)
        # A hand-typed, unreadable Delivery line is named, not silently replaced.
        record = world.issue(story)
        record["body"] = record["body"].replace("Release: v1.2.0", "Delivery: shipped tuesday\nRelease: v1.2.0")
        world.save()
        shown = world.awa("status", "--evidence", str(story), "--repo", REPO)
        self.assertIn("Planned delivery: release v1.3.0", shown.stdout)
        # An unreadable Planned delivery line is named, and awa falls back to its record.
        record = world.issue(story)
        record["body"] = record["body"].replace("Planned delivery: release v1.3.0", "Planned delivery: soon")
        world.save()
        unreadable = world.reconcile("--draft", "--repo", REPO, "--root", str(n["root"]))
        self.assertIn(f"#{story}: cannot read `Planned delivery: soon`; write release TAG, release next, merge or other", unreadable.stderr)
        self.assertEqual(next(i for i in json.loads(unreadable.stdout)["items"] if i["number"] == story)["delivery"]["release"], "v1.2.0")
        record = world.issue(story)
        record["body"] = record["body"].replace("Planned delivery: soon", "Planned delivery: release v1.3.0")
        world.save()
        typo = world.reconcile("--draft", "--repo", REPO, "--root", str(n["root"]))
        self.assertIn(f"#{story}: cannot read awa's `Delivery: shipped tuesday` record; the next apply rewrites it", typo.stderr)
        self.assertIn(f"#{story}: its `Planned delivery: release v1.3.0` line disagrees with awa's record `release v1.2.0`", typo.stderr)

    def test_section_headers_read_as_words_on_older_boards(self) -> None:
        world, n = self.world, self.n
        section = sim.field_by_name(world.project(self.board), "Section")
        for option in section["options"]:
            option["description"] = "work-accountability:section " + option["description"].split("work-accountability:section ")[1].rstrip(")")
        world.save()
        manifest = world.draft(n["root"])
        dry = json.loads(world.reconcile("--manifest", str(world.write_manifest(manifest))).stdout)
        self.assertEqual(dry["planned_mutations"], ["update section progress in the By section headers"])
        world.apply(manifest)
        descriptions = [o["description"] for o in sim.field_by_name(world.project(self.board), "Section")["options"]]
        self.assertEqual(descriptions, [f"0/5 Done · section managed by github-work-accountability (work-accountability:section {REPO}:ADR-30:general)"])
        again = json.loads(world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"])))).stdout)
        self.assertEqual(again["planned_mutations"], [])

    def test_the_status_post_stays_current_without_new_posts(self) -> None:
        world, n = self.world, self.n
        updates = lambda: world.project(self.board)["status_updates"]
        self.assertEqual(len(updates()), 1)
        first = updates()[0]
        self.assertEqual(first["status"], "ON_TRACK")
        self.assertIn("Progress: 0/5 Done", first["body"])
        manifest = world.draft(n["root"])
        self.set_story("c", "Acceptance", {"kind": "release", "release": "v1.1.0"}, manifest)
        self.set_story("d", "Executing", {"kind": "merge"}, manifest)
        dry = json.loads(world.reconcile("--manifest", str(world.write_manifest(manifest))).stdout)
        self.assertNotIn("update Project status text (ON_TRACK)", dry["planned_mutations"], "progress unchanged: no edit")
        self.publish()
        self.assertEqual(self.close("--move-open-to", "v1.2.0").returncode, 0)
        self.assertEqual(len(updates()), 1, "a progress change edits the post instead of adding one")
        self.assertIn("Progress: 3/5 Done", updates()[0]["body"])
        self.assertIn("Open release milestones: v1.2.0", updates()[0]["body"])
        header = sim.field_by_name(world.project(self.board), "Section")["options"][0]["description"]
        self.assertTrue(header.startswith("3/5 Done · section managed by"), header)
        risky = world.draft(n["root"])
        self.item("c", risky)["health"] = "At risk"
        world.apply(risky)
        self.assertEqual([u["status"] for u in updates()], ["ON_TRACK", "AT_RISK"], "a status change is a new post")

    def test_release_status_names_a_stale_github_milestone_counter(self) -> None:
        world = self.world
        fine = json.loads(world.awa("release", "status", "v1.1.0", "--repo", REPO).stdout)
        self.assertEqual(fine["issues"], {"open": 1, "closed": 2})
        self.assertEqual(fine["notes"], [])
        milestone = next(m for m in world.state["repositories"][REPO]["milestones"] if m["title"] == "v1.1.0")
        milestone["counter"] = {"open_issues": 3, "closed_issues": 0}  # as awa 0.10.6-0.10.8 left it
        world.save()
        before = world.mutations()
        stale = world.awa("release", "status", "v1.1.0", "--repo", REPO)
        self.assertEqual(stale.returncode, 0, stale.stderr)
        report = json.loads(stale.stdout)
        self.assertEqual(report["issues"], {"open": 1, "closed": 2})
        self.assertEqual(report["notes"], [
            "GitHub's counter for milestone v1.1.0 shows 3 open and 0 closed, but the milestone holds 1 open and "
            "2 closed. GitHub's counter is stale: GitHub skips it when one request changes both an issue's state "
            "and its text, which awa 0.10.6-0.10.8 did when closing or reopening stories. The milestone's issue "
            "list and these figures are correct. GitHub recounts the milestone the next time an issue joins or "
            "leaves it."
        ])
        self.assertEqual(world.mutations(), before, "release status only reads")

    def test_status_lists_every_evidence_marker_old_and_new(self) -> None:
        world, n = self.world, self.n
        key = f"{REPO}:ADR-30:a"
        sim.add_comment(world.state, REPO, n["a"], "Verdict: accepted.\n\n<!-- work-accountability:event 2026-09-25-batch3 -->",
                        login="dana", created_at="2026-09-25T09:00:00Z")
        new = sim.add_comment(
            world.state, REPO, n["a"],
            f"Verdict: accepted.\n\n<!-- work-accountability:event key={key} event=verdict actor=dana time=2026-09-26T10:00:00Z -->",
            login="dana", created_at="2026-09-26T10:00:00Z",
        )
        sim.add_comment(world.state, REPO, n["a"], "Looks good to me.", login="erin")
        shown = world.awa("status", "--evidence", str(n["a"]), "--repo", REPO)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        out = shown.stdout
        self.assertIn(f"#{n['a']} Sync core (closed as completed, milestone v1.1.0)", out)
        self.assertIn("Release: v1.1.0", out)
        self.assertIn("comments with work-accountability markers: 2", out)
        self.assertIn("@dana event 2026-09-25-batch3 (old form: no key= or event=)", out)
        self.assertIn("@dana event event=verdict actor=dana time=2026-09-26T10:00:00Z", out)
        self.assertIn(new["html_url"], out)
        self.assertNotIn("Looks good to me", out)
        self.assertIn("evidence in manifests this machine applied:", out)
        self.assertIn("    verdict: ", out)
        as_json = json.loads(world.awa("status", "--evidence", str(n["a"]), "--repo", REPO, "--json").stdout)
        self.assertEqual([m["markers"][0]["form"] for m in as_json["marker_comments"]], ["id", "key=value"])
        self.assertEqual(as_json["marker_comments"][1]["markers"][0]["fields"]["event"], "verdict")
        self.assertIn("integration", as_json["recorded_evidence"])

    def test_status_reports_the_installed_awa_version(self) -> None:
        status = self.world.awa("status", "--repo", REPO, "--json")
        self.assertEqual(status.returncode, 0, status.stderr)
        report = json.loads(status.stdout)
        skill = (ROOT / "skills/github-work-accountability/SKILL.md").read_text()
        self.assertIn(f'version: "{report["awa_version"]}"', skill)
        self.assertRegex(report["awa_revision"], r"^([0-9a-f]{40}|unversioned)$")
        self.assertTrue(report["managed"])

    def test_done_declared_release_must_match_delivery_evidence_not_schedule(self) -> None:
        world, n = self.world, self.n
        self.publish()
        manifest = world.draft(n["root"])
        story = self.item("a", manifest)
        story["work_phase"] = "Done"
        story["delivery"]["release"] = "v1.2.0"  # not published
        story["evidence"]["delivery"] = {
            "ref": f"https://github.com/{REPO}/releases/tag/v1.1.0",
            "work_key": story["work_key"],
            "requirement": story["evidence"]["integration"]["requirement"],
            "candidate": story["evidence"]["candidate"]["ref"],
            "release": "v1.1.0",
        }
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn("evidence.delivery.release", result.stderr)
        self.assertEqual(world.mutations(), before)
        self.assertNotIn("Delivered:", world.issue(n["a"])["body"])

    def test_release_close_rejects_same_destination_by_number(self) -> None:
        world, n = self.world, self.n
        self.publish()
        milestone = next(m for m in world.state["repositories"][REPO]["milestones"] if m["title"] == "v1.1.0")
        before = world.mutations()
        result = self.close("--move-open-to", str(milestone["number"]))
        self.assertEqual(result.returncode, 2)
        self.assertIn("different", result.stderr.lower())
        self.assertEqual(world.mutations(), before)
        self.assertEqual(world.issue(n["c"])["milestone"], milestone["number"])
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["state"], "open")

    def test_release_close_retains_numeric_identity_for_numeric_title(self) -> None:
        world = self.world
        result = world.awa("release", "plan", "v1.2.0", "--repo", REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        numeric = sim.rest(world.state, "POST", f"repos/{REPO}/milestones", {"title": "2"})
        self.assertEqual(numeric["number"], 3)
        # Keep the unrelated "next" story out of this release.
        world.issue(self.n["e"])["milestone"] = 1
        sim.add_tag(world.state, REPO, "2")
        sim.add_release(world.state, REPO, "2", published_at="2026-09-20T12:00:00Z")
        world.save()
        result = world.awa("release", "close", "3", "--repo", REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["verified"])
        repo = world.state["repositories"][REPO]
        self.assertEqual(sim.milestone_by_number(repo, 3)["state"], "closed")
        self.assertEqual(sim.milestone_by_number(repo, 2)["state"], "open")

    def test_release_close_excludes_a_story_delivered_in_an_earlier_release(self) -> None:
        world, n = self.world, self.n
        self.publish()
        first = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(first.returncode, 0, first.stderr)
        repo = world.state["repositories"][REPO]
        later = next(m["number"] for m in repo["milestones"] if m["title"] == "v1.2.0")
        world.issue(n["a"])["milestone"] = later
        world.issue(n["c"])["milestone"] = None
        world.save()
        fresh = world.draft(n["root"])
        self.assertEqual(self.item("a", fresh)["delivery"]["release"], "v1.1.0")
        world.apply(fresh)
        sim.add_tag(world.state, REPO, "v1.2.0")
        sim.add_release(world.state, REPO, "v1.2.0", published_at="2026-09-21T12:00:00Z", body="Later release")
        world.save()
        result = world.awa("release", "close", "v1.2.0", "--repo", REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertTrue(receipt["verified"])
        self.assertNotIn(n["a"], receipt["delivered"])
        notes = next(r["body"] for r in world.state["repositories"][REPO]["releases"] if r["tag_name"] == "v1.2.0")
        self.assertNotIn(f"#{n['a']}", notes)
        self.assertIn("Delivery: release v1.1.0", world.issue(n["a"])["body"])
        self.assertIn("Delivered: https://github.com/acme/vox/releases/tag/v1.1.0", world.issue(n["a"])["body"])

    def test_open_root_epic_blocks_close_even_with_move_open(self) -> None:
        world, n = self.world, self.n
        milestone = next(m["number"] for m in world.state["repositories"][REPO]["milestones"]
                         if m["title"] == "v1.1.0")
        world.issue(n["root"])["milestone"] = milestone
        world.save()
        self.publish()
        status = world.awa("release", "status", "v1.1.0", "--repo", REPO)
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn(n["root"], [member["number"] for member in json.loads(status.stdout)["members"]])
        before = world.mutations()
        for extra in ((), ("--move-open-to", "v1.2.0")):
            with self.subTest(extra=extra):
                refused = self.close(*extra)
                self.assertEqual(refused.returncode, 2)
                self.assertTrue(any(f"#{n['root']}" in line and "open" in line.lower()
                                    for line in refused.stderr.splitlines()), refused.stderr)
                self.assertEqual(world.mutations(), before)
                self.assertEqual(world.issue(n["root"])["milestone"], milestone)
                self.assertEqual(world.issue(n["c"])["milestone"], milestone)
                self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["state"], "open")

    def test_unmanaged_milestone_member_blocks_close_even_with_move_open(self) -> None:
        world = self.world
        milestone = next(m["number"] for m in world.state["repositories"][REPO]["milestones"]
                         if m["title"] == "v1.1.0")
        unmanaged = sim.add_issue(world.state, REPO, "Unmanaged release member")
        world.issue(unmanaged)["milestone"] = milestone
        world.save()
        self.publish()
        status = world.awa("release", "status", "v1.1.0", "--repo", REPO)
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertTrue(any(f"#{unmanaged}" in problem for problem in json.loads(status.stdout)["problems"]))
        before = world.mutations()
        for extra in ((), ("--move-open-to", "v1.2.0")):
            with self.subTest(extra=extra):
                refused = self.close(*extra)
                self.assertEqual(refused.returncode, 2)
                self.assertIn(f"#{unmanaged}", refused.stderr)
                self.assertIn("not a managed work item", refused.stderr)
                self.assertEqual(world.mutations(), before)
                self.assertEqual(world.issue(unmanaged)["milestone"], milestone)
                self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["state"], "open")

    def test_closing_a_release_delivers_its_stories(self) -> None:
        world, n = self.world, self.n
        refused = self.close()
        self.assertEqual(refused.returncode, 2)
        self.assertIn("v1.1.0 has no published GitHub Release yet", refused.stderr)
        self.publish(body="Highlights written by a person.")
        before = world.mutations()
        unfinished = self.close()
        self.assertEqual(unfinished.returncode, 2)
        self.assertIn(f"#{n['c']} is Executing, not Release ready or Done", unfinished.stderr)
        self.assertEqual(world.mutations(), before, "a refused close writes nothing")
        original = self.item("c", world.draft(n["root"]))
        phase, proof = original["work_phase"], copy.deepcopy(original["evidence"])
        self.assertEqual(phase, "Executing")
        self.assertTrue(proof)

        done = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        receipt = json.loads(done.stdout)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["delivered"], sorted([n["a"], n["b"], n["e"]]))
        self.assertEqual(receipt["moved"], [n["c"]])
        page = sim.render_milestone(world.state, REPO, "v1.1.0")
        self.assertEqual(page["state"], "closed")
        self.assertEqual(page["closed"], sorted([n["a"], n["b"], n["e"]]))
        self.assertEqual(page["open"], [])
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.2.0")["open"], [n["c"]])
        moved = self.item("c", world.draft(n["root"]))
        self.assertEqual(moved["work_phase"], phase)
        self.assertEqual(moved["evidence"], proof)
        self.assertEqual(world.issue(n["c"])["state"], "open")
        for name in ("a", "b", "e"):
            issue = world.issue(n[name])
            self.assertEqual((issue["state"], issue["state_reason"]), ("closed", "completed"))
            self.assertNotIn("awaiting-release", issue["labels"], "shipped work is no longer waiting")
            self.assertIn("Delivered: https://github.com/acme/vox/releases/tag/v1.1.0", issue["body"])
        notes = world.state["repositories"][REPO]["releases"][-1]["body"]
        self.assertTrue(notes.startswith("Highlights written by a person."))
        self.assertIn(f"- #{n['a']} Sync core", notes)
        self.assertIn(f"- #{n['e']} Sync retry", notes)
        self.assertEqual(world.board(self.board)["Done"], sorted([n["a"], n["b"], n["e"]]))
        again = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout)["applied_mutations"], [])
        dry = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))))
        self.assertEqual(json.loads(dry.stdout)["planned_mutations"], [])

    def test_a_story_that_falls_back_after_acceptance_reopens(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        story = self.item("a", manifest)
        story["work_phase"] = "Executing"  # the release check found a defect
        story["evidence"] = evidence(story["work_key"], "Executing", attempt="att-a-2")
        world.apply(manifest)
        issue = world.issue(n["a"])
        self.assertEqual(issue["state"], "open")
        self.assertNotIn("awaiting-release", issue["labels"])
        self.assertEqual(sum("went back to Executing after it was accepted" in c["body"] for c in issue["comments"]), 1)
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["closed"], [n["b"]])
        # An issue a person closed as not planned stays closed; awa only reports it.
        record = world.issue(n["c"])
        record["state"], record["state_reason"] = "closed", "not_planned"
        world.save()
        receipt = world.apply(world.draft(n["root"]))
        self.assertEqual(world.issue(n["c"])["state"], "closed")
        self.assertTrue(any(f"#{n['c']} is closed as not_planned" in note for note in receipt["notes"]))

    def test_existing_accepted_stories_close_on_the_next_run(self) -> None:
        world, n = self.world, self.n
        for name in ("a", "b"):  # as 0.10.1 left them: accepted but open
            record = world.issue(n[name])
            record["state"], record["state_reason"] = "open", None
            record["labels"] = [label for label in record["labels"] if label != "awaiting-release"]
        repo = world.state["repositories"][REPO]
        sim.recount(repo, next(m for m in repo["milestones"] if m["title"] == "v1.1.0"))  # as GitHub showed them
        world.save()
        dry = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))))
        planned = json.loads(dry.stdout)["planned_mutations"]
        self.assertIn(f"close #{n['a']} as completed (accepted)", planned)
        self.assertIn(f"label #{n['b']} awaiting-release", planned)
        world.apply(world.draft(n["root"]))
        self.assertEqual(sim.render_milestone(world.state, REPO, "v1.1.0")["progress"], 67)

    def test_next_stories_join_the_first_full_release_and_unknown_ones_block(self) -> None:
        world, n = self.world, self.n
        attribute = world.awa("release", "attribute", str(n["e"]), "--repo", REPO)
        self.assertEqual(json.loads(attribute.stdout)["status"], "pending")  # v1.0.1 is a tag without a Release
        self.publish()
        attribute = world.awa("release", "attribute", str(n["e"]), "--repo", REPO)
        self.assertEqual((json.loads(attribute.stdout)["status"], json.loads(attribute.stdout)["tag"]), ("released", "v1.1.0"))
        # A closed next story claims delivery; without a landing commit it cannot be attributed.
        record = world.issue(n["d"])
        record["body"] = record["body"].replace("Delivery: merge", "Delivery: release next")
        record["state"], record["state_reason"] = "closed", "completed"
        world.save()
        blocked = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(blocked.returncode, 2)
        self.assertIn(f"#{n['d']} (delivery: next) cannot be attributed: no Integration record", blocked.stderr)
        # An open next story that never landed has not shipped anywhere, so it does not block.
        record = world.issue(n["d"])
        record["state"], record["state_reason"] = "open", None
        world.save()
        closed = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertNotIn(f"#{n['d']}", closed.stderr)
        self.assertEqual(world.issue(n["d"])["state"], "open")
        self.assertIsNone(world.issue(n["d"]).get("milestone"))

    def test_a_merge_story_reaches_done_only_once_its_commit_is_on_main(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        story = self.set_story("d", "Done", {"kind": "merge"}, manifest)
        side = sim.add_commit(world.state, REPO, "unmerged work", branch="feature")
        world.save()
        story["evidence"]["integration"]["commit"] = side
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['d']}: integration commit {side[:12]} is not on main", result.stderr)
        story["evidence"]["integration"]["commit"] = str(n["sha_d"])
        world.apply(manifest)
        issue = world.issue(n["d"])
        self.assertEqual(issue["state"], "closed")
        self.assertIn(f"Delivered: https://github.com/{REPO}/commit/{n['sha_d']}", issue["body"])

    def test_a_named_pull_request_must_have_merged_as_the_landing_commit(self) -> None:
        world, n = self.world, self.n
        good = sim.add_pull(world.state, REPO, str(n["sha_d"]))
        other = sim.add_pull(world.state, REPO, str(n["sha_c"]))
        world.save()
        manifest = world.draft(n["root"])
        story = self.set_story("d", "Done", {"kind": "merge"}, manifest)
        story["evidence"]["integration"]["pr"] = f"https://github.com/{REPO}/pull/{other}"
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"pull/{other} is not merged as {str(n['sha_d'])[:12]}", result.stderr)
        story["evidence"]["integration"]["pr"] = f"https://github.com/{REPO}/pull/{good}"
        world.apply(manifest)
        self.assertIn(f"Integration: {n['sha_d']} via https://github.com/{REPO}/pull/{good}", world.issue(n["d"])["body"])

    def test_integration_must_name_the_accepted_candidate(self) -> None:
        world, n = self.world, self.n
        manifest = world.draft(n["root"])
        self.item("a", manifest)["evidence"]["integration"]["candidate"] = "https://example.invalid/other"
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn("integration.candidate must equal the accepted candidate", result.stderr)

    def test_github_dropping_a_milestone_change_is_reported(self) -> None:
        world, n = self.world, self.n
        world.state["no_push"] = True
        manifest = world.draft(n["root"])
        story = self.item("c", manifest)
        story["milestone"] = "v1.2.0"
        story["delivery"]["release"] = "v1.2.0"
        story["milestone_change_reason"] = "deferred"
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn("drops milestone changes silently when the account lacks push access", result.stderr)

    def test_close_needs_evidence_from_the_machine_that_applied_it(self) -> None:
        world = self.world
        self.publish()
        shutil.rmtree(world.path / "state" / "agent-work-accountability" / "pending")
        before = world.mutations()
        result = self.close("--move-open-to", "v1.2.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("this machine has no candidate/integration evidence", result.stderr)
        self.assertEqual(world.mutations(), before)

    def test_a_release_is_not_a_planning_document(self) -> None:
        world = World()
        try:
            root = sim.add_issue(world.state, REPO, "v0.2.10 release", work_key=f"{REPO}:REL-0.2.10")
            sim.add_issue(world.state, REPO, "Fix", work_key=f"{REPO}:REL-0.2.10:fix", parent=root)
            world.save()
            result = world.reconcile("--manifest", str(world.write_manifest(world.draft(root))), "--apply")
            self.assertEqual(result.returncode, 2)
            self.assertIn("looks like a release, not a planning document", result.stderr)
            self.assertEqual(world.state["projects"], [])
        finally:
            world.close()

    def test_a_crash_during_close_resumes_to_the_same_result(self) -> None:
        self.publish()
        total_world = World()
        try:
            pass
        finally:
            total_world.close()

        def run(crash_at: int | None) -> tuple[dict, str | None]:
            world = World()
            try:
                case = ReleaseMilestoneTest("test_planned_stories_land_in_the_release_milestone")
                case.world = world
                case.n = release_document(world)
                world.awa("release", "plan", "v1.1.0", "--repo", REPO)
                case.manifest = world.draft(case.n["root"])
                case.set_story("a", "Release ready", {"kind": "release", "release": "v1.1.0"})
                case.set_story("b", "Release ready", {"kind": "release", "release": "v1.1.0"})
                case.set_story("e", "Release ready", {"kind": "release", "release": "next"})
                world.apply(case.manifest)
                case.publish()
                world.state["write_calls"] = 0
                world.state["crash_at"] = crash_at
                first = world.awa("release", "close", "v1.1.0", "--repo", REPO)
                if crash_at is not None:
                    if first.returncode == 0 and world.state.get("crash_at") is not None:
                        return {}, None  # fewer writes than crash_at
                    second = world.awa("release", "close", "v1.1.0", "--repo", REPO)
                    if second.returncode != 0:
                        return {}, f"write {crash_at}: {second.stderr}"
                outcome = {
                    "milestone": sim.render_milestone(world.state, REPO, "v1.1.0"),
                    "issues": {k: world.issue(case.n[k])["state"] for k in ("a", "b", "e")},
                    "notes": world.state["repositories"][REPO]["releases"][-1]["body"],
                    "comments": {k: len(world.issue(case.n[k])["comments"]) for k in ("a", "b", "e")},
                }
                return outcome, None
            finally:
                world.close()

        expected, problem = run(None)
        self.assertIsNone(problem)
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            results = list(pool.map(run, range(1, 40)))
        failures = [problem for outcome, problem in results if problem]
        failures += [f"crash {i + 1}: {outcome}" for i, (outcome, problem) in enumerate(results) if outcome and outcome != expected]
        self.assertEqual(failures, [], "\n".join(failures))


class DependencyStatusBackfillTest(unittest.TestCase):
    """Blocked-by links, status posts, release branches, and backfilling past releases."""

    def setUp(self) -> None:
        self.world = World()
        self.n = release_document(self.world)
        self.world.awa("release", "plan", "v1.1.0", "--repo", REPO)

    def tearDown(self) -> None:
        self.world.close()

    def key(self, name: str) -> str:
        return f"{REPO}:ADR-30:{name}"

    def draft(self) -> dict:
        return self.world.draft(self.n["root"])

    def item(self, manifest: dict, name: str) -> dict:
        return next(i for i in manifest["items"] if i["number"] == self.n[name])

    def test_blocked_by_links_follow_the_manifest_and_keep_peoples_links(self) -> None:
        world, n = self.world, self.n
        manifest = self.draft()
        self.item(manifest, "c")["blocked_by"] = [self.key("a")]
        self.item(manifest, "c")["health"] = "Blocked"
        receipt = world.apply(manifest)
        self.assertEqual(world.issue(n["c"])["blocked_by"], [n["a"]])
        self.assertIn(f"Blocked by: #{n['a']}", world.issue(n["c"])["body"])
        self.assertIn(f"block #{n['c']} by #{n['a']}", receipt["applied_mutations"])
        # Someone adds another blocker in GitHub; awa keeps it and says so.
        world.issue(n["c"])["blocked_by"].append(n["b"])
        world.save()
        manifest = self.draft()
        self.item(manifest, "c")["blocked_by"] = []
        self.item(manifest, "c")["health"] = "On track"
        receipt = world.apply(manifest)
        self.assertEqual(world.issue(n["c"])["blocked_by"], [n["b"]])
        self.assertTrue(any(f"#{n['c']} is also blocked by #{n['b']} (added outside awa; kept)" in note for note in receipt["notes"]))
        self.assertTrue(any(f"#{n['c']} is On track but blocked by open #{n['b']}" in note for note in receipt["notes"]))

    def test_blocked_needs_an_open_blocker_or_a_reason(self) -> None:
        world, n = self.world, self.n
        manifest = self.draft()
        self.item(manifest, "d")["health"] = "Blocked"
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"#{n['d']} is Blocked but has no open blocked-by issue; add blocked_by or blocked_reason", result.stderr)
        self.assertEqual(world.mutations(), before)
        self.item(manifest, "d")["blocked_reason"] = "waiting on the vendor's API keys"
        world.apply(manifest)
        self.assertIn("Blocked reason: waiting on the vendor's API keys", world.issue(n["d"])["body"])
        again = self.draft()
        self.assertEqual(self.item(again, "d")["blocked_reason"], "waiting on the vendor's API keys")

    def test_status_posts_only_when_the_document_status_changes(self) -> None:
        world, n = self.world, self.n
        receipt = world.apply(self.draft())
        updates = world.project(receipt["project_number"])["status_updates"]
        self.assertEqual([u["status"] for u in updates], ["ON_TRACK"])
        self.assertIn("Progress: 0/5 Done", updates[0]["body"])
        world.apply(self.draft())
        self.assertEqual(len(world.project(receipt["project_number"])["status_updates"]), 1)
        manifest = self.draft()
        self.item(manifest, "a")["health"] = "At risk"
        world.apply(manifest)
        statuses = [u["status"] for u in world.project(receipt["project_number"])["status_updates"]]
        self.assertEqual(statuses, ["ON_TRACK", "AT_RISK"])

    def test_a_story_on_a_release_branch_ships_when_the_release_contains_it(self) -> None:
        world, n = self.world, self.n
        landed = sim.add_commit(world.state, REPO, f"Sync core\n\nWork-item: #{n['a']}", branch="integrate/v1.1.0")
        world.save()
        manifest = self.draft()
        story = self.item(manifest, "a")
        story["work_phase"] = "Release ready"
        story["delivery"] = {"kind": "release", "release": "v1.1.0"}
        story["milestone"] = "v1.1.0"
        story["evidence"] = release_evidence(story["work_key"], "Release ready", landed, attempt="att-a")
        unbranched = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertEqual(unbranched.returncode, 2)
        self.assertIn(f"integration commit {landed[:12]} is not on main", unbranched.stderr)
        story["evidence"]["integration"]["branch"] = "integrate/v1.1.0"
        world.apply(manifest)
        self.assertIn(f"Integration: {landed} on integrate/v1.1.0", world.issue(n["a"])["body"])
        sim.add_tag(world.state, REPO, "v1.1.0")  # tagged on main, without the branch merged
        sim.add_release(world.state, REPO, "v1.1.0", published_at="2026-09-20T12:00:00Z")
        world.save()
        refused = world.awa("release", "close", "v1.1.0", "--repo", REPO)
        self.assertEqual(refused.returncode, 2)
        self.assertIn(f"#{n['a']}: v1.1.0 does not contain its landing commit {landed[:12]} (on integrate/v1.1.0; merge that branch first)", refused.stderr)

    def test_backfill_proposes_then_files_past_work_under_closed_milestones(self) -> None:
        world, n = self.world, self.n
        manifest = self.draft()
        story = self.item(manifest, "b")
        story["work_phase"] = "Done"
        story["delivery"] = {"kind": "merge"}
        story["evidence"] = release_evidence(story["work_key"], "Done", str(n["sha_b"]), attempt="att-b")
        world.apply(manifest)  # shipped earlier, recorded without a release
        sim.add_tag(world.state, REPO, "v1.0.2")
        sim.add_release(world.state, REPO, "v1.0.2", published_at="2026-09-10T12:00:00Z")
        closed_by_hand = world.issue(n["c"])
        closed_by_hand["state"], closed_by_hand["state_reason"] = "closed", "completed"
        world.save()
        before = world.mutations()
        proposed = world.awa("release", "backfill", "--repo", REPO)
        self.assertEqual(proposed.returncode, 0, proposed.stderr)
        report = json.loads(proposed.stdout)
        self.assertEqual(world.mutations(), before, "proposing writes nothing")
        self.assertIn({"issue": n["b"], "title": "Sync UI", "release": "v1.0.2"}, report["proposals"])
        self.assertTrue(any(u["issue"] == n["c"] and "no Integration record" in u["reason"] for u in report["unknown"]))
        accept = world.path / "accept.json"
        accept.write_text(json.dumps({"proposals": [p for p in report["proposals"] if p["issue"] == n["b"]]}))
        applied = world.awa("release", "backfill", "--repo", REPO, "--accept", str(accept))
        self.assertEqual(applied.returncode, 0, applied.stderr)
        page = sim.render_milestone(world.state, REPO, "v1.0.2")
        self.assertEqual((page["state"], page["closed"], page["open"]), ("closed", [n["b"]], []))
        self.assertIn("Release: v1.0.2", world.issue(n["b"])["body"])


class EpicClosingTest(unittest.TestCase):
    """awa closes an epic once all its stories are finished; workstream roots stay open."""

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        n = self.n = {}
        n["root"] = sim.add_issue(state, REPO, "ADR-12: Release hardening", work_key=f"{REPO}:ADR-12")
        n["general"] = sim.add_issue(state, REPO, "Write the threat model", work_key=f"{REPO}:ADR-12:threats", parent=n["root"])
        n["sec"] = sim.add_issue(state, REPO, "ADR-12 §2: Signing", work_key=f"{REPO}:ADR-12:S2", parent=n["root"])
        n["sub"] = sim.add_issue(state, REPO, "§2.1 Key custody", work_key=f"{REPO}:ADR-12:S2.1", parent=n["sec"])
        n["deep"] = sim.add_issue(state, REPO, "Rotate keys", work_key=f"{REPO}:ADR-12:S2.1:rotate", parent=n["sub"])
        n["sign"] = sim.add_issue(state, REPO, "Sign releases", work_key=f"{REPO}:ADR-12:S2:sign", parent=n["sec"])
        world.save()

    def tearDown(self) -> None:
        self.world.close()

    def set_phase(self, manifest: dict, number: int, phase: str) -> None:
        item = next(i for i in manifest["items"] if i["number"] == number)
        item["work_phase"] = phase
        item["evidence"] = evidence(item["work_key"], phase)

    def give_root_a_document(self) -> None:
        issue = self.world.issue(self.n["root"])
        issue["body"] = issue["body"].replace(
            "<!-- work-accountability:end -->",
            "Source: `docs/adr/ADR-12.md` at `abcdef1234567890abcdef1234567890abcdef12`\n<!-- work-accountability:end -->",
        )
        self.world.save()

    def plan(self) -> dict:
        world, n = self.world, self.n
        m = world.draft(n["root"])
        for number in (n["general"], n["deep"], n["sign"]):
            self.set_phase(m, number, "Done")
        return m

    def test_finished_section_and_sub_epics_close_but_a_workstream_root_stays_open(self) -> None:
        world, n = self.world, self.n
        m = world.draft(n["root"])
        self.set_phase(m, n["deep"], "Done")
        self.set_phase(m, n["sign"], "Done")
        self.set_phase(m, n["general"], "Executing")
        receipt = world.apply(m)
        self.assertTrue(receipt["verified"])
        self.assertEqual(world.issue(n["sub"])["state"], "closed")
        self.assertEqual(world.issue(n["sec"])["state"], "closed")
        self.assertEqual((world.issue(n["sec"])["state_reason"]), "completed")
        self.assertEqual(world.issue(n["root"])["state"], "open", "a workstream root stays open")
        self.assertIn(f"close epic #{n['sec']} (all stories finished)", receipt["applied_mutations"])
        # idempotent: a second run plans nothing
        again = world.reconcile("--manifest", str(world.write_manifest(world.draft(n["root"]))))
        self.assertEqual([m for m in json.loads(again.stdout)["planned_mutations"] if "epic" in m], [])

    def test_release_backfill_does_not_report_a_closed_epic_as_unrecorded_work(self) -> None:
        world, n = self.world, self.n
        world.apply(self.plan())
        self.assertEqual(world.issue(n["sec"])["state"], "closed")
        proposed = world.awa("release", "backfill", "--repo", REPO)
        self.assertEqual(proposed.returncode, 0, proposed.stderr)
        unknown = [u["issue"] for u in json.loads(proposed.stdout)["unknown"]]
        self.assertIn(n["sign"], unknown, "a closed story with no landing commit is still reported")
        for epic in (n["sec"], n["sub"]):
            self.assertNotIn(epic, unknown, "an epic never lands a commit of its own")

    def test_reopening_a_story_reopens_its_epic(self) -> None:
        world, n = self.world, self.n
        world.apply(self.plan())
        self.assertEqual(world.issue(n["sec"])["state"], "closed")
        back = world.draft(n["root"])
        self.set_phase(back, n["sign"], "Executing")
        self.set_phase(back, n["deep"], "Done")
        self.set_phase(back, n["general"], "Done")
        log = world.path / "state" / "agent-work-accountability" / "writes" / f"github.com_{world.state['login'].casefold()}.log"
        before = len(log.read_text().split()) if log.exists() else 0
        receipt = world.apply(back)
        actual = len(log.read_text().split()) - before
        self.assertGreaterEqual(receipt["estimated_writes"], actual, "the estimate counts the epic's reopen comment")
        sec = world.issue(n["sec"])
        self.assertEqual(sec["state"], "open")
        self.assertTrue(any("a story under this epic went back to an unfinished state" in c["body"] for c in sec["comments"]))
        self.assertEqual(world.issue(n["sub"])["state"], "closed", "the sub-epic, still all-done, stays closed")

    def test_the_root_issue_decides_even_when_the_manifest_was_drafted_before_it_was_bound(self) -> None:
        world, n = self.world, self.n
        manifest = self.plan()  # drafted while the root had no Source line
        self.give_root_a_document()
        world.apply(manifest)
        self.assertEqual(world.issue(n["root"])["state"], "closed")

    def test_a_document_root_closes_when_its_whole_tree_is_finished(self) -> None:
        world, n = self.world, self.n
        self.give_root_a_document()
        world.apply(self.plan())
        self.assertEqual(world.issue(n["root"])["state"], "closed")
        self.assertEqual(world.issue(n["root"])["state_reason"], "completed")
        # a story reopens -> the whole chain reopens
        back = world.draft(n["root"])
        self.set_phase(back, n["deep"], "Executing")
        self.set_phase(back, n["sign"], "Done")
        self.set_phase(back, n["general"], "Done")
        world.apply(back)
        self.assertEqual(world.issue(n["root"])["state"], "open")
        self.assertEqual(world.issue(n["sub"])["state"], "open")

    def test_an_epic_a_person_closed_is_left_alone(self) -> None:
        world, n = self.world, self.n
        # sec is unfinished (nothing done yet) but a person closes it as not planned
        sec = world.issue(n["sec"])
        sec["state"], sec["state_reason"] = "closed", "not_planned"
        world.save()
        m = world.draft(n["root"])
        self.set_phase(m, n["general"], "Executing")
        receipt = world.apply(m)
        self.assertEqual(world.issue(n["sec"])["state"], "closed")
        self.assertTrue(any(f"#{n['sec']} (epic) is closed as not_planned" in note for note in receipt["notes"]))



class AttemptsAndReadyTest(unittest.TestCase):
    """One open attempt per story across agents that share a GitHub identity, and `awa ready`."""

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        n = self.n = {"root": sim.add_issue(state, REPO, "ADR-5: Sync", work_key=f"{REPO}:ADR-5")}
        for name in ("a", "b", "c", "d", "e"):
            n[name] = sim.add_issue(state, REPO, f"Story {name}", work_key=f"{REPO}:ADR-5:{name}", parent=n["root"])
        world.save()

    def tearDown(self) -> None:
        self.world.close()

    def item(self, manifest: dict, name: str) -> dict:
        return next(i for i in manifest["items"] if i["number"] == self.n[name])

    def phase(self, manifest: dict, name: str, phase: str, attempt: str | None = None, actor: str | None = None) -> dict:
        item = self.item(manifest, name)
        item["work_phase"] = phase
        item["evidence"] = evidence(item["work_key"], phase, attempt=attempt)
        if actor and "attempt" in item["evidence"]:
            item["evidence"]["attempt"]["actor"] = actor
        return item

    def release(self, item: dict, attempt: str) -> None:
        released = sim.add_comment(
            self.world.state, REPO, item["number"],
            f"{marker(item['work_key'], 'attempt-released', 'operator')}\nReleased {attempt}: the session that held it crashed.",
        )
        item["evidence"]["attempt_release"] = {
            "ref": released["html_url"],
            "work_key": item["work_key"], "requirement": "abc123:req",
            "attempt_id": attempt, "author": "operator", "reason": "the session that held it crashed",
        }

    def refused(self, manifest: dict, message: str) -> None:
        before = self.world.mutations()
        result = self.world.reconcile("--manifest", str(self.world.write_manifest(manifest)), "--apply")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(self.world.mutations(), before, "nothing may be written")

    def start_claude(self) -> None:
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Executing", "claude-1", "github:claude")
        self.world.apply(m)

    def test_the_open_attempt_is_recorded_on_the_issue(self) -> None:
        self.start_claude()
        self.assertIn("Attempt: claude-1 by github:claude since 2026-09-20T10:00:00Z", self.world.issue(self.n["a"])["body"])
        shown = self.world.awa("status", "--evidence", str(self.n["a"]), "--repo", REPO, "--json")
        self.assertEqual(json.loads(shown.stdout)["records"]["Attempt"], "claude-1 by github:claude since 2026-09-20T10:00:00Z")

    def test_a_second_agent_cannot_start_the_same_story(self) -> None:
        stale = self.world.draft(self.n["root"])  # drafted before Claude started
        self.start_claude()
        self.phase(stale, "a", "Executing", "codex-1", "github:codex")
        self.refused(stale, "is being worked by attempt claude-1 (github:claude, since 2026-09-20T10:00:00Z)")
        fresh = self.world.draft(self.n["root"])
        self.phase(fresh, "a", "Executing", "codex-1", "github:codex")
        self.refused(fresh, "attempt codex-1 cannot take it over")

    def test_a_released_attempt_lets_another_start_and_is_counted(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        self.release(self.phase(m, "a", "Executing", "codex-1", "github:codex"), "claude-1")
        self.world.apply(m)
        body = self.world.issue(self.n["a"])["body"]
        self.assertIn("Attempt: codex-1 by github:codex", body)
        self.assertIn("Ended attempts: 1", body)

    def test_an_open_attempt_does_not_silently_go_back_to_ready(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Ready")
        self.refused(m, "it cannot move to Ready")
        self.release(self.item(m, "a"), "claude-1")
        self.world.apply(m)
        body = self.world.issue(self.n["a"])["body"]
        self.assertNotIn("Attempt:", body)
        self.assertIn("Ended attempts: 1", body)

    def test_acceptance_needs_the_open_attempt_and_closes_it(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Acceptance", "codex-9")
        self.refused(m, "attempt codex-9 cannot take it over")
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Acceptance", "claude-1", "github:claude")
        self.world.apply(m)
        self.assertNotIn("Attempt:", self.world.issue(self.n["a"])["body"])

    def test_a_rejected_candidate_counts_as_an_ended_attempt(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Acceptance", "claude-1", "github:claude")
        self.world.apply(m)
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Executing", "claude-2", "github:claude")
        self.world.apply(m)
        body = self.world.issue(self.n["a"])["body"]
        self.assertIn("Attempt: claude-2 by github:claude", body)
        self.assertIn("Ended attempts: 1", body)
        self.world.apply(self.world.draft(self.n["root"]))
        self.assertIn("Ended attempts: 1", self.world.issue(self.n["a"])["body"], "rerunning does not count it twice")

    def test_a_card_a_person_drags_back_keeps_its_attempt_without_blocking_the_document(self) -> None:
        self.start_claude()
        older = self.world.draft(self.n["root"])
        board = self.world.project(self.world.state["projects"][-1]["number"])
        item = next(i for i in board["items"] if i["number"] == self.n["a"])
        sim.set_value(board, item, "Work phase", "Ready")
        self.world.save()
        receipt = self.world.apply(older)
        self.assertTrue(any("was moved to Ready outside this manifest while attempt claude-1" in note for note in receipt["notes"]), receipt["notes"])
        self.assertIn("Attempt: claude-1", self.world.issue(self.n["a"])["body"])
        ready = json.loads(self.world.awa("ready", "--repo", REPO, "--json").stdout)["documents"][0]
        self.assertNotIn(self.n["a"], [e["issue"] for e in ready["ready"]], "a held story is not offered")
        fresh = self.world.draft(self.n["root"])  # drafted after the drag: the manifest moves nothing
        self.item(fresh, "b")["priority"] = "High"
        receipt = self.world.apply(fresh)
        self.assertTrue(receipt["verified"], "the rest of the document still reconciles")
        self.assertIn("Attempt: claude-1", self.world.issue(self.n["a"])["body"])

    def test_restating_the_held_attempt_cannot_change_its_holder(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Executing", "claude-1", "github:codex")
        self.world.apply(m)
        self.assertIn("Attempt: claude-1 by github:claude since", self.world.issue(self.n["a"])["body"])

    def test_an_attempt_id_must_be_one_word(self) -> None:
        m = self.world.draft(self.n["root"])
        self.phase(m, "a", "Executing", "fix login 2")
        self.refused(m, "attempt_id 'fix login 2' must be one word")

    def test_a_wont_do_decision_ends_the_open_attempt(self) -> None:
        self.start_claude()
        m = self.world.draft(self.n["root"])
        item = self.item(m, "a")
        item["work_phase"] = "Won't do"
        decided = sim.add_comment(
            self.world.state, REPO, self.n["a"],
            f"{marker(item['work_key'], 'decision', 'operator')}\nWon't do: covered by another story.",
        )
        item["evidence"] = {"decision": {
            "ref": decided["html_url"], "work_key": item["work_key"],
            "requirement": item["work_key"], "author": "operator", "reason": "covered by another story"}}
        self.world.apply(m)
        body = self.world.issue(self.n["a"])["body"]
        self.assertNotIn("Attempt:", body)
        self.assertNotIn("Ended attempts:", body, "ruling a story out is not a failed attempt")

    def test_three_ended_attempts_ask_for_a_decision(self) -> None:
        receipt = {}
        for run in range(3):
            m = self.world.draft(self.n["root"])
            self.phase(m, "b", "Executing", f"try-{run}")
            self.world.apply(m)
            m = self.world.draft(self.n["root"])
            self.release(self.phase(m, "b", "Ready"), f"try-{run}")
            receipt = self.world.apply(m)
        self.assertIn("Ended attempts: 3", self.world.issue(self.n["b"])["body"])
        self.assertTrue(any(f"#{self.n['b']} has ended 3 attempts" in note for note in receipt["notes"]), receipt["notes"])
        ready = json.loads(self.world.awa("ready", "--repo", REPO, "--json").stdout)["documents"][0]
        self.assertEqual([e["issue"] for e in ready["needs_decision"]], [self.n["b"]])
        self.assertNotIn(self.n["b"], [e["issue"] for e in ready["ready"]])

    def test_awa_ready_lists_what_an_agent_may_start_in_board_order(self) -> None:
        world, n = self.world, self.n
        m = world.draft(n["root"])
        self.phase(m, "a", "Executing", "claude-1", "github:claude")
        for name, priority in (("b", "Low"), ("c", "High"), ("d", "Medium"), ("e", "High")):
            self.phase(m, name, "Ready")["priority"] = priority
        self.item(m, "d")["blocked_by"] = [f"{REPO}:ADR-5:b"]
        self.item(m, "e")["health"] = "Blocked"
        self.item(m, "e")["blocked_reason"] = "waiting on a vendor key"
        world.apply(m)
        before = world.mutations()
        result = world.awa("ready", "--repo", REPO, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(world.mutations(), before, "awa ready writes nothing")
        document = json.loads(result.stdout)["documents"][0]
        self.assertEqual([e["issue"] for e in document["ready"]], [n["c"], n["b"]], "High before Low; blocked ones left out")
        self.assertEqual([(e["issue"], e["attempt"]) for e in document["in_progress"]], [(n["a"], "claude-1")])
        text = world.awa("ready", "--repo", REPO).stdout
        self.assertIn(f"#{n['c']} Story c (High)", text)
        self.assertIn(f"in progress: #{n['a']} Story a (attempt claude-1 by github:claude", text)

    def test_finished_stories_get_no_attempt_record(self) -> None:
        m = self.world.draft(self.n["root"])
        self.phase(m, "c", "Release ready", "claude-2")
        self.world.apply(m)
        self.assertNotIn("Attempt:", self.world.issue(self.n["c"])["body"])

    def test_ready_shows_pipeline_blocked_and_at_risk_when_nothing_is_ready(self) -> None:
        world, n = self.world, self.n
        m = world.draft(n["root"])
        self.phase(m, "a", "Executing", "att-a", "github:x")   # in progress
        self.phase(m, "b", "Designing")                        # pipeline only
        self.phase(m, "c", "Designing")
        self.item(m, "c")["health"] = "Blocked"
        self.item(m, "c")["blocked_reason"] = "waiting on a vendor key"
        self.phase(m, "d", "Executing", "att-d", "github:y")
        self.item(m, "d")["health"] = "At risk"
        self.phase(m, "e", "Ready")
        self.item(m, "e")["health"] = "Blocked"
        self.item(m, "e")["blocked_reason"] = "spec question open"
        world.apply(m)
        doc = json.loads(world.awa("ready", "--repo", REPO, "--json").stdout)["documents"][0]
        self.assertEqual(doc["ready"], [], "no story is startable")
        self.assertEqual(doc["counts"].get("Executing"), 2)
        self.assertEqual(doc["counts"].get("Designing"), 2)
        self.assertEqual(sorted(e["issue"] for e in doc["blocked"]), sorted([n["c"], n["e"]]))
        self.assertEqual([e["issue"] for e in doc["at_risk"]], [n["d"]])
        self.assertEqual(sorted(e["issue"] for e in doc["in_progress"]), sorted([n["a"], n["d"]]))
        text = world.awa("ready", "--repo", REPO).stdout
        self.assertIn("ready to start: none", text)
        self.assertIn("in flight:", text)
        self.assertIn(f"blocked: #{n['c']}", text)
        self.assertIn("waiting on a vendor key", text)
        self.assertIn(f"at risk: #{n['d']}", text)

    def test_ready_surfaces_labels_and_label_filters(self) -> None:
        world, n = self.world, self.n
        for name, labels in (("a", ["area/macos"]), ("b", ["area/linux"]), ("c", ["area/macos", "kind/bug"])):
            world.issue(n[name])["labels"] = labels
        world.save()
        m = world.draft(n["root"])
        for name in ("a", "b", "c"):
            self.phase(m, name, "Ready")
        world.apply(m)
        before = world.mutations()
        full = json.loads(world.awa("ready", "--repo", REPO, "--json").stdout)["documents"][0]
        self.assertEqual(world.mutations(), before, "awa ready writes nothing")
        labels_a = next(e["labels"] for e in full["ready"] if e["issue"] == n["a"])
        self.assertIn("area/macos", labels_a)
        filtered = json.loads(world.awa("ready", "--repo", REPO, "--label", "area/macos", "--json").stdout)["documents"][0]
        self.assertEqual(sorted(e["issue"] for e in filtered["ready"]), sorted([n["a"], n["c"]]))
        self.assertNotIn(n["b"], [e["issue"] for e in filtered["ready"]])

    def test_label_with_no_matches_does_not_claim_the_document_is_idle(self) -> None:
        world, n = self.world, self.n
        m = world.draft(n["root"])
        for name in ("a", "b", "c"):
            self.phase(m, name, "Ready")       # the document is full of open, startable work
        world.apply(m)
        text = world.awa("ready", "--repo", REPO, "--label", "area/nonexistent").stdout
        self.assertNotIn("nothing in flight", text, "a label miss must not claim the document is idle")
        self.assertIn("area/nonexistent", text)
        doc = json.loads(world.awa("ready", "--repo", REPO, "--label", "area/nonexistent", "--json").stdout)["documents"][0]
        self.assertEqual(doc["ready"], [])
        self.assertEqual(doc["counts"], {})


class BoardSetupRobustnessTest(unittest.TestCase):
    """Reconcile rides through org-policy and GitHub 5xx failures instead of leaving a board half-built."""

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        n = self.n = {"root": sim.add_issue(state, REPO, "ADR-9: Robustness", work_key=f"{REPO}:ADR-9")}
        for name in ("a", "b", "c", "d"):
            n[name] = sim.add_issue(state, REPO, f"Story {name}", work_key=f"{REPO}:ADR-9:{name}", parent=n["root"])
        world.save()

    def tearDown(self) -> None:
        self.world.close()

    def manifest_path(self) -> str:
        return str(self.world.write_manifest(self.world.draft(self.n["root"])))

    def project_public(self, number: int) -> bool:
        return next(p for p in self.world.state["projects"] if p["number"] == number)["public"]

    def test_a_5xx_on_a_write_is_retryable_and_a_rerun_resumes(self) -> None:
        path = self.manifest_path()
        self.world.state["faults"] = {"updateProjectV2ItemFieldValue": 1}
        self.world.save()
        first = self.world.reconcile("--manifest", path, "--apply")
        self.assertEqual(first.returncode, 75, first.stderr)      # EXIT_TEMPORARY, not a fatal error
        self.assertIn("temporary failure", first.stderr.lower())
        second = self.world.reconcile("--manifest", path, "--apply")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue(json.loads(second.stdout)["verified"], "the rerun resumes to a verified board")

    def test_b_refused_visibility_continues_when_the_org_default_is_private(self) -> None:
        self.world.state["forbid_visibility_change"] = True
        self.world.state["org_default_private"] = True
        self.world.save()
        receipt = self.world.apply(self.world.draft(self.n["root"]))
        self.assertTrue(receipt["verified"])
        self.assertTrue(
            any("private by the organization default" in note for note in receipt["notes"]),
            receipt["notes"],
        )
        self.assertFalse(self.project_public(receipt["project_number"]), "the board is private")

    def test_c_refused_visibility_stops_rather_than_ship_a_public_board(self) -> None:
        self.world.state["forbid_visibility_change"] = True   # org default is public (the simulator default)
        self.world.save()
        result = self.world.reconcile("--manifest", self.manifest_path(), "--apply")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("will not populate a public document board", result.stderr)

    def test_d_batch_size_knob_changes_batching_and_still_verifies(self) -> None:
        self.addCleanup(os.environ.pop, "WORK_ACCOUNTABILITY_BATCH_SIZE", None)
        path = str(self.world.write_manifest(self.world.draft(self.n["root"])))
        os.environ["WORK_ACCOUNTABILITY_BATCH_SIZE"] = "10"
        big_cap = json.loads(self.world.reconcile("--manifest", path).stdout)["estimated_writes"]
        os.environ["WORK_ACCOUNTABILITY_BATCH_SIZE"] = "2"
        small_cap = json.loads(self.world.reconcile("--manifest", path).stdout)["estimated_writes"]
        self.assertGreater(small_cap, big_cap, "a smaller batch means more batched requests (the knob takes effect)")
        receipt = self.world.apply(self.world.draft(self.n["root"]))
        self.assertTrue(receipt["verified"], "reconcile still verifies with a small aliased-mutation batch")

class EvidenceReadBackTest(unittest.TestCase):
    """Reconcile reads every issue-comment evidence reference back before it writes anything.

    The incident: evidence posted with `gh api -f body=@FILE` lands as the literal
    text `@FILE` under a perfectly good URL.  A URL is not evidence until the
    comment behind it has been read.
    """

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        n = self.n = {"root": sim.add_issue(state, REPO, "ADR-7: Evidence", work_key=f"{REPO}:ADR-7")}
        for name in ("a", "b"):
            n[name] = sim.add_issue(state, REPO, f"Story {name}", work_key=f"{REPO}:ADR-7:{name}", parent=n["root"])
        world.save()

    def tearDown(self) -> None:
        self.world.close()

    def key(self, name: str) -> str:
        return f"{REPO}:ADR-7:{name}"

    def comment(self, name: str, body: str) -> str:
        """A comment on story `name`, returned as the URL an agent would paste into evidence."""
        return sim.add_comment(self.world.state, REPO, self.n[name], body)["html_url"]

    def attempt_manifest(self, ref: str) -> dict:
        """Story a starts attempt alpha-1, citing `ref` as its attempt-start comment."""
        m = self.world.draft(self.n["root"])
        item = next(i for i in m["items"] if i["number"] == self.n["a"])
        item["work_phase"] = "Executing"
        item["evidence"] = evidence(item["work_key"], "Executing", attempt="alpha-1")
        item["evidence"]["attempt"].update(ref_kind="issue_comment", ref=ref)
        return m

    def refused(self, manifest: dict, *fragments: str, apply: bool = True) -> None:
        before = self.world.mutations()
        arguments = ["--manifest", str(self.world.write_manifest(manifest))] + (["--apply"] if apply else [])
        result = self.world.reconcile(*arguments)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("reconciliation failed: evidence (nothing was written): ", result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stderr)
        self.assertEqual(self.world.mutations(), before, "nothing may be written")

    def test_a_placeholder_body_is_refused_on_dry_run_and_on_apply(self) -> None:
        url = self.comment("a", "@/tmp/body.md")
        m = self.attempt_manifest(url)
        for apply in (False, True):
            self.refused(
                m, f"#{self.n['a']} evidence.attempt names {url}, but",
                "unexpanded file placeholder '@/tmp/body.md'", "-f body=@FILE", "awa comment", apply=apply,
            )

    def test_a_comment_without_a_marker_is_refused(self) -> None:
        url = self.comment("a", "Attempt alpha-1 started.")
        self.refused(
            self.attempt_manifest(url),
            "carries no work-accountability marker (it begins 'Attempt alpha-1 started.')", "awa comment",
        )

    def test_a_missing_comment_is_refused(self) -> None:
        url = f"https://github.com/{REPO}/issues/{self.n['a']}#issuecomment-424242"
        self.refused(self.attempt_manifest(url), f"names {url}, but that comment does not exist")

    def test_a_comment_that_lives_on_another_issue_is_refused(self) -> None:
        other = sim.add_comment(
            self.world.state, REPO, self.n["b"], f"{marker(self.key('a'), 'attempt-started')}\nAttempt alpha-1 started."
        )
        url = f"https://github.com/{REPO}/issues/{self.n['a']}#issuecomment-{other['id']}"  # claims a, lives on b
        self.refused(self.attempt_manifest(url), f"that comment is on #{self.n['b']}, not #{self.n['a']}")

    def test_a_marker_for_another_story_or_event_is_refused(self) -> None:
        url = self.comment("a", f"{marker(self.key('b'), 'attempt-started')}\nAttempt alpha-1 started.")
        self.refused(self.attempt_manifest(url), f"its marker names key {self.key('b')}, not this story's {self.key('a')}")
        url = self.comment("a", f"{marker(self.key('a'), 'verdict')}\nAttempt alpha-1 started.")
        self.refused(
            self.attempt_manifest(url), "its marker records event=verdict, but this evidence needs event=attempt-started"
        )

    def test_a_handoff_at_constant_phase_reads_both_comments_back(self) -> None:
        start = self.comment("a", f"{marker(self.key('a'), 'attempt-started')}\nAttempt alpha-1 started.")
        self.assertTrue(self.world.apply(self.attempt_manifest(start))["verified"])

        def handoff(new_ref: str, release_ref: str) -> dict:
            """Another agent takes the story over: the phase stays Executing, the attempt changes."""
            m = self.world.draft(self.n["root"])
            item = next(i for i in m["items"] if i["number"] == self.n["a"])
            item["work_phase"] = "Executing"
            item["evidence"] = evidence(item["work_key"], "Executing", attempt="beta-1")
            item["evidence"]["attempt"].update(ref_kind="issue_comment", ref=new_ref, actor="github:codex")
            item["evidence"]["attempt_release"] = {
                "ref": release_ref, "work_key": item["work_key"], "requirement": "abc123:req",
                "attempt_id": "alpha-1", "author": "operator", "reason": "the session that held it crashed",
            }
            return m

        beta = f"{marker(self.key('a'), 'attempt-started', 'github:codex')}\nAttempt beta-1 started."
        released = f"{marker(self.key('a'), 'attempt-released', 'operator')}\nReleased alpha-1: the session crashed."
        self.refused(
            handoff(self.comment("a", "@/tmp/body.md"), self.comment("a", released)),
            "evidence.attempt names", "unexpanded file placeholder",
        )
        self.refused(
            handoff(self.comment("a", beta), self.comment("a", "@/tmp/release.md")),
            "evidence.attempt_release names", "unexpanded file placeholder",
        )
        self.assertTrue(self.world.apply(handoff(self.comment("a", beta), self.comment("a", released)))["verified"])
        body = self.world.issue(self.n["a"])["body"]
        self.assertIn("Attempt: beta-1 by github:codex since", body)
        self.assertIn("Ended attempts: 1", body)
        # Re-drafted afterwards the story is unchanged: the release and the start are history and are not
        # read again, even once every comment on the issue has been wrecked.
        for comment in self.world.issue(self.n["a"])["comments"]:
            comment["body"] = "@/tmp/body.md"
        unchanged = self.world.draft(self.n["root"])
        result = self.world.reconcile("--manifest", str(self.world.write_manifest(unchanged)), "--apply")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_an_accepted_story_is_not_re_read_until_it_changes(self) -> None:
        url = self.comment("a", f"{marker(self.key('a'), 'attempt-started')}\nAttempt alpha-1 started.")
        self.assertTrue(self.world.apply(self.attempt_manifest(url))["verified"])
        m = self.world.draft(self.n["root"])
        item = next(i for i in m["items"] if i["number"] == self.n["a"])
        item["work_phase"] = "Acceptance"
        item["evidence"] = evidence(item["work_key"], "Acceptance", attempt="alpha-1")
        item["evidence"]["attempt"].update(ref_kind="issue_comment", ref=url)
        self.assertTrue(self.world.apply(m)["verified"])
        self.assertNotIn("Attempt:", self.world.issue(self.n["a"])["body"], "the open-attempt line goes at Acceptance")

        # The attempt comment is wrecked afterwards.  The draft carries the story's attempt evidence
        # forward, but nothing about the story changes, so routine reconciles leave it alone …
        self.world.issue(self.n["a"])["comments"][0]["body"] = "@/tmp/body.md"
        for _ in range(2):
            unchanged = self.world.draft(self.n["root"])
            result = self.world.reconcile("--manifest", str(self.world.write_manifest(unchanged)), "--apply")
            self.assertEqual(result.returncode, 0, result.stderr)

        # … until the story changes again, when everything it cites is read back.
        decided = self.comment("a", f"{marker(self.key('a'), 'decision', 'operator')}\nWon't do: superseded.")
        m = self.world.draft(self.n["root"])
        item = next(i for i in m["items"] if i["number"] == self.n["a"])
        item["work_phase"] = "Won't do"
        item["evidence"] = {
            "attempt": {**evidence(item["work_key"], "Acceptance", attempt="alpha-1")["attempt"], "ref_kind": "issue_comment", "ref": url},
            "decision": {"ref": decided, "work_key": item["work_key"], "requirement": "abc123:req",
                         "author": "operator", "reason": "superseded"},
        }
        self.refused(m, "evidence.attempt names", "unexpanded file placeholder")

    def test_a_url_naming_another_issue_number_is_refused_even_when_the_comment_is_real(self) -> None:
        real = sim.add_comment(
            self.world.state, REPO, self.n["a"], f"{marker(self.key('a'), 'design-approval', 'pm')}\nApproved."
        )
        m = self.world.draft(self.n["root"])
        item = next(i for i in m["items"] if i["number"] == self.n["a"])
        item["work_phase"] = "Ready"
        item["evidence"] = {"design_approval": {
            "ref": f"https://github.com/{REPO}/issues/999#issuecomment-{real['id']}",
            "work_key": item["work_key"], "requirement": "abc123:req",
        }}
        self.refused(m, "evidence.design_approval names", "that URL points at #999, not this story's issue")

    def test_awa_s_own_record_comments_are_not_evidence(self) -> None:
        url = self.comment("a", "Release target moved from v1 to v2: replanned.\n\n<!-- work-accountability:release-move #3 v1->v2 -->")
        self.refused(
            self.attempt_manifest(url), "its work-accountability markers (release-move) are not event markers", "awa comment"
        )
        url = self.comment("a", "Quoting the block:\n<!-- work-accountability:begin -->\n<!-- work-accountability:end -->")
        self.refused(self.attempt_manifest(url), "its work-accountability markers (begin, end) are not event markers")

    def test_an_old_form_event_marker_is_accepted_for_history(self) -> None:
        url = self.comment("a", "Attempt alpha-1 started.\n\n<!-- work-accountability:event 2026-09-25-batch3 -->")
        self.assertTrue(self.world.apply(self.attempt_manifest(url))["verified"])

    def test_a_marker_comment_verifies_and_is_read_again_only_when_the_story_moves(self) -> None:
        url = self.comment("a", f"{marker(self.key('a'), 'attempt-started')}\nAttempt alpha-1 started.")
        receipt = self.world.apply(self.attempt_manifest(url))
        self.assertTrue(receipt["verified"])
        self.assertIn("Attempt: alpha-1 by github:builder since 2026-09-20T10:00:00Z", self.world.issue(self.n["a"])["body"])

        # The comment is wrecked later.  A story the manifest leaves where it is is not re-read …
        self.world.issue(self.n["a"])["comments"][0]["body"] = "@/tmp/body.md"
        unchanged = self.world.draft(self.n["root"])
        result = self.world.reconcile("--manifest", str(self.world.write_manifest(unchanged)), "--apply")
        self.assertEqual(result.returncode, 0, result.stderr)

        # … but the moment a manifest moves it, its evidence is read back again.
        m = self.world.draft(self.n["root"])
        item = next(i for i in m["items"] if i["number"] == self.n["a"])
        item["work_phase"] = "Acceptance"
        item["evidence"] = evidence(item["work_key"], "Acceptance", attempt="alpha-1")
        item["evidence"]["attempt"].update(ref_kind="issue_comment", ref=url)
        self.refused(m, "unexpanded file placeholder")


class CommentCommandTest(unittest.TestCase):
    """`awa comment` posts a marker comment and reads it back before it prints the URL."""

    def setUp(self) -> None:
        world = self.world = World()
        state = world.state
        self.root = sim.add_issue(state, REPO, "ADR-8: Posting", work_key=f"{REPO}:ADR-8")
        self.story = sim.add_issue(state, REPO, "Story a", work_key=f"{REPO}:ADR-8:a", parent=self.root)
        self.plain = sim.add_issue(state, REPO, "A plain issue nobody manages")
        world.save()
        self.body = world.path / "attempt.md"
        self.body.write_text("Attempt alpha-1 started.\n\nWorking on the parser.\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.world.close()

    def comment(self, *extra: str, issue: int | None = None, body: Path | None = None) -> subprocess.CompletedProcess[str]:
        return self.world.awa(
            "comment", str(issue or self.story), "--event", "attempt-started", "--actor", "impl-1",
            "--body", str(body or self.body), "--repo", REPO, "--time", MARKER_TIME, *extra,
        )

    def test_it_posts_reads_back_and_prints_the_url(self) -> None:
        before = self.world.mutations()
        result = self.comment()
        self.assertEqual(result.returncode, 0, result.stderr)
        comments = self.world.issue(self.story)["comments"]
        self.assertEqual(len(comments), 1)
        self.assertEqual(result.stdout.strip(), comments[0]["html_url"])
        self.assertEqual(
            comments[0]["body"],
            f"{marker(f'{REPO}:ADR-8:a', 'attempt-started')}\nAttempt alpha-1 started.\n\nWorking on the parser.\n",
        )
        self.assertIn(f"posted attempt-started evidence on #{self.story} as impl-1, read back and verified", result.stderr)
        self.assertEqual(self.world.mutations(), before + 1)
        logged = sum(
            len(p.read_text(encoding="utf-8").splitlines())
            for p in (self.world.path / "state").rglob("*") if p.is_file() and "writes" in p.parts
        )
        self.assertEqual(logged, 1, "one post is one write in awa's hourly budget log")
        shown = self.world.awa("status", "--evidence", str(self.story), "--repo", REPO)
        self.assertIn("event=attempt-started actor=impl-1", shown.stdout)

    def test_the_printed_url_satisfies_reconcile(self) -> None:
        url = self.comment().stdout.strip()
        m = self.world.draft(self.root)
        item = next(i for i in m["items"] if i["number"] == self.story)
        item["work_phase"] = "Executing"
        item["evidence"] = evidence(item["work_key"], "Executing", attempt="alpha-1")
        item["evidence"]["attempt"].update(ref_kind="issue_comment", ref=url, actor="impl-1")
        self.assertTrue(self.world.apply(m)["verified"])
        self.assertIn("Attempt: alpha-1 by impl-1 since", self.world.issue(self.story)["body"])

    def test_a_rerun_with_the_same_content_posts_nothing_twice(self) -> None:
        first = self.comment()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.world.mutations()
        again = self.comment("--json")
        self.assertEqual(again.returncode, 0, again.stderr)
        report = json.loads(again.stdout)
        self.assertEqual(report["url"], first.stdout.strip())
        self.assertFalse(report["posted"])
        self.assertTrue(report["verified"])
        self.assertEqual(self.world.mutations(), before)
        self.assertEqual(len(self.world.issue(self.story)["comments"]), 1)

    def test_a_placeholder_body_is_refused_before_anything_is_posted(self) -> None:
        wrong = self.world.path / "wrong.md"
        wrong.write_text("@/tmp/body.md\n", encoding="utf-8")
        before = self.world.mutations()
        result = self.comment(body=wrong)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("looks like an unexpanded file placeholder", result.stderr)
        self.assertIn("Nothing was posted", result.stderr)
        self.assertEqual(self.world.mutations(), before)
        self.assertEqual(self.world.issue(self.story)["comments"], [])

    def test_a_lost_response_exits_75_and_the_rerun_posts_nothing_twice(self) -> None:
        self.world.state["crash_at"] = 1  # GitHub accepts the post; the response never arrives
        first = self.comment()
        self.assertEqual(first.returncode, 75, first.stdout + first.stderr)
        self.assertIn("temporary failure", first.stderr)
        self.assertEqual(len(self.world.issue(self.story)["comments"]), 1, "the post landed; only its response was lost")
        before = self.world.mutations()
        again = self.comment("--json")
        self.assertEqual(again.returncode, 0, again.stderr)
        report = json.loads(again.stdout)
        self.assertFalse(report["posted"])
        self.assertTrue(report["verified"])
        self.assertEqual(report["url"], self.world.issue(self.story)["comments"][0]["html_url"])
        self.assertEqual(self.world.mutations(), before)

    def test_a_rerun_finds_its_comment_past_the_first_page(self) -> None:
        for i in range(101):
            sim.add_comment(self.world.state, REPO, self.story, f"Discussion {i}.", login="erin")
        first = self.comment()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.world.mutations()
        again = self.comment("--json")
        self.assertEqual(again.returncode, 0, again.stderr)
        report = json.loads(again.stdout)
        self.assertEqual(report["url"], first.stdout.strip())
        self.assertFalse(report["posted"])
        self.assertEqual(self.world.mutations(), before)

    def test_a_crlf_body_file_posts_lf_and_stays_idempotent(self) -> None:
        crlf = self.world.path / "crlf.md"
        crlf.write_bytes(b"Attempt alpha-1 started.\r\n\r\nWorking on the parser.\r\n")
        first = self.comment(body=crlf)
        self.assertEqual(first.returncode, 0, first.stderr)
        body = self.world.issue(self.story)["comments"][0]["body"]
        self.assertNotIn("\r", body)
        self.assertTrue(body.endswith("Attempt alpha-1 started.\n\nWorking on the parser.\n"), body)
        before = self.world.mutations()
        again = self.comment(body=crlf)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.world.mutations(), before)

    def test_bad_inputs_are_refused_before_anything_is_posted(self) -> None:
        def run(*extra: str, actor: str = "r-1", body: Path | None = None):
            return self.world.awa(
                "comment", str(self.story), "--event", "verdict", "--actor", actor, "--body", str(body or self.body),
                "--repo", REPO, *extra,
            )
        for extra, message in (
            (("--time", "yesterday"), "--time must be an RFC3339 timestamp"),
            (("--time", "2026-10-20T10:00:00"), "--time must include a timezone"),
        ):
            result = run(*extra)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn(message, result.stderr)
        result = run(actor="reviewer one")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("--actor must be one word", result.stderr)
        marked = self.world.path / "marked.md"
        marked.write_text(f"{marker(f'{REPO}:ADR-8:a', 'verdict')}\nAccepted.\n", encoding="utf-8")
        result = run(body=marked)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("already contains a work-accountability marker", result.stderr)
        empty = self.world.path / "empty.md"
        empty.write_text("\n\n", encoding="utf-8")
        result = run(body=empty)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("is empty; nothing was posted", result.stderr)
        result = run(actor="impl-->1")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("--actor must be one word without `>`", result.stderr)
        self.assertEqual(self.world.issue(self.story)["comments"], [])

    def test_an_unmanaged_issue_and_an_unknown_event_are_refused(self) -> None:
        result = self.comment(issue=self.plain)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(f"#{self.plain} is not managed by awa", result.stderr)
        result = self.world.awa(
            "comment", str(self.story), "--event", "merged", "--actor", "impl-1", "--body", str(self.body), "--repo", REPO
        )
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("--event must be one of", result.stderr)
        self.assertEqual(self.world.issue(self.story)["comments"], [])
        self.assertEqual(self.world.issue(self.plain)["comments"], [])


class RepositoryRenameTest(unittest.TestCase):
    """Real CLI calls keep historical identity only when GitHub proves the redirect."""

    current = "acme/renamed"

    def setUp(self) -> None:
        self.world = World()
        self.n = release_document(self.world)
        plan = self.world.awa("release", "plan", "v1.1.0", "--repo", REPO)
        self.assertEqual(plan.returncode, 0, plan.stderr)
        manifest = self.world.draft(self.n["root"])
        a = self.item(manifest, "a")
        a["work_phase"] = "Release ready"
        a["delivery"] = {"kind": "release", "release": "v1.1.0"}
        a["milestone"] = "v1.1.0"
        a["evidence"] = release_evidence(a["work_key"], "Release ready", str(self.n["sha_a"]), attempt="att-a")
        b = self.item(manifest, "b")
        b["work_phase"] = "Ready"
        b["evidence"] = evidence(b["work_key"], "Ready")
        b["blocked_by"] = [a["work_key"]]
        self.original = copy.deepcopy(manifest)
        self.project_number = self.world.apply(manifest)["project_number"]
        sim.rename_repository(self.world.state, REPO, self.current)
        self.world.save()

    def tearDown(self) -> None:
        self.world.close()

    def item(self, manifest: dict, name: str) -> dict:
        return next(item for item in manifest["items"] if item["number"] == self.n[name])

    def draft(self):
        return self.world.reconcile("--draft", "--repo", self.current, "--root", str(self.n["root"]))

    def test_ready_draft_apply_comment_and_release_keep_identity(self) -> None:
        world = self.world
        project = copy.deepcopy(world.project(self.project_number))
        ready = world.awa("ready", "--repo", self.current, "--json")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertTrue(json.loads(ready.stdout)["documents"])
        drafted = self.draft()
        self.assertEqual(drafted.returncode, 0, drafted.stderr)
        manifest = json.loads(drafted.stdout)
        for name in ("a", "b"):
            self.assertEqual(self.item(manifest, name)["work_key"], self.item(self.original, name)["work_key"])
            self.assertEqual(self.item(manifest, name)["evidence"], self.item(self.original, name)["evidence"])
        self.assertEqual(self.item(manifest, "b")["blocked_by"], [self.item(manifest, "a")["work_key"]])
        receipt = world.apply(manifest)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["project_number"], self.project_number)
        after = world.project(self.project_number)
        self.assertEqual(after["id"], project["id"])
        self.assertEqual({i["id"] for i in after["items"]}, {i["id"] for i in project["items"]})
        self.assertEqual(sim.issue(world.state, self.current, self.n["b"])["parent"], self.n["root"])
        self.assertIsNotNone(sim.issue(world.state, self.current, self.n["a"])["milestone"])

        body = world.path / "rename-comment.md"
        body.write_text("Attempt after rename.\n", encoding="utf-8")
        comment = world.awa("comment", str(self.n["b"]), "--event", "attempt-started", "--actor", "impl-1",
                            "--body", str(body), "--repo", self.current, "--time", MARKER_TIME)
        self.assertEqual(comment.returncode, 0, comment.stderr)
        self.assertIn(marker(f"{REPO}:ADR-30:b", "attempt-started"),
                      sim.issue(world.state, self.current, self.n["b"])["comments"][-1]["body"])

        sim.add_tag(world.state, self.current, "v1.1.0")
        sim.add_release(world.state, self.current, "v1.1.0", published_at="2026-09-20T12:00:00Z")
        world.save()
        close = world.awa("release", "close", "v1.1.0", "--repo", self.current)
        self.assertEqual(close.returncode, 0, close.stderr)
        self.assertTrue(json.loads(close.stdout)["verified"])
        self.assertIn(self.n["a"], json.loads(close.stdout)["delivered"])

    def test_historical_comment_url_is_verified_without_rewriting(self) -> None:
        world = self.world
        key = f"{REPO}:ADR-30:c"
        comment = sim.add_comment(world.state, self.current, self.n["c"],
                                  f"{marker(key, 'attempt-started')}\nAttempt alpha-1 started.")
        old_url = comment["html_url"].replace(self.current, REPO)
        result = self.draft()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        story = self.item(manifest, "c")
        story["work_phase"] = "Executing"
        story["evidence"] = evidence(key, "Executing", attempt="alpha-1")
        story["evidence"]["attempt"].update(ref_kind="issue_comment", ref=old_url)
        self.assertTrue(world.apply(manifest)["verified"])
        again = self.draft()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.item(json.loads(again.stdout), "c")["evidence"]["attempt"]["ref"], old_url)

    def test_current_repository_access_is_required_first(self) -> None:
        for status in (403, 404):
            with self.subTest(status=status):
                self.world.state["repository_lookup_failures"] = {self.current: status}
                before = self.world.mutations()
                result = self.draft()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(self.world.mutations(), before)

    def test_unverified_historical_names_fail_closed(self) -> None:
        world = self.world
        for fault in ("reused", "missing", 403, 404):
            with self.subTest(fault=fault):
                world.state["repositories"].pop(REPO, None)
                world.state["repository_redirects"][REPO] = self.current
                world.state["repository_lookup_failures"] = {}
                if fault == "reused":
                    reused = sim.add_repository(world.state, REPO)
                    self.assertNotEqual(reused["id"], world.state["repositories"][self.current]["id"])
                elif fault == "missing":
                    del world.state["repository_redirects"][REPO]
                else:
                    world.state["repository_lookup_failures"][REPO] = fault
                before = world.mutations()
                result = self.draft()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertTrue(result.stderr.strip())
                self.assertEqual(world.mutations(), before)

    def test_other_repository_key_is_not_an_alias(self) -> None:
        world = self.world
        sim.add_repository(world.state, "acme/other")
        result = self.draft()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.item(manifest, "b")["blocked_by"] = ["acme/other:ADR-30:a"]
        before = world.mutations()
        result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(world.mutations(), before)

    def test_missing_remembered_evidence_is_not_invented(self) -> None:
        world = self.world
        shutil.rmtree(world.path / "state" / "agent-work-accountability" / "pending")
        result = self.draft()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertFalse(self.item(manifest, "a").get("evidence"))
        self.assertIn("evidence", result.stderr.lower())

    def test_malformed_repository_prefixes_are_rejected(self) -> None:
        world = self.world
        result = self.draft()
        self.assertEqual(result.returncode, 0, result.stderr)
        original = json.loads(result.stdout)
        for suffix in ("?ignored=1", "#fragment", "%2Fother", "&x=1"):
            with self.subTest(suffix=suffix):
                manifest = copy.deepcopy(original)
                self.item(manifest, "b")["work_key"] = f"{self.current}{suffix}:ADR-30:b"
                before = world.mutations()
                result = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(world.mutations(), before)

    def test_project_url_visibility_on_populated_renamed_project(self) -> None:
        world = self.world
        url = f"https://github.com/users/acme/projects/{self.project_number}"
        before = world.mutations()
        preview = world.awa("project", "visibility", url, "public")
        self.assertEqual(preview.returncode, 2)
        self.assertIn("anyone on the internet will see", preview.stderr)
        self.assertEqual(world.mutations(), before)
        self.assertFalse(world.project(self.project_number)["public"])
        changed = world.awa("project", "visibility", url, "public", "--yes")
        self.assertEqual(changed.returncode, 0, changed.stderr)
        self.assertTrue(json.loads(changed.stdout)["verified"])
        self.assertTrue(world.project(self.project_number)["public"])

    def test_intermediate_saved_evidence_needs_a_current_identity_proof(self) -> None:
        world = self.world
        intermediate = self.current
        first = self.draft()
        self.assertEqual(first.returncode, 0, first.stderr)
        world.apply(json.loads(first.stdout))
        pending = world.path / "state" / "agent-work-accountability" / "pending" / "github.com" / "acme"
        shutil.rmtree(pending / "vox")
        final = "acme/final"
        sim.rename_repository(world.state, intermediate, final)
        world.save()

        def draft_final():
            return world.reconcile("--draft", "--repo", final, "--root", str(self.n["root"]))

        ok = draft_final()
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(self.item(json.loads(ok.stdout), "a")["evidence"], self.item(self.original, "a")["evidence"])
        for failure in ("reused", 403, 404):
            with self.subTest(failure=failure):
                world.state["repositories"].pop(intermediate, None)
                world.state["repository_lookup_failures"] = {}
                if failure == "reused":
                    other = sim.add_repository(world.state, intermediate)
                    self.assertNotEqual(other["id"], world.state["repositories"][final]["id"])
                else:
                    world.state["repository_lookup_failures"][intermediate] = failure
                before = world.mutations()
                result = draft_final()
                if result.returncode == 0:
                    self.assertFalse(self.item(json.loads(result.stdout), "a").get("evidence"))
                    self.assertIn("evidence", result.stderr.lower())
                else:
                    self.assertTrue(result.stderr.strip())
                self.assertEqual(world.mutations(), before)

    def test_untrusted_comment_host_and_reused_pr_slug_are_rejected(self) -> None:
        world = self.world
        comment = sim.add_comment(world.state, self.current, self.n["c"],
                                  f"{marker(f'{REPO}:ADR-30:c', 'attempt-started')}\nAttempt started.")
        pull = sim.add_pull(world.state, self.current, str(self.n["sha_d"]))
        world.state.setdefault("repository_redirects", {})["acme/old-pr"] = self.current
        result = self.draft()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        story = self.item(manifest, "c")
        story["work_phase"] = "Executing"
        story["evidence"] = evidence(story["work_key"], "Executing", attempt="alpha-1")
        story["evidence"]["attempt"].update(ref_kind="issue_comment",
            ref=comment["html_url"].replace("github.com", "github.com.evil.example"))
        before = world.mutations()
        refused = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertEqual(world.mutations(), before)

        manifest = json.loads(result.stdout)
        story = self.item(manifest, "d")
        story["work_phase"] = "Done"
        story["delivery"] = {"kind": "merge"}
        story["evidence"] = release_evidence(story["work_key"], "Done", str(self.n["sha_d"]), attempt="att-d",
                                               pr=f"https://github.com/acme/old-pr/pull/{pull}")
        sim.add_repository(world.state, "acme/old-pr")
        before = world.mutations()
        refused = world.reconcile("--manifest", str(world.write_manifest(manifest)), "--apply")
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertEqual(world.mutations(), before)

    def test_done_merge_and_release_delivery_urls_remain_byte_identical(self) -> None:
        world = World()
        try:
            n = release_document(world)
            plan = world.awa("release", "plan", "v1.1.0", "--repo", REPO)
            self.assertEqual(plan.returncode, 0, plan.stderr)
            manifest = world.draft(n["root"])
            for name, phase, delivery in (
                ("a", "Release ready", {"kind": "release", "release": "v1.1.0"}),
                ("d", "Done", {"kind": "merge"}),
            ):
                story = next(item for item in manifest["items"] if item["number"] == n[name])
                story["work_phase"] = phase
                story["delivery"] = delivery
                story["evidence"] = release_evidence(story["work_key"], phase, str(n[f"sha_{name}"]), attempt=f"att-{name}")
                if name == "a":
                    story["milestone"] = "v1.1.0"
            world.apply(manifest)
            sim.add_tag(world.state, REPO, "v1.1.0")
            sim.add_release(world.state, REPO, "v1.1.0", published_at="2026-09-20T12:00:00Z")
            world.save()
            closed = world.awa("release", "close", "v1.1.0", "--repo", REPO)
            self.assertEqual(closed.returncode, 0, closed.stderr)
            self.assertTrue(json.loads(closed.stdout)["verified"])
            historical = {
                name: next(line for line in world.issue(n[name])["body"].splitlines() if line.startswith("Delivered: "))
                for name in ("a", "d")
            }
            self.assertEqual(historical["a"], f"Delivered: https://github.com/{REPO}/releases/tag/v1.1.0")
            self.assertEqual(historical["d"], f"Delivered: https://github.com/{REPO}/commit/{n['sha_d']}")
            sim.rename_repository(world.state, REPO, self.current)
            world.save()
            drafted = world.reconcile("--draft", "--repo", self.current, "--root", str(n["root"]))
            self.assertEqual(drafted.returncode, 0, drafted.stderr)
            self.assertTrue(world.apply(json.loads(drafted.stdout))["verified"])
            for name in ("a", "d"):
                body = sim.issue(world.state, self.current, n[name])["body"]
                self.assertEqual(next(line for line in body.splitlines() if line.startswith("Delivered: ")), historical[name])
        finally:
            world.close()


if __name__ == "__main__":
    unittest.main()
