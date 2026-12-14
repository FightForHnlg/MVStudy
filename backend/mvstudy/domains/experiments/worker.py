"""20 号票：独立 worker 进程（从 runs 表领取并执行教学算子）。

启动：从仓库根运行 ``python -m mvstudy.domains.experiments.worker``（PYTHONPATH=backend）。
职责：
- 启动时 recover_stale() 清理上次遗留 running；
- 循环 claim_due() 领取 queued（Postgres 行锁 SKIP LOCKED，多 worker 不重复）；
- 每轮 fail_timeouts() 把超时运行置 failed；
- 在独立进程调用登记算子，产物经 F1 file_transaction 落库；
- 产物与 succeeded 同事务；终态后发 E1 run.finished（按 run_id 幂等）。

算法自身的依赖与平台环境隔离：entry 来自 registry，正式算法由持有人提供后登记。
"""
from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mvstudy.config import load_config
from mvstudy.db import build_engine, build_session_factory

from . import events, jobs, registry
from .course_operators import ENTRYPOINTS as COURSE_ENTRYPOINTS
from .operator import ENTRYPOINTS

# 30 号票：合并 15 项课程算子；entry 冲突时课程算子优先（id 不重叠）
ENTRYPOINTS = {**ENTRYPOINTS, **COURSE_ENTRYPOINTS}

log = logging.getLogger("experiments.worker")
POLL_INTERVAL = float(os.getenv("EXPERIMENT_POLL_INTERVAL", "0.5"))


def execute_one(run: jobs.Run, session, *, storage_dir: str | None = None) -> str:
    """执行单个运行：算子 → F1 产物登记 → 终态同事务。返回 run_id 供发事件。"""
    from mvstudy.domains.platform import File, file_transaction, read_bytes  # noqa: F401

    spec = registry.get_algorithm(run.algorithm_id, run.algorithm_version)
    if spec is None:
        jobs.fail(session, run.run_id, code="algorithm_error", message="算法登记不存在。")
        return run.run_id

    try:
        # 输入经 F1 内部读取（资源授权已在入队时完成）
        input_bytes = read_bytes(session, run.input_file_id, base_dir=storage_dir)
        tmp_in = _temp_path(f"in_{run.run_id}")
        tmp_out = _temp_path(f"out_{run.run_id}.png")
        tmp_in.write_bytes(input_bytes)

        entry = ENTRYPOINTS.get(spec.get("entry"))
        if entry is None:
            raise RuntimeError(f"算子入口未注册：{spec.get('entry')}")
        detail = entry(str(tmp_in), dict(run.params_json), str(tmp_out))
        output_bytes = tmp_out.read_bytes()
    except Exception as exc:  # 启动失败/执行失败 → failed
        jobs.fail(
            session, run.run_id, code="algorithm_error",
            message=str(exc)[:300] or "算法执行失败。",
        )
        return run.run_id

    # 产物登记与终态同事务：F1 file_transaction 提供 commit/rollback 边界
    with file_transaction(session, base_dir=storage_dir) as stage:
        out_file = stage(
            {"user_id": run.owner_id},
            name=f"{run.run_id}.png", media_type="image/png", data=output_bytes,
        )
        jobs.succeed(
            session, run.run_id,
            outputs=[{
                "file_id": out_file.file_id, "label": spec.get("name", "处理结果"),
                "name": out_file.name, "media_type": out_file.media_type,
                "byte_size": out_file.byte_size,
            }],
            storage_keys={out_file.file_id: out_file.storage_key},
            detail=detail,
        )
    return run.run_id


def _temp_path(name: str) -> Path:
    return Path(os.environ.get("TMPDIR", "/tmp")) / name


def run_forever(worker_id: str | None = None, *, once: bool = False) -> int:
    """worker 主循环。一次性模式（once）供测试与 CI 使用。"""
    worker_id = worker_id or f"worker-{os.getpid()}"
    config = load_config()
    engine = build_engine(config["DATABASE_URL"])
    Session = build_session_factory(engine)
    storage_dir = config["FILE_STORAGE_DIR"]

    session = Session()
    try:
        recovered = jobs.recover_stale(session, worker_id=worker_id)
        if recovered:
            log.info("恢复遗留运行 %d 条", recovered)
        session.commit()
    finally:
        session.close()

    while True:
        session = Session()
        processed: list[str] = []
        try:
            n = jobs.fail_timeouts(session)
            if n:
                log.info("超时处理 %d 条", n)
            for run in jobs.claim_due(session, worker_id=worker_id):
                run_id = execute_one(run, session, storage_dir=storage_dir)
                processed.append(run_id)
            session.commit()
            # 终态事件在 commit 后发布（失败不阻断运行记录）
            for run_id in processed:
                row = jobs.get_run_any(session, run_id)
                if row is not None:
                    events.emit_run_finished({
                        "run_id": row.run_id, "owner_id": row.owner_id,
                        "class_id": row.class_id, "case_id": row.case_id,
                        "version": row.version, "status": row.status,
                    })
        except Exception:
            log.exception("worker 本轮失败")
            session.rollback()
        finally:
            session.close()
        if once:
            return len(processed)
        if not processed:
            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(0 if run_forever() is not None else 1)
