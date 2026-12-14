"""20 号票公开测试入口：持久 runs 队列、独立 worker、终态与恢复。

来源：.scratch/mvstudy/issues/20-jobs.md、docs/task-03-spec.md、
docs/development.md 统一实现基线（runs 表 + 行锁 SKIP LOCKED + 独立进程）、
docs/interfaces.md A2/A3/E1。

测试用 SQLite 内存库验证状态机与隔离逻辑；真实 PostgreSQL 行锁语义由
claim_due() 的方言分支保证（Postgres 用 FOR UPDATE SKIP LOCKED）。
"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mvstudy.db import Base
from mvstudy.domains.experiments import jobs
from mvstudy.domains.experiments.events import build_run_finished


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class JobsQueueTest(unittest.TestCase):
    """20 号票：两人独立、行锁领取、失败与恢复、终态事件。"""

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", future=True)
        # 只建 runs/run_outputs：平台 roles.permissions 用 PostgreSQL ARRAY，
        # SQLite 方言无法渲染；本测试验证状态机与隔离，不需要平台表。
        Base.metadata.create_all(
            self.engine, tables=[jobs.Run.__table__, jobs.RunOutput.__table__]
        )
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        self.tmpdir = tempfile.mkdtemp(prefix="exp-jobs-")

    def _run(self, run_id="r1", owner="u1", status="queued", **kw):
        s = self.Session()
        now = _iso(datetime.now(timezone.utc))
        row = jobs.Run(
            run_id=run_id, owner_id=owner, class_id=kw.get("class_id"),
            case_id=kw.get("case_id", "edge-case"), version=kw.get("version", 1),
            algorithm_id=kw.get("algorithm_id", "edge"),
            algorithm_version=kw.get("algorithm_version", "1"),
            input_file_id=kw.get("input_file_id", "f-in"),
            params_json=kw.get("params_json", '{"low":50,"high":150}'),
            status=status, created_at=kw.get("created_at", now),
            started_at=kw.get("started_at"), ended_at=kw.get("ended_at"),
            error_code=kw.get("error_code"), error_message=kw.get("error_message"),
            timeout_s=kw.get("timeout_s", 30),
            lease_owner=kw.get("lease_owner"),
        )
        s.add(row)
        s.commit()
        s.close()
        return run_id

    def test_two_people_get_independent_runs_and_outputs(self):
        """两人同时提交各得 run_id；产物与各自 run 绑定，不串。"""
        self._run("r1", owner="u1")
        self._run("r2", owner="u2")
        s = self.Session()
        a = jobs.get_run(s, "u1", "r1")
        b = jobs.get_run(s, "u2", "r2")
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(a.owner_id, "u1")
        self.assertEqual(b.owner_id, "u2")
        # 交叉读取必须失败
        self.assertIsNone(jobs.get_run(s, "u1", "r2"))
        self.assertIsNone(jobs.get_run(s, "u2", "r1"))
        s.close()

    def test_claim_moves_queued_to_running_with_lease(self):
        """行锁领取：queued → running，记录 lease 防止重复领取。"""
        rid = self._run("r1")
        s = self.Session()
        claimed = jobs.claim_due(s, worker_id="w1", now=datetime.now(timezone.utc))
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0].run_id, rid)
        self.assertEqual(claimed[0].status, "running")
        self.assertEqual(claimed[0].lease_owner, "w1")
        # 同一时刻再次领取不得重复拿到
        again = jobs.claim_due(s, worker_id="w2", now=datetime.now(timezone.utc))
        self.assertEqual(again, [])
        s.close()

    def test_restart_recovers_stale_running_to_failed(self):
        """worker 重启遗留的 running 进 failed，资源释放，带原因。"""
        stale = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
        self._run("r1", status="running", started_at=stale, lease_owner="dead-worker")
        s = self.Session()
        recovered = jobs.recover_stale(s, worker_id="w-new", now=datetime.now(timezone.utc))
        self.assertEqual(recovered, 1)
        row = jobs.get_run_any(s, "r1")
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_code, "worker_lost")
        self.assertIsNone(row.lease_owner)
        s.close()

    def test_timeout_marks_failed_with_timeout_code(self):
        """运行超时进入 failed，error.code=timeout，释放 lease。"""
        stale = _iso(datetime.now(timezone.utc) - timedelta(seconds=60))
        self._run("r1", status="running", started_at=stale, timeout_s=30, lease_owner="w1")
        s = self.Session()
        n = jobs.fail_timeouts(s, now=datetime.now(timezone.utc))
        self.assertEqual(n, 1)
        row = jobs.get_run_any(s, "r1")
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_code, "timeout")
        self.assertIsNone(row.lease_owner)
        s.close()

    def test_succeed_writes_output_in_same_transaction(self):
        """成功时产物登记与终态在同一事务；任一失败则整体回滚。"""
        rid = self._run("r1")
        s = self.Session()
        jobs.claim_due(s, worker_id="w1", now=datetime.now(timezone.utc))
        s.commit()
        jobs.succeed(
            s, rid,
            outputs=[{"file_id": "out1", "label": "边缘图", "name": "out1.png",
                      "media_type": "image/png", "byte_size": 100}],
            storage_keys={"out1": "key1"},
            detail={"edge_pixel_count": 42},
            finished_at=datetime.now(timezone.utc),
        )
        row = jobs.get_run_any(s, "r1")
        self.assertEqual(row.status, "succeeded")
        self.assertEqual(row.outputs_json[0]["file_id"], "out1")
        outs = jobs.list_outputs(s, rid)
        self.assertEqual(len(outs), 1)
        self.assertEqual(outs[0].file_id, "out1")
        s.close()

    def test_failed_carries_reason_and_releases_lease(self):
        """运行失败进入终态，带原因，释放资源，可重试。"""
        rid = self._run("r1")
        s = self.Session()
        jobs.claim_due(s, worker_id="w1", now=datetime.now(timezone.utc))
        s.commit()
        jobs.fail(s, rid, code="algorithm_error", message="PIL 无法读取",
                  finished_at=datetime.now(timezone.utc))
        row = jobs.get_run_any(s, "r1")
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_code, "algorithm_error")
        self.assertIsNone(row.lease_owner)
        s.close()

    def test_terminal_event_is_unique_per_run(self):
        """终态事件按 run_id 去重：成功/失败各产生一个唯一 event_id。"""
        self._run("r1", status="succeeded")
        s = self.Session()
        row = jobs.get_run_any(s, "r1")
        event_run = {
            "run_id": row.run_id, "owner_id": row.owner_id,
            "class_id": row.class_id, "case_id": row.case_id,
            "version": row.version, "status": row.status,
        }
        e1 = build_run_finished(event_run)
        e2 = build_run_finished(event_run)
        self.assertNotEqual(e1["event_id"], e2["event_id"])
        self.assertEqual(e1["type"], "run.finished")
        self.assertEqual(e1["run_id"], "r1")
        self.assertEqual(e1["status"], "succeeded")
        self.assertNotIn("params", e1)
        self.assertNotIn("input_file_id", e1)
        s.close()

    def test_a3_public_shape(self):
        """A3 响应字段固定；queued 时 outputs=[]、elapsed_ms=null、error=null。"""
        self._run("r1")
        s = self.Session()
        row = jobs.get_run(s, "u1", "r1")
        public = jobs.to_public(row)
        self.assertEqual(set(public), {"run_id", "status", "outputs", "elapsed_ms", "error"})
        self.assertEqual(public["outputs"], [])
        self.assertIsNone(public["elapsed_ms"])
        self.assertIsNone(public["error"])
        s.close()


if __name__ == "__main__":
    unittest.main()
