# 30 号票：15 项教学算法 —— 待材料说明

**状态：未开工。缺外部输入，不是代码问题。**

来源：`.scratch/mvstudy/issues/30-course-algorithms.md` 第 11–13 行的解锁条件：

> 需算法持有人提供全部教学算法、命令、权重、依赖、示例及可用设备（3 号）。

`Blocked by`：20（本票前置）、29（2 号交付 15 项实际课程案例）。
20 号已在本次实现；**29 号与算法材料尚未到位**，因此本票不能关闭。

## 为什么现在不能登记

30 号验收要求逐项登记：
- 版本、命令、依赖/权重；
- 输入、参数、预期输出特征；
- 实测结果。

这些值只有算法持有人能给。编造 15 组算法名、参数范围和"实测结果"属于造假，
既过不了验收，也会让 6 号部署和 2 号案例绑定引用不存在的算子。**所以不写。**

## 材料到位后怎么接（无需改框架）

1. 在 `registry.py` 的 `_REGISTRY` 追加一项，结构对齐现有 `edge/1`：
   `algorithm_id`、`algorithm_version`、`name`、`input_schema`（JSON Schema）、
   `output_schema`、`timeout_s`、`entry`。
2. 在 `operator.py` 的 `ENTRYPOINTS` 登记 `entry` → 执行函数；
   或改为命令/环境标识，由 `worker.py` 在隔离进程调用。
3. 在 `_CASE_ALGORITHMS` 追加 `(case_id, version) → [(algorithm_id, version), ...]`；
   正式绑定由 2 号经 C2 发布接口维护，本目录只保留本地样例固定绑定。
4. 新增 Alembic 迁移把登记项写入 `algorithms` / `case_algorithms` 表
   （`0007_experiments_runs.py` 已建表）。
5. 逐项跑已知样例，记录实测结果到票内验收证据。

## 登记模板（占位，非已登记算法）

```python
("ALGORITHM_ID", "1"): {
    "algorithm_id": "ALGORITHM_ID",
    "algorithm_version": "1",
    "name": "待算法持有人提供",
    "input_schema": { ... },   # 待提供输入格式与参数范围
    "output_schema": { ... },  # 待提供产物定义
    "timeout_s": 0,            # 待实测资源上限
    "entry": None,             # 待提供命令/依赖/权重
}
```

当前唯一可运行登记项：`edge/1`（本地样例算子，非教学算法）。
