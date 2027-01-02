"""Samtidige analyse-kall skal dele én beregning."""

import threading
import time
import unittest

from app.services.analysis_read_cache import cached_analysis, clear_analysis_read_cache


class AnalysisReadCacheTests(unittest.TestCase):
    def setUp(self):
        clear_analysis_read_cache()

    def tearDown(self):
        clear_analysis_read_cache()

    def test_parallel_callers_share_one_calculation(self):
        started = threading.Barrier(3)
        calls = {"count": 0}
        lock = threading.Lock()

        def factory():
            with lock:
                calls["count"] += 1
            time.sleep(0.2)
            return {"value": 7}

        results = []

        def worker():
            started.wait()
            results.append(cached_analysis(("shared",), factory))

        threads = [threading.Thread(target=worker) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(calls["count"], 1)
        self.assertEqual(results, [{"value": 7}, {"value": 7}, {"value": 7}])
        results[0]["value"] = 1
        self.assertEqual(cached_analysis(("shared",), factory)["value"], 7)
        self.assertEqual(calls["count"], 1)
