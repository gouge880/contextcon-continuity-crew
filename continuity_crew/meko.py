"""Live Meko adapter over the official MCP endpoint (stdlib only).

Tool names and inputs follow https://docs.mekodata.ai/reference/mcp-server/
(checked 2026-12-31): one MCP URL for every datapack, ``datapack_id`` passed
per call, API key as ``Authorization: Bearer`` plus a ``User-Agent`` header,
and no retired tool-level ``scope`` argument. Free plan needs no card.

Mapping onto Meko primitives:
- private memory  -> ``memory_add``
- shared memory / knowledge -> ``memory_add`` then ``memory_promote``
  (promotion moves it into the datapack's shared knowledge layer)
- conversation    -> ``conversation_create`` (session_id dedup) +
  ``conversation_add_message`` with a deterministic ``seed``
- decision trace  -> private ``memory_add`` carrying a JSON trace marker,
  mirrored into the agent conversation, plus ``track_token_usage``
- artifact        -> ``artifact_put`` (content-addressed, idempotent)
- recall          -> ``context_search`` (memory / knowledge_base /
  conversation buckets flattened in that order)

Not yet verified against a live datapack; the transport is injectable so the
request shapes are unit-tested offline. Live verification still needs a free
Meko account, a datapack and an API key.
"""

import base64
import hashlib
import json
import os
import urllib.request
from collections.abc import Callable, Sequence
from typing import Any

from .context import Decision, Hit, Item, Scope, Search, terms, tokens

DEFAULT_MCP_URL = "https://mcp.mekodata.ai/mcp"
TRACE_MARKER = "[continuity-trace] "

# transport(method, params) -> JSON-RPC result dict
Transport = Callable[[str, dict], dict]


class MekoError(RuntimeError):
    """A Meko tool call failed; carries the server's own message."""


def _extract_payload(result: dict) -> Any:
    """MCP tools/call results carry JSON in structuredContent or text parts."""
    if result.get("isError"):
        text = " ".join(p.get("text", "") for p in result.get("content", [])
                        if isinstance(p, dict))
        raise MekoError(text.strip() or "Meko tool call failed")
    if isinstance(result.get("structuredContent"), (dict, list)):
        return result["structuredContent"]
    for part in result.get("content", []):
        if isinstance(part, dict) and part.get("type") == "text":
            try:
                return json.loads(part["text"])
            except (ValueError, KeyError):
                return {"text": part.get("text", "")}
    return result


class _HttpTransport:
    """MCP streamable-HTTP JSON-RPC: initialize once, then tools/call."""

    def __init__(self, url: str, api_key: str, timeout: float = 30.0):
        self._url, self._key, self._timeout = url, api_key, timeout
        self._session: str | None = None
        self._next_id = 0
        self._ready = False

    def _post(self, payload: dict) -> dict | None:
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "continuity-crew/1.0",
        }
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        request = urllib.request.Request(
            self._url, data=json.dumps(payload).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=self._timeout) as response:
            self._session = response.headers.get("Mcp-Session-Id", self._session)
            body = response.read().decode("utf-8", "replace").strip()
        if not body:
            return None
        if body.startswith("{"):
            return json.loads(body)
        payload_out = None
        for line in body.splitlines():  # SSE framing: last data: line wins
            if line.startswith("data:"):
                payload_out = json.loads(line[5:].strip())
        return payload_out

    def __call__(self, method: str, params: dict) -> dict:
        if not self._ready:
            self._ready = True  # set first so initialize itself passes through
            self._rpc("initialize", {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "continuity-crew", "version": "1.0"},
            })
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self._rpc(method, params)

    def _rpc(self, method: str, params: dict) -> dict:
        self._next_id += 1
        reply = self._post({"jsonrpc": "2.0", "id": self._next_id,
                            "method": method, "params": params}) or {}
        if "error" in reply:
            raise MekoError(f"{method}: {reply['error']}")
        return reply.get("result", {})


class MekoAdapter:
    """ContextStore backed by a live Meko datapack."""

    def __init__(self, transport: Transport | None = None):
        self._key = os.getenv("MEKO_API_KEY", "").strip()
        self._url = os.getenv("MEKO_MCP_URL", "").strip() or DEFAULT_MCP_URL
        self.datapack = (os.getenv("MEKO_DATAPACK", "").strip()
                         or os.getenv("MEKO_DATAPACK_ID", "").strip())
        if transport is None and not (self._key and self.datapack):
            raise RuntimeError(
                "Export MEKO_API_KEY, MEKO_MCP_URL (optional, defaults to "
                f"{DEFAULT_MCP_URL}) and MEKO_DATAPACK (datapack id or name). "
                "Use LocalMockMeko for offline runs.")
        self._transport = transport or _HttpTransport(self._url, self._key)
        self._conversations: dict[str, str] = {}

    # -- plumbing ---------------------------------------------------------
    def _call(self, tool: str, **arguments: Any) -> Any:
        arguments = {k: v for k, v in arguments.items() if v is not None}
        arguments.setdefault("datapack_id", self.datapack)
        result = self._transport("tools/call",
                                 {"name": tool, "arguments": arguments})
        return _extract_payload(result)

    def _conversation(self, agent: str) -> str:
        if agent not in self._conversations:
            created = self._call(
                "conversation_create", agent_id=agent,
                session_id=f"continuity-crew-{agent}",
                title=f"Continuity Crew · {agent}")
            cid = created.get("conversation_id") or created.get("id")
            if not cid:
                raise MekoError(f"conversation_create returned no id: {created!r}")
            self._conversations[agent] = str(cid)
        return self._conversations[agent]

    @staticmethod
    def _item_id(payload: Any, fallback_text: str) -> str:
        if isinstance(payload, dict):
            for key in ("memory_id", "id", "message_id", "content_hash"):
                if payload.get(key):
                    return str(payload[key])
        digest = hashlib.sha256(fallback_text.encode()).hexdigest()[:12]
        return f"meko-{digest}"

    # -- ContextStore -----------------------------------------------------
    def add_memory(self, scope: Scope, agent: str, text: str,
                   tags: Sequence[str]) -> Item:
        payload = self._call(
            "memory_add", text=text, agent_id=agent,
            conversation_id=self._conversation(agent),
            metadata={"kind": "memory", "scope": scope, "tags": list(tags)})
        item_id = self._item_id(payload, text)
        if scope == "shared":
            self._call("memory_promote", memory_ids=[item_id], agent_id=agent,
                       conversation_id=self._conversation(agent))
        return Item(item_id, "memory", agent, scope, text, tuple(tags))

    def add_knowledge(self, text: str, tags: Sequence[str]) -> Item:
        payload = self._call(
            "memory_add", text=text, agent_id="bible",
            conversation_id=self._conversation("bible"),
            metadata={"kind": "knowledge", "scope": "shared", "tags": list(tags)})
        item_id = self._item_id(payload, text)
        self._call("memory_promote", memory_ids=[item_id], agent_id="bible",
                   conversation_id=self._conversation("bible"))
        return Item(item_id, "knowledge", "bible", "shared", text, tuple(tags))

    def record_conversation(self, agent: str, text: str,
                            tags: Sequence[str]) -> Item:
        seed = hashlib.sha256(f"{agent}\0{text}".encode()).hexdigest()
        payload = self._call(
            "conversation_add_message",
            conversation_id=self._conversation(agent), agent_id=agent,
            input=f"[{agent}] {' '.join(tags)}".strip(), output=text,
            seed=seed, metadata={"tags": list(tags)})
        return Item(self._item_id(payload, text), "conversation", agent,
                    "shared", text, tuple(tags))

    def put_artifact(self, name: str, content: str) -> Item:
        payload = self._call(
            "artifact_put", filename=name, agent_id="crew",
            conversation_id=self._conversation("crew"),
            content_base64=base64.b64encode(content.encode()).decode(),
            content_type="text/plain; charset=utf-8")
        return Item(self._item_id(payload, content), "artifact", "crew",
                    "shared", content, (name,))

    def context_search(self, query: str, agent: str, k: int = 5) -> Search:
        if k < 1 or not terms(query) or not agent.strip():
            raise ValueError("Supply an agent, a query with words and a positive k")
        payload = self._call(
            "context_search", query=query, agent_id=agent, limit=k,
            conversation_id=self._conversation(agent))
        words = set(terms(query))
        hits: list[Hit] = []
        buckets = payload if isinstance(payload, dict) else {}
        for bucket, kind in (("memory", "memory"),
                             ("knowledge_base", "knowledge"),
                             ("conversation", "conversation")):
            rows = buckets.get(bucket) or []
            if isinstance(rows, dict):  # bucket may wrap its rows
                rows = rows.get("results") or rows.get("items") or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                text = str(row.get("text") or row.get("content") or "")
                if not text or TRACE_MARKER in text:
                    continue  # decision traces are replayed via history()
                meta = row.get("metadata") or {}
                item = Item(
                    str(row.get("memory_id") or row.get("id") or
                        self._item_id(row, text)),
                    str(meta.get("kind") or kind),
                    str(row.get("agent_id") or meta.get("agent") or agent),
                    "shared" if bucket != "memory" else
                    ("shared" if meta.get("scope") == "shared" else "private"),
                    text, tuple(meta.get("tags") or ()))
                matched = tuple(sorted(words.intersection(terms(text))))
                score = int(round(float(row.get("score") or 0) * 100)) \
                    if row.get("score") is not None else len(matched)
                hits.append(Hit(item, score, matched))
        hits = hits[:k]
        # Live baseline (full-context cost) is not returned by Meko; report
        # the slice cost as its own baseline rather than inventing savings.
        return Search(query, tuple(hits), tokens("\n".join(
            h.item.render() for h in hits)))

    def record_decision(self, agent: str, decision: str, rationale: str,
                        inputs: Search) -> Decision:
        trace = {
            "decision": decision, "rationale": rationale,
            "query": inputs.query, "baseline": inputs.baseline,
            "cost": inputs.cost,
            "hits": [{"id": h.item.id, "kind": h.item.kind,
                      "agent": h.item.agent, "scope": h.item.scope,
                      "text": h.item.text, "tags": list(h.item.tags),
                      "score": h.score, "matched": list(h.matched)}
                     for h in inputs.hits],
        }
        text = (f"{decision} Why: {rationale}\n"
                f"{TRACE_MARKER}{json.dumps(trace, ensure_ascii=False)}")
        payload = self._call(
            "memory_add", text=text, agent_id=agent,
            conversation_id=self._conversation(agent),
            metadata={"kind": "decision", "scope": "private"})
        decision_id = self._item_id(payload, text)
        self._call(
            "conversation_add_message",
            conversation_id=self._conversation(agent), agent_id=agent,
            input=inputs.query, output=decision, reasoning=rationale,
            plan=[decision],
            seed=hashlib.sha256(decision_id.encode()).hexdigest())
        self._call(
            "track_token_usage", conversation_id=self._conversation(agent),
            name=f"decision:{decision_id}", input_tokens=inputs.baseline,
            output_tokens=inputs.cost,
            total_tokens=inputs.baseline + inputs.cost)
        return Decision(decision_id, agent, decision, rationale, inputs)

    def history(self, agent: str) -> list[Decision]:
        """Replay traces from private decision memories, newest page first."""
        decisions: list[Decision] = []
        page = 1
        while True:
            payload = self._call(
                "memory_get_all", agent_id=agent, page=page, page_size=100,
                conversation_id=self._conversation(agent))
            rows = payload.get("memories") or payload.get("results") or [] \
                if isinstance(payload, dict) else []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                text = str(row.get("text") or row.get("content") or "")
                if TRACE_MARKER not in text:
                    continue
                if str(row.get("agent_id") or agent) != agent:
                    continue
                trace = json.loads(text.split(TRACE_MARKER, 1)[1])
                hits = tuple(
                    Hit(Item(h["id"], h["kind"], h["agent"], h["scope"],
                             h["text"], tuple(h["tags"])),
                        h["score"], tuple(h["matched"]))
                    for h in trace["hits"])
                decisions.append(Decision(
                    str(row.get("memory_id") or row.get("id") or
                        self._item_id(row, text)),
                    agent, trace["decision"], trace["rationale"],
                    Search(trace["query"], hits, trace["baseline"])))
            total_pages = payload.get("total_pages", 1) \
                if isinstance(payload, dict) else 1
            if page >= int(total_pages or 1):
                break
            page += 1
        decisions.reverse()  # memory_get_all is newest-first
        return decisions
