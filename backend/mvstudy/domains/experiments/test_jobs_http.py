"""20 号票：正式宿主 A1–A3 的 HTTP 边界，以及 F1 → 队列 → worker → 产物 端到端。

与 test_jobs.py 的分工：那边用 SQLite 内存库直测状态机；这里从 create_app 风格的
宿主装配出发，验证 14 号票的权限边界在持久队列蓝图上同样成立，并证明前端
registerLocalImage 的同一路径改接 F1 后，A2 入队与 worker 取输入不会脱节。

真实 PostgreSQL 的 SKIP LOCKED 并发语义仍需部署环境复验（本机无 Postgres）。
"""
from __future__ import annotations

from io import BytesIO

import pytest
from flask import Flask, g
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mvstudy.db import Base
from mvstudy.domains.cases import CaseAlgorithm, CaseVersion
from mvstudy.domains.experiments import jobs
from mvstudy.domains.experiments.routes_jobs import register_experiments
from mvstudy.domains.experiments.worker import execute_one
from mvstudy.domains.platform import File

ACTOR = {"user_id": "u1", "permissions": ["case.read", "run.create"]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    engine = create_engine("sqlite:///:memory:", future=True)
    # 只建本链路需要的表：平台 roles.permissions 用 PostgreSQL ARRAY，SQLite 渲染不了。
    Base.metadata.create_all(
        engine,
        tables=[
            File.__table__,
            CaseVersion.__table__,
            CaseAlgorithm.__table__,
            jobs.Run.__table__,
            jobs.RunOutput.__table__,
        ],
    )
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    storage = tmp_path / "objects"
    storage.mkdir()

    app = Flask(__name__)
    app.config.update(
        TESTING=True, MAX_FILE_BYTES=4096, FILE_STORAGE_DIR=str(storage), ACTOR=ACTOR
    )
    app.extensions["session_factory"] = Session
    register_experiments(app)

    @app.before_request
    def identity():
        g.current_actor = app.config.get("ACTOR")

    s = Session()
    s.add(
        CaseVersion(
            case_id="edge-case", version=1, title="边缘检测样例",
            category="vision", level="intro", description="03 号本地样例",
        )
    )
    s.add(
        CaseAlgorithm(
            case_id="edge-case", version=1, algorithm_id="edge", algorithm_version="1"
        )
    )
    s.commit()
    s.close()
    return app, Session, storage


def _png() -> bytes:
    buf = BytesIO()
    Image.new("L", (8, 8), 120).save(buf, format="PNG")
    return buf.getvalue()


def test_formal_blueprint_keeps_14_ticket_access_boundary(env):
    """X-Actor 伪造、缺 case.read、缺 run.create 都不被持久队列蓝图放行。"""

    app, _, _ = env
    client = app.test_client()
    app.config["ACTOR"] = None
    for path in ("/api/algorithms", "/api/runs", "/api/runs/x/outputs/y"):
        assert client.get(path, headers={"X-Actor": '{"user_id":"u1"}'}).status_code == 401
    app.config["ACTOR"] = {"user_id": "u1", "permissions": []}
    assert client.get("/api/algorithms").status_code == 403
    assert client.post("/api/runs", json={}).status_code == 403
    assert client.post("/api/experiments/local-files").status_code == 403
    app.config["ACTOR"] = {"user_id": "u1", "permissions": ["case.read"]}
    assert client.get("/api/algorithms").status_code == 200
    assert client.post("/api/runs", json={}).status_code == 403
    app.config["ACTOR"] = {"user_id": "u1", "permissions": ["case.read", "run.create"]}
    assert client.get("/api/algorithms?case_id=demo-edge").status_code == 400
    assert client.post("/api/runs", json={
        "case_id": "edge-case", "version": True, "algorithm_id": "edge",
        "algorithm_version": "1", "input_file_id": "f1",
    }).status_code == 400


def test_upload_limit_and_f1_backed_run_lifecycle(env):
    """上传限额 → F1 登记 → A2 入队 → worker 执行 → A3 产物下载，全链路。"""

    app, Session, storage = env
    client = app.test_client()

    # 超限时磁盘与 F1 表都不留残余（与 14 号票的边界一致）
    response = client.post("/api/experiments/local-files", data={
        "file": (BytesIO(b"x" * 4097), "input.png", "image/png"),
    })
    assert response.status_code == 413
    assert list(storage.iterdir()) == []
    s = Session()
    assert s.query(File).count() == 0
    s.close()

    response = client.post("/api/experiments/local-files", data={
        "file": (BytesIO(_png()), "input.png", "image/png"),
    })
    assert response.status_code == 201
    file_id = response.json["file_id"]
    s = Session()
    assert s.get(File, file_id).owner_id == "u1"
    s.close()

    # 越界参数在入队前拒绝，不产生 run 行
    assert client.post("/api/runs", json={
        "case_id": "edge-case", "version": 1, "algorithm_id": "edge",
        "algorithm_version": "1", "input_file_id": file_id,
        "params": {"low": 999},
    }).status_code == 400
    s = Session()
    assert s.query(jobs.Run).count() == 0
    s.close()

    created = client.post("/api/runs", json={
        "case_id": "edge-case", "version": 1, "algorithm_id": "edge",
        "algorithm_version": "1", "input_file_id": file_id, "params": {},
    })
    assert created.status_code == 202
    run_id = created.json["run_id"]
    assert created.json["status"] == "queued"
    assert client.get(f"/api/runs/{run_id}").json["status"] == "queued"

    # 独立 worker 领取并执行：读 F1 输入字节、产物与 succeeded 同事务登记
    s = Session()
    claimed = jobs.claim_due(s, worker_id="w1")
    assert [r.run_id for r in claimed] == [run_id]
    execute_one(claimed[0], s, storage_dir=str(storage))
    s.commit()
    row = s.get(jobs.Run, run_id)
    assert row.status == "succeeded", row.error_message
    outputs = jobs.list_outputs(s, run_id)
    assert len(outputs) == 1
    s.close()

    detail = client.get(f"/api/runs/{run_id}").json
    assert detail["status"] == "succeeded"
    assert detail["outputs"][0]["file_id"] == outputs[0].file_id
    downloaded = client.get(f"/api/runs/{run_id}/outputs/{outputs[0].file_id}")
    assert downloaded.status_code == 200
    assert downloaded.data.startswith(b"\x89PNG")
