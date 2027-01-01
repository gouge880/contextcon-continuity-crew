"""Context boundary and a single-writer, append-only local mock of a datapack."""

import json
import os
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, Protocol

Scope = Literal["private", "shared"]


def tokens(text: str) -> int:
    """Approximate context tokens by rounding up once per rendered prompt."""
    return (len(text) + 3) // 4


def terms(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    agent: str
    scope: Scope
    text: str
    tags: tuple[str, ...]
    version: int = 0

    def render(self) -> str:
        version = f" v{self.version}" if self.version else ""
        source = " ".join((self.agent, *self.tags))
        return f"[{self.id} {self.kind}{version} {source}] {self.text}"


def prompt(items: Iterable[Item]) -> str:
    return "\n".join(item.render() for item in items)


@dataclass(frozen=True)
class Hit:
    item: Item
    score: int
    matched: tuple[str, ...]

    @property
    def cost(self) -> int:
        return tokens(self.item.render())


@dataclass(frozen=True)
class Search:
    query: str
    hits: tuple[Hit, ...]
    baseline: int

    @property
    def items(self) -> tuple[Item, ...]:
        return tuple(hit.item for hit in self.hits)

    @property
    def cost(self) -> int:
        return tokens(prompt(self.items))

    @property
    def missing(self) -> list[str]:
        covered = {word for hit in self.hits for word in hit.matched}
        return sorted(set(terms(self.query)) - covered)

    def explain(self) -> str:
        lines = [
            f"  {hit.item.render()} (score {hit.score}, ~{hit.cost} tokens, "
            f"matched {', '.join(hit.matched)})" for hit in self.hits
        ]
        lines.append("  Missing query terms in slice: " + (", ".join(self.missing) or "none"))
        return "\n".join(lines)


@dataclass(frozen=True)
class Decision:
    id: str
    agent: str
    decision: str
    rationale: str
    inputs: Search


class ContextStore(Protocol):
    """The crew needs only a datapack, six context operations and trace history."""

    @property
    def datapack(self) -> str: ...
    def add_memory(self, scope: Scope, agent: str, text: str, tags: Sequence[str]) -> Item: ...
    def add_knowledge(self, text: str, tags: Sequence[str]) -> Item: ...
    def record_conversation(self, agent: str, text: str, tags: Sequence[str]) -> Item: ...
    def record_decision(self, agent: str, decision: str, rationale: str, inputs: Search) -> Decision: ...
    def put_artifact(self, name: str, content: str) -> Item: ...
    def context_search(self, query: str, agent: str, k: int) -> Search: ...
    def history(self, agent: str) -> list[Decision]: ...


class LocalMockMeko:
    """Development stand-in. One JSON file per datapack. Reopen for a new session."""

    def __init__(self, path: Path, datapack: str = "last-return"):
        self.path = path
        self.datapack = datapack
        self._items: dict[str, Item] = {}
        self._traces: dict[str, dict] = {}
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("schema") != 1 or raw.get("datapack") != datapack:
                raise ValueError(f"Expected Continuity Crew schema 1, datapack {datapack!r}")
            for row in raw["items"]:
                row["tags"] = tuple(row["tags"])
                item = Item(**row)
                self._items[item.id] = item
            self._traces = raw["traces"]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"schema": 1, "datapack": self.datapack,
                "items": [asdict(item) for item in self._items.values()], "traces": self._traces}
        with NamedTemporaryFile("w", dir=self.path.parent, encoding="utf-8", delete=False) as tmp:
            try:
                json.dump(data, tmp, ensure_ascii=False, indent=2)
                tmp.write("\n")
                tmp.close()
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)

    def _append(self, kind: str, agent: str, text: str, tags: Sequence[str],
                scope: Scope = "shared", version: int = 0, trace: dict | None = None) -> Item:
        if scope not in ("private", "shared") or not agent.strip() or not text.strip():
            raise ValueError("Expected private/shared scope, agent and nonempty text")
        key = f"C{len(self._items) + 1:03d}"
        item = Item(key, kind, agent, scope, text, tuple(tags), version)
        self._items[key] = item
        if trace is not None:
            self._traces[key] = trace
        try:
            self._save()
        except Exception:
            del self._items[key]
            self._traces.pop(key, None)
            raise
        return item

    def add_memory(self, scope: Scope, agent: str, text: str, tags: Sequence[str]) -> Item:
        return self._append("memory", agent, text, tags, scope)

    def add_knowledge(self, text: str, tags: Sequence[str]) -> Item:
        return self._append("knowledge", "bible", text, tags)

    def record_conversation(self, agent: str, text: str, tags: Sequence[str]) -> Item:
        return self._append("conversation", agent, text, tags)

    def put_artifact(self, name: str, content: str) -> Item:
        version = 1 + sum(i.kind == "artifact" and i.tags == (name,) for i in self._items.values())
        return self._append("artifact", "crew", content, (name,), version=version)

    def _visible(self, agent: str) -> list[Item]:
        return [i for i in self._items.values() if i.scope == "shared" or i.agent == agent]

    def context_search(self, query: str, agent: str, k: int = 5) -> Search:
        """Reward term coverage, capped frequency and explicit tags. Newer wins ties."""
        if k < 1 or not terms(query) or not agent.strip():
            raise ValueError("Supply an agent, a query with words and a positive k")
        visible = self._visible(agent)
        words = set(terms(query))
        hits = []
        for item in reversed(visible):
            freq = Counter(terms(" ".join((*item.tags, item.text))))
            matched = tuple(sorted(words.intersection(freq)))
            if matched:
                labels = set(terms(" ".join(item.tags)))
                score = sum(3 + min(freq[word], 3) + 3 * (word in labels) for word in matched)
                hits.append(Hit(item, score, matched))
        hits.sort(key=lambda hit: -hit.score)
        return Search(query, tuple(hits[:k]), tokens(prompt(visible)))

    def record_decision(self, agent: str, decision: str, rationale: str, inputs: Search) -> Decision:
        """Keep traces owner-only. Refer to immutable inputs without copying full prompts."""
        allowed = {i.id: i for i in self._visible(agent)}
        if any(allowed.get(i.id) != i for i in inputs.items):
            raise ValueError("Trace inputs must be visible in this datapack")
        trace = {"decision": decision, "rationale": rationale, "query": inputs.query,
                 "baseline": inputs.baseline, "cost": inputs.cost,
                 "hits": [{"id": h.item.id, "score": h.score, "matched": h.matched}
                          for h in inputs.hits]}
        item = self._append("decision", agent, f"{decision} Why: {rationale}", (), "private",
                            trace=trace)
        return Decision(item.id, agent, decision, rationale, inputs)

    def history(self, agent: str) -> list[Decision]:
        """Rehydrate the original ranked slice. Never re-run retrieval during replay."""
        decisions = []
        for key, row in self._traces.items():
            if self._items[key].agent != agent:
                continue
            hits = tuple(Hit(self._items[h["id"]], h["score"], tuple(h["matched"]))
                         for h in row["hits"])
            inputs = Search(row["query"], hits, row["baseline"])
            if inputs.cost != row["cost"]:
                raise ValueError(f"Trace {key} has inconsistent context cost")
            decisions.append(Decision(key, agent, row["decision"], row["rationale"], inputs))
        return decisions
