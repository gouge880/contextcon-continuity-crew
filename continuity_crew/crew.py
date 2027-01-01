"""Film crew policies. Only run_task has a store, policies see just the ranked slice."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import time

from .context import ContextStore, Decision, Item

SCENES = ("S04", "S05")


@dataclass(frozen=True)
class Pickup:
    scene: str
    prop: str
    hand: str
    costume: str
    position: str


@dataclass(frozen=True)
class Shoot:
    usd: int
    location: str
    wrap: time


@dataclass(frozen=True)
class Task:
    name: str
    agent: str
    query: str
    k: int
    proposal: Pickup | Shoot | None = None


DIRECT = Task("direct", "director", "S04 S05 framing rushes", 6)
LOG = Task("log", "continuity", "S04 S05 lock wardrobe", 4)
CHECK = Task("check", "continuity", "S04 match", 1,
             Pickup("S04", "brass key", "right", "green coat", "west landing"))
EDIT = Task("edit", "editor", "S04 S05 lock match", 4)
PLAN = Task("plan", "producer", "budget cap locations permit schedule curfew", 3,
            Shoot(110, "roof terrace", time(21, 15)))
STORY = (DIRECT, LOG, CHECK, EDIT, PLAN)


@dataclass
class Outcome:
    answer: str
    rationale: str
    # Only explicitly selected fields can be shared. Traces stay private.
    memories: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    artifact: tuple[str, str] | None = None


class MissingEvidence(ValueError):
    """A rule must abstain when its evidence is missing or ambiguous."""


def records(items: Sequence[Item], *tags: str) -> list[dict[str, str]]:
    """Decode the production team's 'key=value | key=value' slate format."""
    return [dict(part.split("=", 1) for part in i.text.split(" | "))
            for i in items if set(tags).issubset(i.tags) and i.scope == "shared"]


def one(items: Sequence[Item], *tags: str) -> dict[str, str]:
    rows = records(items, *tags)
    if len(rows) != 1:
        raise MissingEvidence(f"Need one {' '.join(tags)} record, found {len(rows)}")
    return rows[0]


def slate(**values: str) -> str:
    return " | ".join(f"{key}={value}" for key, value in values.items())


def publish(entries: list[tuple[str, tuple[str, ...]]], rationale: str) -> Outcome:
    return Outcome("\n".join(f"{tags[0]} {text}" for text, tags in entries), rationale, entries)


def direct(items: Sequence[Item]) -> Outcome:
    """Choose a clean take for each setup and commit the creative brief."""
    locks = []
    for scene in SCENES:
        framing = one(items, scene, "framing")
        takes = records(items, scene, "rushes")
        clean = [row for row in takes if row["issue"] == "none"]
        bad = [row for row in takes if row["issue"] != "none"]
        if len(clean) != 1 or not bad:
            raise MissingEvidence(f"Need one clean take and rejected rushes for {scene}")
        choice = clean[0]
        rejects = ", ".join(f"{row['take']} ({row['issue']})" for row in sorted(
            bad, key=lambda row: row["take"]))
        text = slate(look=framing["look"], position=framing["position"],
                     select=choice["take"], reason=choice["strength"], reject=rejects)
        locks.append((text, (scene, "lock")))
    return publish(locks, "Keep the framing brief and choose the only clean take per scene.")


def log_matches(items: Sequence[Item]) -> Outcome:
    """Combine blocking approved by the director with the wardrobe department's notes."""
    matches = []
    for scene in SCENES:
        lock = one(items, scene, "lock")
        costume = one(items, scene, "wardrobe")
        text = slate(prop=costume["prop"], hand=costume["hand"], costume=costume["costume"],
                     position=lock["position"])
        matches.append((text, (scene, "match")))
    return publish(matches, "Carry the director's marks into the prop and costume log.")


def check_pickup(items: Sequence[Item], pickup: Pickup) -> Outcome:
    expected = one(items, pickup.scene, "match")
    fields = ("prop", "hand", "costume", "position")
    differences = [f"{key}={getattr(pickup, key)} should be {key}={expected[key]}"
                   for key in fields if expected[key] != getattr(pickup, key)]
    verdict = "CONFLICT: " + ", ".join(differences) if differences else "MATCH"
    return Outcome(f"{pickup.scene} {verdict}. Reference: " +
                   slate(**{key: expected[key] for key in fields}),
                   "Compare the pickup with the shared match log before rolling.")


def edit(items: Sequence[Item]) -> Outcome:
    lines = []
    for scene in SCENES:
        lock = one(items, scene, "lock")
        match = one(items, scene, "match")
        lines.append(f"{scene} Cut to {lock['select']} ({lock['reason']}) at {match['position']}. "
                     f"Match {match['prop']} in {match['hand']} hand. Reject {lock['reject']}.")
    plan = "\n".join(lines)
    return Outcome(plan, "Follow the director's selects and cut on the key across both marks.",
                   artifact=("edit-plan", plan))


def check_shoot(items: Sequence[Item], shoot: Shoot) -> Outcome:
    limit = int(one(items, "cap")["remaining_usd"])
    locations = one(items, "permit")["locations"].split(",")
    wrap = time.fromisoformat(one(items, "curfew")["wrap"])
    problems = []
    if shoot.usd > limit:
        problems.append(f"${shoot.usd - limit} over budget")
    if shoot.location not in locations:
        problems.append("location outside permit")
    if shoot.wrap > wrap:
        problems.append("late wrap")
    verdict = "HOLD: " + ", ".join(problems) if problems else "APPROVE"
    return Outcome(f"{verdict}. Limits: ${limit}, {' or '.join(locations)}, {wrap:%H:%M}.",
                   f"Check ${shoot.usd} at {shoot.location} through {shoot.wrap:%H:%M} "
                   "against all three constraints.")


def rules(task: Task, items: Sequence[Item]) -> Outcome:
    """Replace this callable to try a model with the same context budget."""
    if isinstance(task.proposal, Pickup):
        return check_pickup(items, task.proposal)
    if isinstance(task.proposal, Shoot):
        return check_shoot(items, task.proposal)
    return {"direct": direct, "log": log_matches, "edit": edit}[task.name](items)


Policy = Callable[[Task, Sequence[Item]], Outcome]


def run_task(store: ContextStore, task: Task, policy: Policy = rules) -> Decision:
    inputs = store.context_search(task.query, task.agent, task.k)
    result = policy(task, inputs.items)
    trace = store.record_decision(task.agent, result.answer, result.rationale, inputs)
    for text, tags in result.memories:
        store.add_memory("shared", task.agent, text, tags)
    if result.artifact:
        store.put_artifact(*result.artifact)
    return trace
