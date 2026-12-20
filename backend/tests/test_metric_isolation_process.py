"""Reelle spawn-barn; unngå å laste resten av applikasjonen i testarbeiderne."""

import asyncio
import multiprocessing
import os
import struct
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from app.services.phase_timing import measure_phase
from app.services.sync_modules.metric_isolation import (
    IsolatedMetricCalculator,
    aggregate_confidence,
    run_metric_batch,
    run_metric_batch_async,
)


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
        with patch("app.services.sync_modules.metric_isolation.measure_phase", wraps=measure_phase) as timer:
            result = self.calc.calculate("large")
            self.assertTrue(self.calc.recalculate_snapshots()["ok"])
        self.assertEqual(result["method"], "spawn")
        self.assertEqual(len(result["data"]), 5 * 1024 * 1024)
        self.assertEqual(
            [call.args[0] for call in timer.call_args_list],
            ["metrics", "process_start", "snapshot", "process_start"],
        )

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
                self.assertEqual(result["error_category"], "crash" if key == "crash" else "communication_error")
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


class AsyncLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_loop_progresses_and_only_process_work_leaves_session_thread(self):
        owner = threading.get_ident()
        db_threads = []
        proc_threads = []
        db = MagicMock()
        db.commit.side_effect = lambda: db_threads.append(threading.get_ident())
        calc = IsolatedMetricCalculator(db)
        started = threading.Event()
        release = threading.Event()

        def run(target, args, timeout):
            proc_threads.append(threading.get_ident())
            started.set()
            release.wait(2)
            return args[0] if args else {"ok": True}

        with patch.object(calc, "_run", side_effect=run), \
             patch.object(calc, "_persist_activity_result", side_effect=lambda _: db_threads.append(threading.get_ident())), \
             patch("app.services.sync_modules.metric_isolation.update_derived_metrics_state",
                   side_effect=lambda *a, **kw: db_threads.append(threading.get_ident())):
            task = asyncio.create_task(run_metric_batch_async(db, ["1", "2"], calculator=calc))
            while not started.is_set() and not task.done():
                await asyncio.sleep(0.01)
            self.assertFalse(task.done())
            release.set()
            batch = await task
        self.assertEqual(batch["summary"]["total_activities"], 2)
        self.assertEqual(len(proc_threads), 3)
        self.assertNotIn(owner, proc_threads)
        self.assertEqual(db_threads, [owner] * 6)
        self.assertFalse(calc._cancel.is_set())

    async def test_cancel_waits_for_kill_and_reap(self):
        calc = IsolatedMetricCalculator(None, activity_target=_worker)
        task = asyncio.create_task(calc.calculate_async("hang_after_send"))
        async with asyncio.timeout(4):
            while calc._proc is None or calc._proc.pid is None:
                await asyncio.sleep(0.01)
            pid = calc._proc.pid
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIsNone(calc._proc)
        self.assertNotIn(pid, [p.pid for p in multiprocessing.active_children()])

    async def test_identical_batch_results_and_lowest_factor_wins(self):
        calc = IsolatedMetricCalculator(None)
        with patch.object(calc, "_run", side_effect=lambda _, args, timeout: args[0] if args else None):
            for ids in ([], ["1", "2"]):
                self.assertEqual(
                    await run_metric_batch_async(None, ids, calculator=calc),
                    run_metric_batch(None, ids, calculator=calc),
                )
        self.assertEqual(
            aggregate_confidence(None, "reduced", {"confidence_factor": 0}, "normal"),
            {"metrics_confidence": "reduced", "confidence_factor": 0},
        )
        self.assertEqual(aggregate_confidence({"snapshot_timed_out": True}, "normal")["metrics_confidence"], "reduced")
