#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务调度单测：显卡互斥锁、任务端点选择。

    .venv/bin/python -m unittest tests.test_runner
"""
import os
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from studio import state  # noqa: E402
from studio.runner import job_endpoint  # noqa: E402
from studio.state import FifoLock, endpoint_lock  # noqa: E402


class EndpointLockTest(unittest.TestCase):
    def test_same_url_shares_lock(self):
        self.assertIs(endpoint_lock("http://192.168.1.250:8188/"), endpoint_lock("HTTP://192.168.1.250:8188"))
        self.assertIsNot(endpoint_lock("http://127.0.0.1:18188"), endpoint_lock("http://192.168.1.250:8188"))

    def test_fifo_order(self):
        lock, order, started = FifoLock(), [], []
        lock.__enter__()  # 先占住，让后面的线程按顺序排队

        def work(n):
            started.append(n)
            with lock:
                order.append(n)

        threads = []
        for n in range(5):
            t = threading.Thread(target=work, args=(n,))
            t.start()
            threads.append(t)
            while len(started) <= n:  # 保证按 0..4 的顺序进入等待
                time.sleep(0.001)
            time.sleep(0.01)
        lock.__exit__(None, None, None)
        for t in threads:
            t.join(2)
        self.assertEqual(order, [0, 1, 2, 3, 4])

    def test_different_gpus_run_in_parallel(self):
        a, b = FifoLock(), FifoLock()
        inside = threading.Event()
        with a:
            t = threading.Thread(target=lambda: (b.__enter__(), inside.set(), b.__exit__(None, None, None)))
            t.start()
            self.assertTrue(inside.wait(1), "另一张卡的任务不应等待")
            t.join(1)


class JobEndpointTest(unittest.TestCase):
    def setUp(self):
        self._old = state.gpu_mgr

        class _Mgr:
            def local_url(self):
                return "http://local:8188"

            def get_comfyui_url(self):
                return "http://127.0.0.1:18188"

        state.gpu_mgr = _Mgr()

    def tearDown(self):
        state.gpu_mgr = self._old

    def test_routing(self):
        self.assertIsNone(job_endpoint({"mode": "video", "provider": "bailian"}))
        self.assertEqual(job_endpoint({"mode": "image"}), "http://local:8188")
        self.assertEqual(job_endpoint({"mode": "bgm"}), "http://local:8188")
        self.assertEqual(job_endpoint({"mode": "video", "provider": "local_r2v"}), "http://127.0.0.1:18188")


if __name__ == "__main__":
    unittest.main()
