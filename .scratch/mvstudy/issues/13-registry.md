# 13 — 按版本查找登记算法

**Parent:** [3 号 Spec](../../../docs/task-03-spec.md) · [共享契约与关闭规则](../../../docs/development.md)

**What to build:** 通过 A1 列出真实注册逻辑中的教学算法、参数范围、超时和产物类型；先用自有样例验证登记和执行绑定。

**Blocked by:** [03 — 运行一个预登记的本地教学样例](03-single-run.md)；[01 — 从空库登录并识别所属班级](01-login.md)

**Status:** ready-for-agent（验收已达成，待负责人关票）

- [x] 服务重启后同一标识和版本能取回相同定义；目录只列可调用的教学算法。
- [x] 请求不存在的算法版被拒；自制算子登记过程可由首个获准实验室算子复用。

## 交付证据（2026-12-14 收尾核对）

- `migrations/versions/0007_algorithms.py` 已随 14 号票进入 main：建 `algorithms` 表，写方 3 号，字段对齐 `docs/database.md:44`（`algorithm_id + algorithm_version` 联合主键、两个 JSONB schema、`timeout_s`）。此前 13 号票只实现内存登记、漏建表，已补齐。
- `backend/mvstudy/domains/experiments/registry.py` 是 A1 唯一事实来源，按 `(id, version)` 查找；本次收尾合并 30 号票后共 **16 项**登记（03 号 `edge/1` + 15 项课程算法），参数校验覆盖 enum/minLength/maxLength/boolean/奇数核。
- 迁移单链单头：`0007_algorithms`（13 号）→ `0008_case_algorithms`（14 号，2 号）→ `0009_experiments_runs`（20 号，3 号）；`case_algorithms` 外键引用本表，不重复建表。
- 自制算子登记过程已复用：30 号票的 15 项按 `course_catalog.py` 同一结构追加进 `_REGISTRY`，`course_operators.py` 提供 `ENTRYPOINTS`，无需改动登记逻辑。
- 验证：`python -m pytest backend/mvstudy/domains/experiments -q` → **45 passed**（含 14 号票权限边界、20/30 号票与正式宿主端到端）。
