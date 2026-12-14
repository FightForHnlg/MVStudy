"""20 号票：正式宿主的 A1–A3 路由（持久 runs 队列 + F1 受控文件）。

与 03 号本地样例 routes.py 的区别：
- A2 写持久 runs 表（行锁队列），输入经 F1 校验归属，不落本地磁盘；
- A3 从 runs 表查询，产物经 F1 授权读取；
- 路由只做解析/身份/调用用例/响应映射，不写业务规则。

宿主在 create_app() 调用 register_experiments(app) 注册；03 号 dev_app 不用本文件。
"""
from __future__ import annotations

import json
from typing import Any

from flask import Blueprint, Flask, current_app, g, jsonify, request, send_file
from sqlalchemy.orm import Session

from . import jobs, registry
from .events import build_run_finished

# 14 号票（2 号）：A1/A2 的绑定以 cases 域的 case_algorithms 表为准。
# registry 的 _CASE_ALGORITHMS 只服务本地样例宿主（无数据库时退回），正式环境必须读库，
# 否则会出现"C2 发布成功、A2 启动 404"——两边绑定不一致，排查毫无线索。
from mvstudy.domains.cases import (
    case_version_exists,
    is_algorithm_bound,
    list_algorithm_bindings,
)

experiments_jobs_api = Blueprint(
    "experiments_jobs", __name__, url_prefix="/api"
)


def _error(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def _actor() -> dict[str, Any] | None:
    actor = getattr(g, "current_actor", None)
    if isinstance(actor, dict) and actor:
        return actor
    # 与线上 14 号票一致：正式应用里 X-Actor 等于未登录。
    # 凭一个请求头就能冒充他人身份入队、读产物，这个口子不能带进生产。
    if not current_app.config.get("EXPERIMENTS_DEMO"):
        return None
    raw = request.headers.get("X-Actor")  # 仅本地测试宿主（dev_app）兼容
    if raw:
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, TypeError):
            return None
    return None


def _session() -> Session:
    return current_app.extensions["session_factory"]()


# ---- 14 号票：案例版本可见性与算法绑定以 cases 域为准 ----
# 规则只有一条：有宿主持久层就只读库，没有才退回 registry 的样例绑定。
# 两边混用会让库里同名案例被样例绑定遮蔽，排查毫无线索。


def _case_query(query, default):
    """借宿主 session_factory 读 cases 域；无持久层时返回 default。"""

    factory = current_app.extensions.get("session_factory")
    if factory is None:
        return default
    session = factory()
    try:
        return query(session)
    finally:
        session.close()


def _case_version_visible(case_id: str, version: int) -> bool:
    if current_app.extensions.get("session_factory") is not None:
        return _case_query(lambda s: case_version_exists(s, case_id, version), False)
    return registry.case_version_visible(case_id, version)


def _binding_ok(case_id: str, version: int, algorithm_id: str, algorithm_version: str) -> bool:
    if current_app.extensions.get("session_factory") is not None:
        return _case_query(
            lambda s: is_algorithm_bound(s, case_id, version, algorithm_id, algorithm_version),
            False,
        )
    return (algorithm_id, algorithm_version) in registry._CASE_ALGORITHMS.get(
        (case_id, version), []
    )


def _algorithm_items(keys: list[dict[str, str]]) -> list[dict[str, Any]]:
    """绑定键 → A1 完整定义；登记目录里已下线的版本直接跳过。"""

    items: list[dict[str, Any]] = []
    for key in keys:
        spec = registry.get_algorithm(key["algorithm_id"], key["algorithm_version"])
        if spec is not None:
            items.append(spec)
    return items


@experiments_jobs_api.before_request
def require_experiment_access():
    """沿用 14 号票的功能权限边界：正式入口与案例页同一套 case.read/run.create。"""

    if current_app.config.get("EXPERIMENTS_DEMO"):
        return None
    actor = _actor()
    if not actor:
        return _error("unauthenticated", "请先登录。", 401)
    if "case.read" not in actor.get("permissions", []):
        return _error("forbidden", "缺少 case.read 权限。", 403)
    if request.endpoint in {
        "experiments_jobs.submit_run_view",
        "experiments_jobs.register_local_upload_view",
    } and "run.create" not in actor.get("permissions", []):
        return _error("forbidden", "缺少 run.create 权限。", 403)
    return None


@experiments_jobs_api.post("/experiments/local-files")
def register_local_upload_view():
    """F1 就绪后的输入文件登记：与 03 号样例同路径同返回，字节改落受控文件表。

    前端 registerLocalImage 无需改动；A2 的 get_owned_file 与 worker 的 read_bytes
    因此能拿到同一份字节，不会出现「上传成功但入队 404」。
    """
    from mvstudy.domains.platform import FileTooLarge, create_file

    actor = _actor()
    if not actor or not actor.get("user_id"):
        return _error("unauthenticated", "请先登录。", 401)
    file = request.files.get("file")
    if file is None:
        return _error("invalid_params", "缺少 file 字段。", 400)
    limit = current_app.config.get("MAX_FILE_BYTES", 512 * 1024)
    data = file.stream.read(limit + 1)
    if len(data) > limit:
        return _error("payload_too_large", "文件超过大小限制。", 413)
    session = _session()
    try:
        try:
            row = create_file(
                session,
                actor,
                name=file.filename or "input.png",
                media_type=file.mimetype,
                data=data,
                max_bytes=limit,
                base_dir=current_app.config["FILE_STORAGE_DIR"],
            )
        except FileTooLarge:
            return _error("payload_too_large", "文件超过大小限制。", 413)
        return jsonify({"file_id": row.file_id}), 201
    finally:
        session.close()


@experiments_jobs_api.get("/algorithms")
def list_algorithms_view():
    if not _actor():
        return _error("unauthenticated", "请先登录。", 401)
    case_id = request.args.get("case_id")
    version_raw = request.args.get("version")
    if (case_id is None) != (version_raw is None):
        # 只给一半会筛出空清单，调用方会以为"这版没绑算法"；明确报错更省事。
        return _error("invalid_params", "case_id 与 version 需同时提供。", 400)
    version = None
    if version_raw is not None:
        try:
            version = int(version_raw)
        except ValueError:
            return _error("invalid_params", "version 必须是整数。", 400)
    if case_id is not None and version is not None:
        if not _case_version_visible(case_id, version):
            return _error("not_found", "案例版本不可见。", 404)
        if current_app.extensions.get("session_factory") is not None:
            keys = _case_query(lambda s: list_algorithm_bindings(s, case_id, version), [])
            return jsonify({"items": _algorithm_items(keys)})
    return jsonify({"items": registry.list_algorithms()})


@experiments_jobs_api.post("/runs")
def submit_run_view():
    actor = _actor()
    if not actor or not actor.get("user_id"):
        return _error("unauthenticated", "请先登录。", 401)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error("invalid_json", "请求内容必须是 JSON 对象。", 400)

    algorithm_id = body.get("algorithm_id")
    algorithm_version = body.get("algorithm_version")
    case_id = body.get("case_id")
    version = body.get("version")
    input_file_id = body.get("input_file_id")
    if not all(isinstance(v, str) and v for v in (
        algorithm_id, algorithm_version, case_id, input_file_id
    )) or isinstance(version, bool) or not isinstance(version, int):
        # bool 是 int 的子类，True 不能当案例版本号用（与 14 号票边界一致）。
        return _error("invalid_params", "缺少必填字段或字段类型错误。", 400)

    spec = registry.get_algorithm(algorithm_id, algorithm_version)
    if spec is None:
        return _error("not_found", "算法或版本不存在。", 404)
    if not _case_version_visible(case_id, version):
        return _error("not_found", "案例版本不可见。", 404)
    if not _binding_ok(case_id, version, algorithm_id, algorithm_version):
        return _error("not_found", "该案例版本未绑定此算法。", 404)

    params, err = registry.validate_params(spec, body.get("params", {}))
    if err:
        return _error("invalid_params", err, 400)  # 入队前拒绝，不启动进程

    # 输入文件归属由 F1 校验（不允许读他人文件）
    from mvstudy.domains.platform import get_owned_file

    session = _session()
    try:
        if get_owned_file(session, actor, input_file_id) is None:
            return _error("not_found", "输入文件不存在。", 404)
        row = jobs.create_queued_run(
            session,
            owner_id=actor["user_id"],
            class_id=body.get("class_id"),
            case_id=case_id,
            version=version,
            algorithm_id=algorithm_id,
            algorithm_version=algorithm_version,
            input_file_id=input_file_id,
            params=params,
            timeout_s=int(spec["timeout_s"]),
        )
        session.commit()
        run_id = row.run_id
    except Exception:
        session.rollback()
        return _error("internal_error", "入队失败。", 500)
    finally:
        session.close()
    return jsonify({"run_id": run_id, "status": "queued"}), 202


@experiments_jobs_api.get("/runs/<run_id>")
def get_run_view(run_id: str):
    actor = _actor()
    if not actor or not actor.get("user_id"):
        return _error("unauthenticated", "请先登录。", 401)
    session = _session()
    try:
        row = jobs.get_run(session, actor["user_id"], run_id)
        if row is None:
            return _error("not_found", "运行记录不存在。", 404)
        return jsonify(jobs.to_public(row))
    finally:
        session.close()


@experiments_jobs_api.get("/runs")
def list_runs_view():
    actor = _actor()
    if not actor or not actor.get("user_id"):
        return _error("unauthenticated", "请先登录。", 401)
    session = _session()
    try:
        items = [jobs.to_public(r) for r in jobs.list_runs(session, actor["user_id"])]
        return jsonify({"items": items, "total": len(items)})
    finally:
        session.close()


@experiments_jobs_api.get("/runs/<run_id>/outputs/<file_id>")
def download_output_view(run_id: str, file_id: str):
    """产物下载：先确认 run 归属，再经 F1 授权读取字节。"""
    actor = _actor()
    if not actor or not actor.get("user_id"):
        return _error("unauthenticated", "请先登录。", 401)
    from mvstudy.domains.platform import read_file

    session = _session()
    try:
        run = jobs.get_run(session, actor["user_id"], run_id)
        if run is None:
            return _error("not_found", "运行记录不存在。", 404)
        out = next(
            (o for o in jobs.list_outputs(session, run_id) if o.file_id == file_id), None
        )
        if out is None:
            return _error("not_found", "产物不存在。", 404)
        result = read_file(
            session, actor, file_id, base_dir=current_app.config["FILE_STORAGE_DIR"]
        )
        if result is None:
            return _error("not_found", "产物不存在。", 404)
        row, data = result
        import io
        return send_file(io.BytesIO(data), mimetype=out.media_type, as_attachment=False)
    finally:
        session.close()


def register_experiments(app: Flask) -> None:
    """宿主装配入口：注册正式 A1–A3 路由，并注入 F1 事件发布器。"""
    from mvstudy.domains.analytics import InvalidEvent, record_event  # 8 号 E1 接收

    def publish(event: dict[str, Any]) -> None:
        try:
            # 8 号 E1 的 record_event 需要 store；正式环境由 analytics 域提供持久 store。
            store = app.extensions.get("learning_events")
            if store is not None:
                record_event(event, store)
        except InvalidEvent:
            pass  # 事件契约问题不阻断运行记录；按原 event_id 补发由运维处理

    from .events import set_publisher
    set_publisher(publish)
    app.register_blueprint(experiments_jobs_api)
