"""Offline request-shape tests for the live Meko adapter (fake transport)."""

import json
import os
import unittest
from unittest.mock import patch

from continuity_crew.context import Hit, Item, Search
from continuity_crew.meko import MekoAdapter, MekoError


class FakeMeko:
    """Records tools/call requests and replies like the documented server."""

    def __init__(self):
        self.calls = []
        self.memories = []

    def __call__(self, method, params):
        assert method == "tools/call"
        tool, args = params["name"], params["arguments"]
        self.calls.append((tool, args))
        if tool == "conversation_create":
            payload = {"conversation_id": f"conv-{args['agent_id']}"}
        elif tool == "memory_add":
            mid = f"mem-{len(self.memories) + 1}"
            self.memories.append({"memory_id": mid, "text": args["text"],
                                  "agent_id": args["agent_id"],
                                  "metadata": args.get("metadata", {})})
            payload = {"memory_id": mid}
        elif tool == "memory_get_all":
            payload = {"memories": list(reversed(self.memories)),
                       "total_pages": 1}
        elif tool == "context_search":
            payload = {
                "memory": [{"memory_id": "m1", "agent_id": "director",
                            "text": "brass key stays in the left hand",
                            "score": 0.91,
                            "metadata": {"scope": "shared",
                                         "tags": ["S05", "match"]}}],
                "knowledge_base": [{"id": "k1",
                                    "text": "S05 doorway mark, green coat"}],
                "conversation": [],
            }
        elif tool == "artifact_put":
            payload = {"content_hash": "abc123"}
        elif tool == "conversation_add_message":
            payload = {"message_id": "msg-1"}
        else:  # memory_promote, track_token_usage
            payload = {"ok": True}
        return {"content": [{"type": "text", "text": json.dumps(payload)}]}

    def tools(self):
        return [tool for tool, _ in self.calls]


class MekoAdapterTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMeko()
        env = {"MEKO_API_KEY": "test-key", "MEKO_DATAPACK": "last-return"}
        with patch.dict(os.environ, env, clear=True):
            self.adapter = MekoAdapter(transport=self.fake)

    def test_every_call_carries_datapack_and_no_scope(self):
        self.adapter.add_memory("private", "editor", "note", ("S05",))
        for _, args in self.fake.calls:
            self.assertEqual(args["datapack_id"], "last-return")
            self.assertNotIn("scope", args)

    def test_shared_memory_is_promoted_private_is_not(self):
        self.adapter.add_memory("private", "editor", "draft idea", ())
        self.assertNotIn("memory_promote", self.fake.tools())
        item = self.adapter.add_memory("shared", "director", "take 04B", ("S04",))
        self.assertIn("memory_promote", self.fake.tools())
        promote = [a for t, a in self.fake.calls
                   if t == "memory_promote"][0]
        self.assertEqual(promote["memory_ids"], [item.id])

    def test_context_search_flattens_buckets(self):
        result = self.adapter.context_search("brass key S05", "editor", 5)
        self.assertEqual([h.item.id for h in result.hits], ["m1", "k1"])
        self.assertEqual(result.hits[0].item.tags, ("S05", "match"))
        self.assertIn("key", result.hits[0].matched)
        self.assertEqual(result.baseline, result.cost)  # no invented savings

    def test_decision_round_trips_through_history(self):
        hit = Hit(Item("m1", "memory", "director", "shared",
                       "brass key left hand", ("S05",)), 91, ("key",))
        inputs = Search("key S05", (hit,), 120)
        made = self.adapter.record_decision(
            "editor", "Use 04B", "eyeline matches", inputs)
        self.assertIn("track_token_usage", self.fake.tools())
        replayed = self.adapter.history("editor")
        self.assertEqual(len(replayed), 1)
        self.assertEqual(replayed[0].id, made.id)
        self.assertEqual(replayed[0].inputs.hits[0].item.text,
                         "brass key left hand")
        self.assertEqual(self.adapter.history("director"), [])

    def test_artifact_and_conversation_shapes(self):
        art = self.adapter.put_artifact("assembly", "fine cut")
        self.assertEqual(art.id, "abc123")
        put = [a for t, a in self.fake.calls if t == "artifact_put"][0]
        self.assertEqual(put["filename"], "assembly")
        msg = self.adapter.record_conversation("director", "pick 04B", ("S04",))
        self.assertEqual(msg.id, "msg-1")
        add = [a for t, a in self.fake.calls
               if t == "conversation_add_message"][0]
        self.assertTrue(add["seed"])  # deterministic dedup seed present

    def test_tool_error_surfaces(self):
        def failing(method, params):
            return {"isError": True,
                    "content": [{"type": "text",
                                 "text": "free_tier_limit_reached"}]}
        with patch.dict(os.environ, {"MEKO_API_KEY": "k",
                                     "MEKO_DATAPACK": "d"}, clear=True):
            adapter = MekoAdapter(transport=failing)
        with self.assertRaisesRegex(MekoError, "free_tier_limit_reached"):
            adapter.context_search("key", "editor", 1)


if __name__ == "__main__":
    unittest.main()
