# 30 号票：15 项课程算法登记与部署说明（供 6 号）

## 清单来源与诚实声明

- **12 项**来自项目书（微信群截图，学长贝塔 2026-12-07 提供）：模块一 6 项、模块二 4 项、模块三 2 项。
- **3 项自选**（学长授权"随便多找三个加进去"）：Sobel 边缘检测、ORB 特征点检测、形态学处理。
- 票面写 15 项，项目书写 12 项——差异已按学长答复处理。**29 号票（2 号录入 15 项课程案例）线上仍是 `ready-for-agent`，case_id 为稳定 slug，待 2 号 C2 发布后对齐。**
- 学长答复"就是选的模型""公开的很多""最好选新一点的模型"——深度学习项采用公开新模型作教学底座，**不是论文原模型**。论文原权重（PCB-MMF / 改进 YOLO 等）未公开可用 checkpoint，不伪造下载链接。
- **实测状态**：8 项传统 CV 本机实测通过；7 项深度学习/流水线标注 `待部署环境实测`，本机无 GPU/torch，未运行真实推理，**不得当作已通过**。

## 15 项一览

| # | case_id | algorithm_id | 名称 | 类型 | 实测状态 |
|---|---|---|---|---|---|
| 1 | case-01 | preprocess | OpenCV 图像预处理 | 传统 CV | 本机实测 |
| 2 | case-02 | camera-calib | 相机标定 | 传统 CV | 本机实测（近似算法） |
| 3 | case-03 | image-annotate | 图像数据结构和标注 | 传统 CV | 本机实测 |
| 4 | case-04 | binary-segment | 二值化图像分割 | 传统 CV | 本机实测 |
| 5 | case-05 | template-ocr | 模式匹配 OCR | 传统 CV | 本机实测（仅候选区） |
| 6 | case-06 | deep-classify | 深度学习图像分类 | DL | 待部署实测 |
| 7 | case-07 | mamba-pcb | PCB 缺陷检测 | DL | 待部署实测 |
| 8 | case-08 | yolo-board | 板材缺陷检测 | DL | 待部署实测 |
| 9 | case-09 | transformer-picking | 采摘目标识别 | DL | 待部署实测 |
| 10 | case-10 | cnn-transformer-orchard | 果园场景感知 | DL | 待部署实测 |
| 11 | case-11 | smart-line | 智能产线综合应用 | 流水线 | 待部署实测 |
| 12 | case-12 | orchard-harvest | 果园采摘综合应用 | 流水线 | 待部署实测 |
| 13 | case-13 | sobel | Sobel 边缘检测 | 传统 CV | 本机实测 |
| 14 | case-14 | orb | ORB 特征点检测 | 传统 CV | 本机实测（Harris 近似） |
| 15 | case-15 | morphology | 形态学处理 | 传统 CV | 本机实测 |

完整字段（版本/命令/依赖/权重/输入/参数 Schema/预期输出/实测状态）见 `course_catalog.py` 的 `COURSE_ALGORITHMS`。

## 部署依赖

### 传统 CV 8 项（无需 GPU，已在本机验证）
```
Pillow>=10
numpy<2
```
零外部权重。执行入口在 `course_operators.py`，纯 numpy/Pillow 实现。

**已知近似（诚实标注，detail 中也有）：**
- `camera-calib`：3×3 局部亮度极值检测，不是 `cv2.findChessboardCorners` 的完整标定。
- `template-ocr`：Otsu + 8 邻域连通域提取候选区，**不做字符字典识别**。
- `orb`：Harris 响应 + NMS，**不是严格 ORB**（无 FAST/BRIEF 描述子）。

### 深度学习/流水线 7 项（需部署环境准备）
```
torch>=2.3
ultralytics>=8.3
opencv-python-headless>=4.9   # ultralytics.plot() 依赖
```
权重通过环境变量指向**已下载**的文件，缺失时运行进入 `failed` 并显示具体缺失项（不伪造产物）：

| 算法 | 环境变量 | 权重来源（需自行下载并校验） |
|---|---|---|
| deep-classify | `WEIGHTS_DEEP_CLASSIFY` | Ultralytics YOLO26-cls 公开权重 |
| mamba-pcb | `WEIGHTS_MAMBA_PCB` | 论文原权重未公开；用公开检测权重作底座 |
| yolo-board | `WEIGHTS_YOLO_BOARD` | Ultralytics YOLO26 公开权重 |
| transformer-picking | `WEIGHTS_TRANSFORMER_PICKING` | Ultralytics YOLO26 / RT-DETR 公开权重 |
| cnn-transformer-orchard | `WEIGHTS_CNN_TRANSFORMER` | Ultralytics YOLO26-seg 公开权重 |
| smart-line | `WEIGHTS_YOLO_BOARD` | 复用 yolo-board |
| orchard-harvest | `WEIGHTS_TRANSFORMER_PICKING` | 复用 transformer-picking |

> 权重 URL 未在代码里写死：Ultralytics 权重版本会变，写死过期链接会误导部署。以官方文档当前发布的 URL 为准，下载后放到部署卷并设置环境变量。

设备：`EXPERIMENT_DEVICE`（默认 `cpu`），有 GPU 时设 `cuda:0`。

## worker 启动与队列策略

```bash
# 1. 迁移建表（0007_experiments_runs 含 algorithms/case_algorithms/runs/run_outputs）
alembic upgrade head

# 2. 启动 worker（可多副本；PostgreSQL 行锁 FOR UPDATE SKIP LOCKED 保证不重复领取）
PYTHONPATH=backend python -m mvstudy.domains.experiments.worker

# 3. 资源上限（已在 registry / operator 中实现）
#    - 单图边长上限 4096px（course_operators._MAX_SIDE）
#    - timeout_s：传统 CV 30s，DL 120s，流水线 180s
#    - 并发：由 worker 副本数控制；DB 行锁领取，无 Redis 依赖（首版统一基线）
```

## A1–A3 调用示例

```bash
# A1：查算法清单（含全部登记字段）
curl -H 'X-Actor: {"user_id":"u1"}' 'http://localhost:5000/api/algorithms?case_id=case-13&version=1'

# A2：提交运行
curl -X POST -H 'X-Actor: {"user_id":"u1"}' -H 'Content-Type: application/json' \
  -d '{"case_id":"case-13","version":1,"algorithm_id":"sobel","algorithm_version":"1",
       "input_file_id":"<F1文件编号>","params":{"threshold":80,"direction":"both"}}' \
  http://localhost:5000/api/runs

# A3：查状态与产物
curl -H 'X-Actor: {"user_id":"u1"}' http://localhost:5000/api/runs/<run_id>
```

## 验证记录（2026-12-07 实测）

- `pytest mvstudy/domains/experiments -q` → **39 passed**（03 号 11 + 20 号 8 + 30 号 20）
- 8 项传统 CV 算子全部产出真实图片与统计 detail
- 端到端：A2 提交 `sobel` → 202 queued → worker 领取 → succeeded → 产物 1 件 → A3 返回（41ms）
- 深度学习未实测：本机无 torch/GPU，`test_deep_learning_without_weights_fails_explicitly` 验证无权重时明确失败且不伪造产物
