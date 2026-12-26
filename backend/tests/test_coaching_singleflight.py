"""Samtidige coachingjobber skal dele én beregning."""

from __future__ import annotations

import time
import unittest

from app.services.coaching_job_runner import CoachingJobRunner


class CoachingSingleFlightTests(unittest.TestCase):
    def test_concurrent_submits_reuse_running_job(self):
        runner = CoachingJobRunner()
        calls = {"n": 0}

        def worker():
            calls["n"] += 1
            time.sleep(0.05)
            return {"ok": True}

        jobs = [runner.submit("ctx", worker) for _ in range(5)]
        self.assertEqual(len({job.job_id for job in jobs}), 1)
        deadline = time.time() + 2
        while time.time() < deadline and runner.get("ctx").status not in {"COMPLETE", "FAILED"}:
            time.sleep(0.02)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(runner.get("ctx").status, "COMPLETE")

    def test_older_generation_does_not_replace_newer_job_slot(self):
        runner = CoachingJobRunner()
        first = runner.submit("ctx2", lambda: {"n": 1})
        runner._jobs["ctx2"].status = "COMPLETE"
        second = runner.submit("ctx2", lambda: {"n": 2})
        self.assertNotEqual(first.job_id, second.job_id)
        self.assertGreaterEqual(second.generation, first.generation)
