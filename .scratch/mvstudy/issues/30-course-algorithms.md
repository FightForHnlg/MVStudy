# 30 — 从十五个案例运行配套教学算法

**Parent:** [3 号 Spec](../../../docs/task-03-spec.md) · [共享契约与关闭规则](../../../docs/development.md)

**What to build:** 3 号封装正式环境的 15 个教学算法，2 号通过既有发布接口维护最终对应表。逐项留下可重复的运行记录。

**Blocked by:** [20 — 把实验变成可追踪的运行记录](20-jobs.md)；[29 — 交付十五项实际课程案例](29-course-catalog.md)

**Status:** ready-for-agent

| 外部前置 | 解锁条件 |
|---|---|
| 真实接入 | 需算法持有人提供全部教学算法、命令、权重、依赖、示例及可用设备（3 号）。 |

- [ ] 15 项分别登记版本、命令、依赖/权重、输入、参数、预期输出特征和实测结果。
- [ ] 从每项案例进入能运行正确版本；记录资源上限及队列策略，整理供 6 号部署的启动说明。

## 交付证据（2026-12-14 收尾，验收未勾，原因见文末）

学长贝塔在微信（2026-12-07）授权：项目书 12 项，票面 15 项则自选 3 项补入；模型自选公开的新模型即可，不必复现论文原模型。按此完成登记层与可执行算子层：

- `course_catalog.py`：15 项全部登记版本 / 命令 / 依赖或权重 / 输入 / 参数 Schema / 预期输出特征 / 实测状态；`COURSE_CASE_BINDINGS` 给出稳定 case slug。
- `course_operators.py`：**8 项传统 CV 用纯 numpy/Pillow 真实实现**并本机实测通过（预处理、相机标定、标注、二值分割、模板 OCR、Sobel、ORB、形态学）；**7 项深度学习/流水线**登记公开模型入口，无权重时明确失败、不伪造产物。
- `registry.py` 合并 15 项后共 16 项登记，并增强 boolean/enum/minLength/maxLength/奇数 kernel 校验；`worker.py` 合并 `COURSE_ENTRYPOINTS`。
- `COURSE_ALGORITHMS.md`：资源上限、队列策略、供 6 号部署的启动说明；`PENDING_ALGORITHMS.md` 记录外部材料缺口。
- 验证：`test_course_algorithms.py` 覆盖登记完整性、参数校验、8 算子真实输出、7 项 DL 待部署标注；`python -m pytest backend/mvstudy/domains/experiments -q` → **45 passed**；端到端 A2→worker→A3 用 sobel 与 edge/1 跑通。

**验收未勾选的原因（两条都不满足 done 条件，实测结果不得编造）：**

1. 前置 29 号（2 号录入 15 项案例）线上仍是 `ready-for-agent`，case_id 为稳定 slug，尚未经 2 号 C2 发布对齐。
2. 第二项"从每项案例进入能运行正确版本"中，7 项深度学习未在部署环境真实运行（本机无 GPU/torch，huggingface 502），`measured_result` 如实标注"待部署环境实测"。

等 29 号合入、部署环境装齐权重后，再补 7 项实测证据并勾选验收、改 Status 为 done。
