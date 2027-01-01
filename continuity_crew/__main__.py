"""Offline command line. The demo owns its generated file under .crew/."""

import argparse
import os
from dataclasses import replace
from datetime import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .context import LocalMockMeko
from .crew import CHECK, PLAN, SCENES, STORY, Pickup, Shoot, rules
from .story import demo, history, replay, report, savings, seed

PATH = Path(".crew/last-return.json")
ROLES = sorted({task.agent for task in STORY})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Continuity Crew | local mock only")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="rebuild the offline example and replay the editor")
    commands.add_parser("seed", help="initialize the example bible if absent")
    ask = commands.add_parser("ask", help="inspect a ranked context slice")
    ask.add_argument("agent", choices=ROLES)
    ask.add_argument("query")
    ask.add_argument("-k", type=int, default=5)
    pickup = commands.add_parser("pickup", help="test a pickup without changing the demo")
    pickup.add_argument("scene", choices=SCENES)
    pickup.add_argument("prop")
    pickup.add_argument("hand", choices=("left", "right"))
    pickup.add_argument("costume")
    pickup.add_argument("position")
    shoot = commands.add_parser("shoot", help="test a same-day shoot without changing the demo")
    shoot.add_argument("usd", type=int)
    shoot.add_argument("location")
    shoot.add_argument("wrap", help="24-hour HH:MM")
    trace = commands.add_parser("trace", help="replay a stored decision by role and optional ID")
    trace.add_argument("agent", choices=ROLES)
    trace.add_argument("id", nargs="?", help="default: latest for this role")
    commands.add_parser("stats", help="rescore stored story decisions")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        if args.command == "demo":
            PATH.parent.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=PATH.parent) as folder:
                staging = Path(folder) / PATH.name
                demo(staging)
                os.replace(staging, PATH)
            print(f"\nSaved {PATH}")
            return
        store = LocalMockMeko(PATH)
        if args.command == "seed":
            if PATH.exists():
                print(f"Already initialized: {PATH}")
            else:
                seed(store)
                print(f"Seeded {PATH} (local mock)")
            return
        if not PATH.exists():
            raise ValueError("No local datapack. Run python3 -m continuity_crew demo or seed.")
        if args.command == "ask":
            result = store.context_search(args.query, args.agent, args.k)
            print(f"LocalMockMeko | {args.agent} | {result.query}")
            print(result.explain())
            print(f"Context: ~{result.cost} of {result.baseline} tokens "
                  f"({savings(result.baseline, result.cost)} saved)")
        elif args.command in ("pickup", "shoot"):
            if args.command == "pickup":
                pickup = Pickup(args.scene, args.prop, args.hand, args.costume, args.position)
                task = replace(CHECK, query=f"{args.scene} match", proposal=pickup)
            else:
                if args.usd < 0:
                    raise ValueError("Cost cannot be negative")
                wrap = time.fromisoformat(args.wrap)
                if wrap.strftime("%H:%M") != args.wrap:
                    raise ValueError("Use HH:MM for wrap time")
                task = replace(PLAN, proposal=Shoot(args.usd, args.location, wrap))
            result = store.context_search(task.query, task.agent, task.k)
            outcome = rules(task, result.items)
            print(f"LocalMockMeko | {task.agent} | read-only trial")
            print(outcome.rationale)
            print(outcome.answer)
            print(result.explain())
        elif args.command == "trace":
            matches = [d for d in store.history(args.agent) if not args.id or d.id == args.id]
            if not matches:
                raise ValueError("No matching decision for this role. Run demo first.")
            replay(matches[-1])
        elif not report(history(store)):
            raise SystemExit(1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Continuity Crew: {exc}") from exc


if __name__ == "__main__":
    main()
