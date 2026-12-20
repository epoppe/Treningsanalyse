"""Reelle spawn-barn; unngå å laste resten av applikasjonen i testarbeiderne."""

import multiprocessing
import os
import struct
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from app.services.sync_modules.metric_isolation import IsolatedMetricCalculator


def _worker(task, conn):
    activity_id = task["activity_id"]
    if activity_id == "partial":
        # Lengdeprefiks + bare første byte av en multiprocessing-melding.
        os.write(conn.fileno(), struct.pack("!i", 5000) + b"x")
        time.sleep(30)
    elif activity_id == "crash":
        os._exit(17)
    elif activity_id == "empty":
        return
    elif activity_id == "bad":
        conn.send("ikke et resultat")
    else:
        conn.send({
            "activity_id": activity_id,
            "method": multiprocessing.get_start_method(),
            "data": "x" * (5 * 1024 * 1024) if activity_id == "large" else "",
        })
        if activity_id == "hang_after_send":
            time.sleep(30)


def _snapshot(conn):
    conn.send({"ok": True, "data": "x" * (5 * 1024 * 1024)})


class ProcessLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.calc = IsolatedMetricCalculator(
            None, activity_target=_worker, snapshot_target=_snapshot,
            timeout_seconds=5, snapshot_timeout_seconds=5,
        )
        self.addCleanup(self.calc.close)
        self.before = set(multiprocessing.active_children())

    def tearDown(self):
        self.assertIsNone(self.calc._proc)
        self.assertFalse(set(multiprocessing.active_children()) - self.before)
        self.assertFalse(any(t.name == "metric-recv" for t in threading.enumerate()))

    def test_large_messages_are_drained_before_exit(self):
        result = self.calc.calculate("large")
        self.assertEqual(result["method"], "spawn")
        self.assertEqual(len(result["data"]), 5 * 1024 * 1024)
        self.assertTrue(self.calc.recalculate_snapshots()["ok"])

    @unittest.skipUnless(os.name == "posix", "Rått pipe-prefiks er POSIX-spesifikt")
    def test_partial_message_cannot_block_recv_past_deadline(self):
        self.calc.timeout = 1
        start = time.monotonic()
        self.assertTrue(self.calc.calculate("partial")["timed_out"])
        self.assertLess(time.monotonic() - start, 4)
        self.assertFalse(self.calc.calculate("next")["isolated_failure"])

    def test_completed_message_does_not_mask_hung_process(self):
        self.calc.timeout = 1
        self.assertTrue(self.calc.calculate("hang_after_send")["timed_out"])

    def test_crash_eof_invalid_payload_and_unpicklable_target_are_isolated(self):
        for key in ("crash", "empty", "bad"):
            with self.subTest(key=key):
                result = self.calc.calculate(key)
                self.assertTrue(result["isolated_failure"])
                self.assertFalse(result["timed_out"])
        self.calc._activity_target = lambda *_: None
        self.assertTrue(self.calc.calculate("start")["isolated_failure"])

    def test_start_failure_closes_both_ends_and_process_handle(self):
        self.calc._ctx = MagicMock()
        parent, child = MagicMock(), MagicMock()
        self.calc._ctx.Pipe.return_value = parent, child
        proc = self.calc._ctx.Process.return_value
        proc.pid = None
        proc.start.side_effect = OSError("spawn")
        self.assertTrue(self.calc.calculate("1")["isolated_failure"])
        parent.close.assert_called_once()
        child.close.assert_called_once()
        proc.close.assert_called_once()

    def test_interrupt_after_start_always_reaps_process(self):
        with patch("threading.Thread.start", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.calc.calculate("hang_after_send")
