"""Fictional production, independent fact fixtures and a reproducible demo."""

import json
import re
import textwrap
from pathlib import Path

from .context import ContextStore, Decision, LocalMockMeko
from .crew import STORY, Pickup, Task, run_task

DATA = Path(__file__).with_name("data")
FACTS: dict[str, dict[str, list[str]]] = json.loads((DATA / "facts.json").read_text("utf-8"))


def seed(store: ContextStore) -> None:
    """Load the production bible into an empty pack. Keep tentative ideas private."""
    for tags, text in json.loads((DATA / "bible.json").read_text("utf-8")):
        store.add_knowledge(text, tags)
    store.add_memory("private", "director", "Consider a dream ending. Do not pitch yet.",
                     ["alternate", "ending"])
    store.record_conversation("director", "Crew huddle: send the approved marks to continuity. "
                              "Hold the cut until the pickup is checked.", ["week2"])
    store.put_artifact("edit-plan", "Assembly draft. Leave the stairs and vestibule open.")


def coverage(task: Task, trace: Decision) -> tuple[int, int, list[str]]:
    """A fact counts only in both the retrieved scene evidence and its answer line."""
    missing = []
    total = 0
    for scene, facts in FACTS[task.name].items():
        evidence = "\n".join(i.text for i in trace.inputs.items if not scene or scene in i.tags)
        answer = "\n".join(line for line in trace.decision.splitlines()
                           if not scene or line.startswith(scene + " "))
        for fact in facts:
            total += 1
            phrase = re.compile(r"(?<!\w)" + re.escape(fact) + r"(?!\w)")
            if not phrase.search(evidence) or not phrase.search(answer):
                missing.append(f"{scene} {fact}".strip())
    return total - len(missing), total, missing


def savings(baseline: int, cost: int) -> str:
    return f"{100 * (1 - cost / baseline):.1f}%" if baseline else "n/a"


def history(store: ContextStore) -> list[tuple[Task, Decision]]:
    """Join known demo tasks with their traces without repeating any searches."""
    rows = []
    for task in STORY:
        for trace in store.history(task.agent):
            if trace.inputs.query == task.query:
                rows.append((task, trace))
    return rows


def report(rows: list[tuple[Task, Decision]]) -> bool:
    """Print context-only costs. Aggregate as a ratio of sums."""
    if not rows:
        print("No story traces. Run demo first.")
        return False
    print("\nEstimated context tokens (ceil(chars/4)) | facts in BOTH slice and answer")
    print(f"{'Task':<20} {'Full':>7} {'Slice':>7} {'Saved':>8} {'Facts':>7}")
    full = cost = found = count = 0
    for task, trace in rows:
        inputs = trace.inputs
        got, total, missing = coverage(task, trace)
        label = f"{task.agent}/{task.name}"
        print(f"{label:<20} {inputs.baseline:>7} {inputs.cost:>7} "
              f"{savings(inputs.baseline, inputs.cost):>8} {f'{got}/{total}':>7}")
        if missing:
            print("  Missing facts: " + ", ".join(missing))
        full += inputs.baseline
        cost += inputs.cost
        found += got
        count += total
    print(f"{'Total':<20} {full:>7} {cost:>7} {savings(full, cost):>8} {f'{found}/{count}':>7}")
    return found == count


def replay(trace: Decision) -> None:
    inputs = trace.inputs
    print(f"Replay {trace.id} | {trace.agent} | query: {inputs.query}")
    print(inputs.explain())
    print("Decision:\n" + textwrap.indent(trace.decision, "  "))
    print("Why:", trace.rationale)
    print(f"Context: ~{inputs.cost} of {inputs.baseline} tokens "
          f"({savings(inputs.baseline, inputs.cost)} saved)")


def demo(path: Path) -> None:
    """Build a fresh story. State crosses the session boundary only through JSON."""
    print("CONTINUITY CREW / Last Return")
    print("LocalMockMeko | offline development stand-in | no live Meko or LLM calls")
    store = LocalMockMeko(path)
    seed(store)
    print(f"Datapack: {store.datapack} | production bible and edit-plan v1 loaded")
    print("\nSESSION 1 / Week 2 / Stairs and vestibule")
    for task in STORY:
        if task.name == "edit":
            store = LocalMockMeko(path)
            print("\nSESSION 2 / Week 4 / Fresh JSON store instance, no re-brief")
        if isinstance(task.proposal, Pickup):
            pickup = task.proposal
            print(f"Pickup proposal: {pickup.scene} with the {pickup.prop} in the {pickup.hand} hand.")
        trace = run_task(store, task)
        print(f"[{trace.id}] {task.agent.upper()} / {task.name}")
        print(textwrap.indent(trace.decision, "  "))
        print("  " + trace.rationale)
        if task.name in ("direct", "log"):
            print("  Published shared memory for S04 and S05.")
        if task.name == "edit":
            print("  Saved edit-plan v2.")
    rows = history(LocalMockMeko(path))
    if not report(rows):
        raise ValueError("Incomplete coverage. Inspect missing facts above.")
    print()
    replay(next(trace for task, trace in rows if task.name == "edit"))
