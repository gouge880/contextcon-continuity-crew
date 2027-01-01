"""Storage, retrieval, isolation and live boundary checks."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from continuity_crew.context import LocalMockMeko, prompt, tokens
from continuity_crew.meko import MekoAdapter


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "pack.json"
        self.store = LocalMockMeko(self.path)

    def test_persistence_and_datapack_isolation(self) -> None:
        a = self.store.add_knowledge("Coat is green", ["wardrobe"])
        b = self.store.record_conversation("director", "Confirm green", ["wardrobe"])
        reopened = LocalMockMeko(self.path)
        self.assertEqual(reopened.context_search("wardrobe", "editor").items, (b, a))
        with self.assertRaisesRegex(ValueError, "datapack"):
            LocalMockMeko(self.path, "another-film")

    def test_private_records_excluded_before_ranking_and_costing(self) -> None:
        shared = self.store.add_memory("shared", "director", "key left", ["prop"])
        private = self.store.add_memory("private", "director", "key key secret", ["key"])
        own = self.store.context_search("key", "director", 1)
        self.assertEqual(own.items, (private,))
        self.store.record_decision("director", "secret", "hold", own)
        with self.assertRaises(ValueError):
            self.store.record_decision("editor", "leak", "no", own)
        editor = LocalMockMeko(self.path)
        other = editor.context_search("key secret", "editor", 1)
        self.assertEqual(other.items, (shared,))
        self.assertEqual(other.baseline, tokens(prompt([shared])))
        self.assertEqual(other.missing, ["secret"])
        self.assertEqual(editor.history("editor"), [])

    def test_rank_cost_and_missing_terms(self) -> None:
        self.store.add_knowledge("blue", ["coat"])
        self.store.add_knowledge("KEY key key key", [])
        self.store.add_knowledge("key", [])
        result = self.store.context_search("key blue unseen", "director", 1)
        self.assertEqual(result.hits[0].score, 6)
        self.assertEqual(result.missing, ["blue", "unseen"])
        self.assertIn("matched key", result.explain())
        empty = self.store.context_search("nothing", "editor", 1)
        self.assertEqual(empty.cost, 0)
        self.assertEqual(empty.missing, ["nothing"])
        with self.assertRaises(ValueError):
            self.store.context_search("key", "editor", 0)

    def test_version_history_survives_reopen(self) -> None:
        first = self.store.put_artifact("assembly", "rough cut")
        self.store.put_artifact("poster", "blue")
        second = LocalMockMeko(self.path).put_artifact("assembly", "fine cut")
        self.assertEqual((first.version, second.version), (1, 2))
        hits = LocalMockMeko(self.path).context_search("assembly", "editor", 2)
        self.assertEqual(hits.items, (second, first))

    def test_replay_uses_original_evidence_after_new_writes(self) -> None:
        self.store.add_memory("shared", "director", "take A", ["lock"])
        inputs = self.store.context_search("lock", "editor", 1)
        trace = self.store.record_decision("editor", "Cut A", "locked", inputs)
        self.store.add_memory("shared", "director", "take B", ["lock"])
        fresh = LocalMockMeko(self.path)
        self.assertNotEqual(fresh.context_search("lock", "editor", 1), inputs)
        with patch.object(fresh, "context_search", side_effect=AssertionError):
            self.assertEqual(fresh.history("editor"), [trace])


class AdapterTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_unconfigured_adapter(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "MEKO_API_KEY.*MEKO_MCP_URL.*MEKO_DATAPACK"):
            MekoAdapter()

    @patch.dict(os.environ, MEKO_API_KEY="placeholder", MEKO_DATAPACK="film")
    def test_configured_adapter_defaults_to_official_mcp_url(self) -> None:
        adapter = MekoAdapter()
        self.assertEqual(adapter.datapack, "film")
        self.assertEqual(adapter._url, "https://mcp.mekodata.ai/mcp")
