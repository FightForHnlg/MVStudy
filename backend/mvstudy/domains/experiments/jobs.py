"""20 号票：持久 runs 队列与运行状态（A2 入队 / A3 查询 / 独立 worker 领取）。

设计依据：
- docs/database.md：runs、run_outputs、algorithms 表；
- docs/development.md 统一基线：runs 作持久任务队列，行锁领取，专用 worker 独立进程；
- docs/task-03-spec.md：queued → running → succeeded/failed；worker 重启清理遗留 running；
  终态事件按 run_id 去重；产物与终态同事务。

行锁用 PostgreSQL 的 SELECT ... FOR UPDATE SKIP LOCKED；SQLite 测试环境无该语法，
退回按 created_at 顺序领取（测试用单线程断言状态机，真实并发由 Postgres 保证）。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, Session
from sqlalchemy.types import JSON

from mvstudy.db import Base

# 跨方言 JSON：Postgres 用 JSONB，SQLite 用 JSON
_JSON = JSONB().with_variant(JSON(), "sqlite")

# 单次领取的上限，避免一个 worker 饿死其他人
CLAIM_BATCH = 8
# 租约时长：超过此时长未续租的 running 视为遗留，重启时回收
LEASE_TTL_SECONDS = 300


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:12]}"


class Run(Base):
    """一次算法运行；本域独占写入（3 号），6/8 号只读。"""

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_status_created", "status", "created_at"),
        Index("ix_runs_owner", "owner_id"),
    )

    run_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_id: Mapped[str] = mapped_column(Text, nullable=False)
    class_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    case_id: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    algorithm_id: Mapped[str] = mapped_column(Text, nullable=False)
    algorithm_version: Mapped[str] = mapped_column(Text, nullable=False)
    input_file_id: Mapped[str] = mapped_column(Text, nullable=False)
    params_json: Mapped[dict[str, Any]] = mapped_column(_JSON, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    ended_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeout_s: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    # detail 与 outputs 是运行时附加信息；outputs 与终态同事务写入
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(_JSON, nullable=True)
    outputs_json: Mapped[list[dict[str, Any]] | None] = mapped_column(_JSON, nullable=True)


class RunOutput(Base):
    """成功产物；与 succeeded 终态在同一事务登记。"""

    __tablename__ = "run_outputs"
    __table_args__ = (UniqueConstraint("run_id", "file_id", name="uq_run_output_file"),)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id", name="fk_run_outputs_run"), primary_key=True
    )
    file_id: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)


# ---- 写入（A2）----


def create_queued_run(
    session: Session,
    *,
    owner_id: str,
    class_id: str | None,
    case_id: str,
    version: int,
    algorithm_id: str,
    algorithm_version: str,
    input_file_id: str,
    params: dict[str, Any],
    timeout_s: int,
    run_id: str | None = None,
) -> Run:
    """固定所有输入后写入 queued。参数校验由调用方在入队前完成。"""
    row = Run(
        run_id=run_id or new_run_id(),
        owner_id=owner_id,
        class_id=class_id,
        case_id=case_id,
        version=version,
        algorithm_id=algorithm_id,
        algorithm_version=algorithm_version,
        input_file_id=input_file_id,
        params_json=dict(params),
        status="queued",
        created_at=_iso(datetime.now(timezone.utc)),
        timeout_s=timeout_s,
    )
    session.add(row)
    session.flush()
    return row


# ---- worker 领取（行锁）----


def claim_due(
    session: Session, *, worker_id: str, now: datetime | None = None
) -> list[Run]:
    """领取 queued 任务并置 running，带 lease。

    PostgreSQL 用 FOR UPDATE SKIP LOCKED：多个 worker 并发时互不重复领取。
    SQLite 无该语法，退回普通 ordered select（单测验证状态机，不验证并发）。
    """
    now = now or datetime.now(timezone.utc)
    dialect = session.bind.dialect.name if session.bind is not None else ""
    stmt = select(Run).where(Run.status == "queued").order_by(Run.created_at).limit(CLAIM_BATCH)
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    rows = list(session.scalars(stmt).all())
    for row in rows:
        row.status = "running"
        row.started_at = _iso(now)
        row.lease_owner = worker_id
    if rows:
        session.flush()
    return rows


def recover_stale(
    session: Session, *, worker_id: str, now: datetime | None = None
) -> int:
    """启动时清理上次遗留的 running（worker 重启、失去进程）。

    遗留 = running 且 lease 超过 TTL。置 failed 并释放 lease，产生可补发的终态事件。
    """
    now = now or datetime.now(timezone.utc)
    cutoff = _iso(now - timedelta(seconds=LEASE_TTL_SECONDS))
    rows = list(
        session.scalars(
            select(Run).where(
                Run.status == "running",
                Run.started_at.is_not(None),
                Run.started_at < cutoff,
            )
        ).all()
    )
    for row in rows:
        row.status = "failed"
        row.ended_at = _iso(now)
        row.error_code = "worker_lost"
        row.error_message = "worker 重启，运行失去执行进程。"
        row.lease_owner = None
    if rows:
        session.flush()
    return len(rows)


def fail_timeouts(session: Session, *, now: datetime | None = None) -> int:
    """超过 timeout_s 的 running 进 failed，error.code=timeout，释放 lease。"""
    now = now or datetime.now(timezone.utc)
    rows = list(session.scalars(select(Run).where(Run.status == "running")).all())
    count = 0
    for row in rows:
        started = _parse(row.started_at)
        if started is None:
            continue
        if (now - started).total_seconds() <= row.timeout_s:
            continue
        row.status = "failed"
        row.ended_at = _iso(now)
        row.error_code = "timeout"
        row.error_message = f"运行超过 {row.timeout_s} 秒上限。"
        row.lease_owner = None
        count += 1
    if count:
        session.flush()
    return count


# ---- 终态写入（同事务）----


def succeed(
    session: Session,
    run_id: str,
    *,
    outputs: list[dict[str, Any]],
    storage_keys: dict[str, str],
    detail: dict[str, Any] | None = None,
    finished_at: datetime | None = None,
) -> Run:
    """成功终态：产物行与 succeeded 在同一事务，由调用方 commit。"""
    row = session.get(Run, run_id)
    if row is None:
        raise KeyError(run_id)
    finished_at = finished_at or datetime.now(timezone.utc)
    row.status = "succeeded"
    row.ended_at = _iso(finished_at)
    row.error_code = None
    row.error_message = None
    row.lease_owner = None
    row.detail_json = detail or {}
    row.outputs_json = [
        {"file_id": o["file_id"], "label": o["label"]} for o in outputs
    ]
    for out in outputs:
        session.add(
            RunOutput(
                run_id=run_id,
                file_id=out["file_id"],
                label=out["label"],
                name=out.get("name", out["file_id"]),
                media_type=out.get("media_type", "application/octet-stream"),
                byte_size=int(out.get("byte_size", 0)),
                storage_key=storage_keys[out["file_id"]],
            )
        )
    session.flush()
    return row


def fail(
    session: Session,
    run_id: str,
    *,
    code: str,
    message: str,
    finished_at: datetime | None = None,
) -> Run:
    """失败终态：带原因、释放 lease，产物为空。"""
    row = session.get(Run, run_id)
    if row is None:
        raise KeyError(run_id)
    row.status = "failed"
    row.ended_at = _iso(finished_at or datetime.now(timezone.utc))
    row.error_code = code
    row.error_message = message[:300]
    row.lease_owner = None
    row.outputs_json = []
    session.flush()
    return row


# ---- 查询（A3）----


def get_run(session: Session, owner_id: str, run_id: str) -> Run | None:
    """按当前账号取单条；他人记录与不存在同样返回 None。"""
    row = session.get(Run, run_id)
    if row is None or row.owner_id != owner_id:
        return None
    return row


def get_run_any(session: Session, run_id: str) -> Run | None:
    """worker/服务内部按编号取，不做授权；不得直接暴露给 HTTP。"""
    return session.get(Run, run_id)


def list_runs(session: Session, owner_id: str) -> list[Run]:
    return list(
        session.scalars(
            select(Run).where(Run.owner_id == owner_id).order_by(Run.created_at.desc())
        ).all()
    )


def list_outputs(session: Session, run_id: str) -> list[RunOutput]:
    return list(
        session.scalars(select(RunOutput).where(RunOutput.run_id == run_id)).all()
    )


def to_public(row: Run) -> dict[str, Any]:
    """A3 响应体；queued/running 时 outputs=[]、elapsed_ms=null、error=null。"""
    terminal = row.status in ("succeeded", "failed")
    elapsed = None
    if terminal and row.started_at and row.ended_at:
        started, ended = _parse(row.started_at), _parse(row.ended_at)
        if started and ended:
            elapsed = int((ended - started).total_seconds() * 1000)
    error = None
    if row.status == "failed":
        error = {"code": row.error_code, "message": row.error_message}
    return {
        "run_id": row.run_id,
        "status": row.status,
        "outputs": row.outputs_json if terminal else [],
        "elapsed_ms": elapsed,
        "error": error,
    }
