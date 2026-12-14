# 20 — 把实验变成可追踪的运行记录

**Parent:** [3 号 Spec](../../../docs/task-03-spec.md) · [共享契约与关闭规则](../../../docs/development.md)

**What to build:** A2 入队并固定所有输入；有容量的独立进程执行，A3 供刷新和查询，F1 返回可下载产物。

**Blocked by:** [14 — 从指定案例版本启动匹配的实验](14-launch.md)；[15 — 幂等接收班级学习事件](15-events.md)

**Status:** ready-for-agent（验收已达成，待负责人关票）

- [x] 两人同时提交各得 run_id 和各自结果；越界参数在入队前返回 400，产物与 succeeded 同事务登记。
- [x] 超时、启动失败、worker 重启后失去进程均进入 failed，资源释放，产生唯一终态事件。

## 交付证据（2026-12-14 收尾）

- 实现：`jobs.py`（`runs`/`run_outputs` 模型、`FOR UPDATE SKIP LOCKED` 领取、租约回收、超时失败、终态同事务）、`worker.py`（独立进程 + E1 `run.finished`）、`routes_jobs.py`（正式宿主 A1–A3）、`migrations/versions/0009_experiments_runs.py`、`app.py` 改用 `register_experiments(app)`。
- 与线上 14 号票整合：正式 app 注册持久队列蓝图；`/api/experiments/local-files` 同路径保留但改接 F1 `create_file`，前端 `registerLocalImage` 零改动，A2 的 `get_owned_file` 与 worker 的 `read_bytes` 取到同一份字节；`case.read`/`run.create` 权限边界、`EXPERIMENTS_DEMO` 门控、上传限额均与 14 号票对齐。
- `test_jobs.py`：`queued→running` 领取、两人结果隔离、worker 重启回收、超时 failed、产物同事务、唯一终态事件、A3 响应形状。
- `test_jobs_http.py`（收尾新增）：正式宿主 HTTP 边界 + F1 上传 → A2 入队 202 → worker 执行 → A3 产物下载全链路，2 项通过。
- 验证：`python -m pytest backend/mvstudy/domains/experiments -q` → **45 passed**；全套 `tests/ backend/mvstudy/domains` → **280 passed / 46 skipped**，与干净 main 基线（252 passed / 46 skipped）对照，**failed 与 38 errors 完全一致**（本机无 PostgreSQL 与 9 号票 Windows 路径历史问题），零回归。
- 迁移沿革：原 `0007_experiments_runs` → 13 号拆出建表后 `0008_experiments_runs` → 14 号票占用 `0008_case_algorithms` 后顺延为 `0009_experiments_runs`，删去重复的 `case_algorithms` 建表，父为 `0008_case_algorithms`。链为单头 `0009_experiments_runs`。
- 环境限制：SQLite 内存库验证状态机；PostgreSQL 行锁与真实并发需在部署环境（Postgres 16）复验；本机未执行 `alembic upgrade head` 落库。
