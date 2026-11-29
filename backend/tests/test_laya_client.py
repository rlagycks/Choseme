"""The real adapter contract is exercised without downloading weights in unit tests."""

import types
import unittest
from unittest.mock import Mock, patch

from gorumi.laya_client import LayaRanker, ModelUnavailable


class LayaClientTests(unittest.TestCase):
    def test_not_loaded_raises(self):
        ranker = LayaRanker("convaiinnovations/laya-multilingual", "a" * 40)
        with self.assertRaises(ModelUnavailable):
            ranker.rank("고르기", [{"id": "a", "name": "책"}], {})

    def test_download_uses_revision_and_only_one_explicit_model(self):
        agent = Mock()
        hub = types.SimpleNamespace(snapshot_download=Mock(return_value="/cache/snapshot"))
        laya = types.SimpleNamespace(Agent=Mock(return_value=agent), __version__="test")
        with patch(
            "gorumi.laya_client.import_module",
            side_effect=lambda name: {"huggingface_hub": hub, "laya": laya}[name],
        ):
            ranker = LayaRanker("convaiinnovations/laya-multilingual", "b" * 40)
            ranker.load()
            ranker.load()
        self.assertTrue(ranker.ready)
        self.assertEqual(hub.snapshot_download.call_count, 1)
        self.assertEqual(hub.snapshot_download.call_args.kwargs["revision"], "b" * 40)
        self.assertEqual(laya.Agent.call_args.args[0], "/cache/snapshot")
        self.assertEqual(laya.Agent.call_args.kwargs, {"device": "cpu"})

    def test_probabilities_return_canonical_ids_in_order(self):
        ranker = LayaRanker("convaiinnovations/laya-multilingual", "c" * 40)
        ranker._agent = Mock()
        ranker._agent.predict.return_value = {
            "answers": {"pick": {"choice": "B", "probabilities": {"A": 0.2, "B": 0.8}}}
        }
        result = ranker.rank(
            "선택", [{"id": "one", "name": "우동"}, {"id": "two", "name": "김밥"}], {}
        )
        self.assertEqual(result, ["two", "one"])
        self.assertEqual(ranker.info()["backend"], "laya")

    def test_bad_prediction_fails_closed(self):
        ranker = LayaRanker("convaiinnovations/laya-multilingual", "c" * 40)
        ranker._agent = Mock()
        ranker._agent.predict.return_value = {"answers": {"pick": {"choice": "Z"}}}
        with self.assertRaises(ModelUnavailable):
            ranker.rank("선택", [{"id": "one", "name": "우동"}], {})

    def test_truncated_input_is_rejected(self):
        ranker = LayaRanker("convaiinnovations/laya-multilingual", "c" * 40)
        ranker._agent = Mock()
        ranker._agent.predict.return_value = {
            "usage": {"truncated": True},
            "answers": {"pick": {"choice": "A", "probabilities": {"A": 1.0}}},
        }
        with self.assertRaises(ModelUnavailable):
            ranker.rank("선택", [{"id": "one", "name": "우동"}], {})

    def test_non_finite_probability_is_rejected(self):
        ranker = LayaRanker("convaiinnovations/laya-multilingual", "c" * 40)
        ranker._agent = Mock()
        ranker._agent.predict.return_value = {
            "answers": {"pick": {"choice": "A", "probabilities": {"A": float("nan")}}}
        }
        with self.assertRaises(ModelUnavailable):
            ranker.rank("선택", [{"id": "one", "name": "우동"}], {})

    def test_download_failure_is_visible(self):
        with patch("gorumi.laya_client.import_module", side_effect=RuntimeError("offline")):
            ranker = LayaRanker("convaiinnovations/laya-multilingual", "d" * 40)
            with self.assertRaises(ModelUnavailable):
                ranker.load()
        self.assertFalse(ranker.ready)
        self.assertIsNotNone(ranker.info()["error"])

    def test_unpinned_revision_rejected(self):
        with self.assertRaises(ValueError):
            LayaRanker("convaiinnovations/laya-multilingual", "main")


if __name__ == "__main__":
    unittest.main()
