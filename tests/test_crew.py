"""Compare the same deterministic policies on full and retrieved context."""

import subprocess
import sys
import unittest
from dataclasses import replace
from datetime import time
from pathlib import Path
from tempfile import TemporaryDirectory

from continuity_crew.context import LocalMockMeko, prompt, tokens
from continuity_crew.crew import (CHECK, DIRECT, EDIT, LOG, PLAN, STORY, MissingEvidence,
                                 Pickup, Shoot, check_pickup, check_shoot, rules, run_task)
from continuity_crew.story import coverage, seed


class CrewTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "pack.json"
        self.store = LocalMockMeko(self.path)
        seed(self.store)

    def test_each_task_saves_over_60_percent_with_full_coverage_and_parity(self) -> None:
        for task in STORY:
            with self.subTest(task=task.name):
                # Full context is available only to this test's independent baseline run.
                store = LocalMockMeko(self.path)
                full = store._visible(task.agent)
                baseline = rules(task, full)
                trace = run_task(store, task)
                self.assertEqual(trace.decision, baseline.answer)
                self.assertEqual(trace.rationale, baseline.rationale)
                self.assertEqual(trace.inputs.baseline, tokens(prompt(full)))
                self.assertLess(trace.inputs.cost, 0.4 * trace.inputs.baseline)
                got, total, missing = coverage(task, trace)
                self.assertGreater(total, 0)
                self.assertEqual(missing, [])
                self.assertEqual(got, total)

    def test_pickup_compares_every_field_and_can_pass(self) -> None:
        run_task(self.store, DIRECT)
        run_task(self.store, LOG)
        trace = run_task(self.store, CHECK)
        self.assertIn("CONFLICT: hand=right should be hand=left", trace.decision)
        correct = Pickup("S04", "brass key", "left", "green coat", "west landing")
        self.assertIn("S04 MATCH", check_pickup(trace.inputs.items, correct).answer)
        for key in ("prop", "hand", "costume", "position"):
            changed = replace(correct, **{key: "different"})
            self.assertIn(f"{key}=different should be", check_pickup(trace.inputs.items, changed).answer)

    def test_editor_abstains_without_shared_locks(self) -> None:
        with self.assertRaises(MissingEvidence):
            run_task(self.store, EDIT)
        self.assertEqual(self.store.history("editor"), [])

    def test_director_reacts_to_changed_evidence(self) -> None:
        items = self.store.context_search(DIRECT.query, DIRECT.agent, DIRECT.k).items
        modified = [replace(i, text=i.text.replace("clean eyeline", "strong timing")) for i in items]
        self.assertIn("select=04B | reason=strong timing", rules(DIRECT, modified).answer)

    def test_later_editor_recalls_rejections_and_creates_v2(self) -> None:
        run_task(self.store, DIRECT)
        run_task(self.store, LOG)
        fresh = LocalMockMeko(self.path)
        trace = run_task(fresh, EDIT)
        self.assertIn("Cut to 04B", trace.decision)
        self.assertIn("Reject 04A (boom in frame)", trace.decision)
        self.assertIn("Cut to 05A", trace.decision)
        self.assertIn("Reject 05B (focus drift)", trace.decision)
        self.assertEqual({i.agent for i in trace.inputs.items}, {"director", "continuity"})
        artifact = fresh.context_search("edit-plan", "producer", 1).items[0]
        self.assertEqual((artifact.version, artifact.text), (2, trace.decision))

    def test_coverage_requires_evidence_and_scene_specific_answer(self) -> None:
        trace = run_task(self.store, DIRECT)
        changed = replace(trace, decision=trace.decision.replace("04B", "05A"))
        self.assertIn("S04 04B", coverage(DIRECT, changed)[2])
        empty = replace(trace, inputs=replace(trace.inputs, hits=()))
        self.assertEqual(coverage(DIRECT, empty)[0], 0)

    def test_producer_checks_each_constraint_and_inclusive_limits(self) -> None:
        trace = run_task(self.store, PLAN)
        for warning in ("$25 over budget", "location outside permit", "late wrap"):
            self.assertIn(warning, trace.decision)
        good = Shoot(85, "radio booth", time(20))
        self.assertIn("APPROVE", check_shoot(trace.inputs.items, good).answer)

    def test_post_demo_search_prioritizes_sources_over_derivative_text(self) -> None:
        original = [run_task(self.store, task) for task in STORY]
        for task, trace in zip(STORY, original, strict=True):
            hits = self.store.context_search(task.query, task.agent, task.k)
            self.assertEqual(hits.items, trace.inputs.items)


class CommandTests(unittest.TestCase):
    def test_cli_across_processes(self) -> None:
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            def cli(*args: str) -> str:
                return subprocess.check_output(
                    [sys.executable, "-m", "continuity_crew", *args], cwd=folder,
                    env={"PYTHONPATH": str(root)}, text=True)

            self.assertIn("Seeded", cli("seed"))
            self.assertIn("Already initialized", cli("seed"))
            demo = cli("demo")
            self.assertEqual(demo, cli("demo"))
            self.assertIn("CONFLICT", demo)
            self.assertIn(cli("stats").strip(), demo)
            self.assertIn(cli("trace", "editor").strip(), demo)
            self.assertIn("unseen", cli("ask", "editor", "S04 unseen", "-k", "1"))
            self.assertIn("MATCH", cli("pickup", "S05", "brass key", "left",
                                       "green coat unbuttoned", "doorway mark"))
            self.assertIn("APPROVE", cli("shoot", "85", "radio booth", "20:00"))
