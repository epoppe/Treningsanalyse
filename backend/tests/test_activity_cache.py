"""Cachekontrakt for beregnede aktivitetsmetrikker."""

import unittest
from unittest.mock import Mock

from app.cache.cache_manager import CacheManager


class ActivityCacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = CacheManager(use_redis=False)

    def test_changed_version_threshold_or_source_misses(self):
        key = self.cache.get_cache_key
        original = key("tss", version="v1", lthr=180, duration=3600)
        self.cache.set_tss("42", 0.0, fingerprint=original)
        self.assertEqual(self.cache.get_tss("42", fingerprint=original), 0.0)
        self.assertIsNone(self.cache.get_tss("42"))
        for version, lthr, duration in (("v2", 180, 3600), ("v1", 175, 3600), ("v1", 180, 7200)):
            fingerprint = key("tss", version=version, lthr=lthr, duration=duration)
            self.assertIsNone(self.cache.get_tss("42", fingerprint=fingerprint))
        self.cache.set_tss("42", 42.0)
        self.assertIsNone(self.cache.get_tss("42", fingerprint=original))

    def test_power_does_not_share_mutable_results(self):
        data = {"zones": {"low": 1}}
        self.cache.set_power("42", data, fingerprint="a")
        data["zones"]["low"] = 2
        hit = self.cache.get_power("42", fingerprint="a")
        self.assertEqual(hit["zones"]["low"], 1)
        hit["zones"]["low"] = 3
        self.assertEqual(self.cache.get_power("42", fingerprint="a")["zones"]["low"], 1)

    def test_exact_invalidation_across_workers_and_redis_fallback(self):
        remote = {"power:42": {"watts": 999}, "tss:42": 999}
        redis = Mock()
        redis.is_available.return_value = True
        redis.get.side_effect = remote.get
        redis.set.side_effect = lambda key, value, ttl: remote.update({key: value})
        redis.delete.side_effect = lambda key: remote.pop(key, None) is not None
        other = CacheManager(use_redis=False)
        self.cache.redis = other.redis = redis

        self.assertIsNone(self.cache.get_power("42", fingerprint="a"))
        self.assertIsNone(self.cache.get_tss("42", fingerprint="a"))
        self.cache.set_power("42", {"watts": 210}, fingerprint="a")
        self.cache.set_tss("42", 100, fingerprint="a")
        self.cache.set_power("420", {"watts": 220}, fingerprint="a")
        self.assertIsNone(other.get_power("42", fingerprint="b"))
        self.assertEqual(other.get_power("42", fingerprint="a"), {"watts": 210})
        result = other.invalidate_activity("42", cache_types=["power"])
        self.assertEqual(result, {"tss": False, "power": True})
        self.assertIsNone(self.cache.get_power("42", fingerprint="a"))
        redis.is_available.return_value = False
        self.assertIsNone(self.cache.get_power("42", fingerprint="a"))
        self.assertEqual(self.cache.get_power("420", fingerprint="a"), {"watts": 220})
        self.assertEqual(self.cache.get_tss("42", fingerprint="a"), 100)
        self.assertIsNone(self.cache.get_tss("42", fingerprint="b"))
        redis.delete.assert_called_once()
        redis.delete_pattern.assert_not_called()
