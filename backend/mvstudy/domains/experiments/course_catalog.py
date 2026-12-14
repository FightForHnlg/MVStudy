"""30 号票：15 项课程算法登记清单（单一事实来源）。

来源：学长为 3 号确认的项目书 12 项（微信截图 2026-12-07，用户上传），
票面要求 15 项，学长授权"随便多找三个加进去"。3 项自选为经典机器视觉
教学算法（sobel / orb / morphology）。

每一项登记：版本、命令、依赖/权重、输入、参数、预期输出特征、实测状态。
诚实原则：未在本机真实运行过的项，measured_result 明确写"待部署环境实测"，
不编造指标；深度学习模型没有公开现成权重的，weights 写来源与获取方式，
不伪造下载链接。

case_id 为稳定 slug，待 2 号 29 号票录入案例后经 C2 发布接口对齐。
"""
from __future__ import annotations

from typing import Any

# 输入图片统一走 F1 受控文件；params 用 JSON Schema 供 A1 动态渲染。
_IMAGE_INPUT = {
    "type": "object",
    "required": ["input_file_id", "params"],
    "properties": {
        "input_file_id": {"type": "string", "description": "获准读取的 PNG/JPEG 文件编号"},
        "params": {
            "type": "object",
            "additionalProperties": False,
            "properties": {},
        },
    },
}


def _spec(
    *,
    algorithm_id: str,
    name: str,
    module: str,
    kind: str,
    entry: str,
    params: dict[str, Any],
    expected_output: str,
    command: str,
    dependencies: list[str],
    weights: str,
    measured_result: str,
    timeout_s: int,
    required: list[str] | None = None,
    extra_constraints: str = "",
) -> dict[str, Any]:
    schema = {
        "type": "object",
        "required": required if required is not None else list(params.keys()),
        "properties": params,
    }
    input_schema = {
        "type": "object",
        "required": ["input_file_id", "params"],
        "properties": {
            "input_file_id": {"type": "string", "description": "获准读取的 PNG/JPEG 文件编号"},
            "params": schema,
        },
    }
    return {
        "algorithm_id": algorithm_id,
        "algorithm_version": "1",
        "name": name,
        "module": module,
        "kind": kind,
        "source": "项目书" if not algorithm_id.startswith(("sobel", "orb", "morphology")) else "自选补充",
        "command": command,
        "dependencies": dependencies,
        "weights": weights,
        "input": "F1 受控单张图片（PNG/JPEG）",
        "input_schema": input_schema,
        "output_schema": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["file_id", "label"],
                "properties": {"file_id": {"type": "string"}, "label": {"type": "string"}},
            },
        },
        "expected_output": expected_output,
        "measured_result": measured_result,
        "timeout_s": timeout_s,
        "entry": entry,
        "extra_constraints": extra_constraints,
    }


_INT = lambda lo, hi, default, desc: {  # noqa: E731
    "type": "integer", "minimum": lo, "maximum": hi, "default": default, "description": desc,
}
_NUM = lambda lo, hi, default, desc: {  # noqa: E731
    "type": "number", "minimum": lo, "maximum": hi, "default": default, "description": desc,
}
_STR = lambda options, default, desc: {  # noqa: E731
    "type": "string", "enum": options, "default": default, "description": desc,
}

# 实测状态常量：避免把"未验证"伪装成"已通过"
LOCAL_VERIFIED = "本机实测通过（2026-12-07，合成样例图）"
PENDING_DEPLOY = "待部署环境实测：本机无 GPU/torch，未运行真实推理，禁止当作已通过"

_NO_DEPS = ["Pillow>=10", "numpy<2"]
_CV_DEPS = ["Pillow>=10", "numpy<2"]
_DL_DEPS = ["torch>=2.3", "ultralytics>=8.3", "opencv-python-headless>=4.9"]

# 15 项 = 项目书 12 项 + 自选 3 项
COURSE_ALGORITHMS: list[dict[str, Any]] = [
    # ---- 模块一：核心基础（6 项）----
    _spec(
        algorithm_id="preprocess",
        name="① OpenCV 图像预处理（工业零件表面杂质检测）",
        module="核心基础", kind="classical_cv", entry="local_preprocess",
        params={
            "filter_size": _INT(1, 31, 3, "高斯滤波核，必须为奇数"),
            "threshold": _INT(0, 255, 128, "二值化阈值"),
        },
        expected_output="滤波后的灰度二值图；边缘锯齿减少，杂质区域高亮",
        command="python -m mvstudy.domains.experiments.worker（entry=local_preprocess）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 OpenCV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
        extra_constraints="filter_size 必须为奇数",
    ),
    _spec(
        algorithm_id="camera-calib",
        name="② 相机标定（采集系统参数校准）",
        module="核心基础", kind="classical_cv", entry="local_camera_calib",
        params={
            "board_width": _INT(3, 20, 7, "棋盘格内角点列数"),
            "board_height": _INT(3, 20, 7, "棋盘格内角点行数"),
        },
        expected_output="棋盘格角点检测可视化图；检测到角点则标注，未检测到给出明确原因",
        command="python -m mvstudy.domains.experiments.worker（entry=local_camera_calib）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 OpenCV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="image-annotate",
        name="③ 图像数据结构和标注",
        module="核心基础", kind="classical_cv", entry="local_annotate",
        params={
            "label": {"type": "string", "minLength": 1, "maxLength": 40, "default": "object", "description": "标注类别名"},
            "box_w": _INT(1, 1000, 40, "标注框宽度（像素）"),
            "box_h": _INT(1, 1000, 40, "标注框高度（像素）"),
        },
        expected_output="带中心标注框与类别标签的图；框坐标为整数且在图像范围内",
        command="python -m mvstudy.domains.experiments.worker（entry=local_annotate）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 OpenCV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="binary-segment",
        name="④ 基于二值化的图像分割",
        module="核心基础", kind="classical_cv", entry="local_binary_segment",
        params={
            "threshold": _INT(0, 255, 127, "分割阈值"),
            "invert": {"type": "boolean", "default": False, "description": "是否反转前景/背景"},
        },
        expected_output="前景/背景二值分割图；像素值仅为 0 或 255",
        command="python -m mvstudy.domains.experiments.worker（entry=local_binary_segment）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 OpenCV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="template-ocr",
        name="⑤ 基于模式匹配的光学字符识别",
        module="核心基础", kind="classical_cv", entry="local_template_ocr",
        params={
            "min_area": _INT(1, 10000, 20, "连通域最小面积，小于则视为噪声"),
            "invert": {"type": "boolean", "default": False, "description": "深色文字在浅底上时开启"},
        },
        expected_output="字符候选连通域标注图；每个框对应一个候选字符区域",
        command="python -m mvstudy.domains.experiments.worker（entry=local_template_ocr）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统模式匹配）；不做字典纠错，不承诺字符识别准确率",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="deep-classify",
        name="⑥ 基于深度学习的图像分类",
        module="核心基础", kind="deep_learning", entry="remote_deep_classify",
        params={
            "top_k": _INT(1, 10, 3, "返回置信度最高的前 k 类"),
            "confidence": _NUM(0.0, 1.0, 0.25, "最低置信度阈值"),
        },
        expected_output="类别标签与置信度结果；产物为可视化标注图",
        command="部署环境：pip install ultralytics torch；YOLO26-cls(n) 推理",
        dependencies=_DL_DEPS,
        weights="Ultralytics 公开权重 yolo26n-cls.pt（部署时从官方发布下载并校验版本）",
        measured_result=PENDING_DEPLOY,
        timeout_s=120,
    ),
    # ---- 模块二：行业应用（4 项）----
    _spec(
        algorithm_id="mamba-pcb",
        name="⑦ 智能制造：PCB 缺陷检测",
        module="行业应用", kind="deep_learning", entry="remote_mamba_pcb",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "缺陷置信度阈值"),
            "iou": _NUM(0.1, 1.0, 0.5, "NMS IoU 阈值"),
        },
        expected_output="PCB 缺陷框标注图；输出缺陷位置与类别",
        command="部署环境：pip install ultralytics torch；公开检测模型推理（非论文原模型）",
        dependencies=_DL_DEPS,
        weights="未复现论文原 Mamba/PCB-MMF 权重（论文未公开可用 checkpoint）；用 Ultralytics 公开检测权重作教学底座，实测前需确认",
        measured_result=PENDING_DEPLOY,
        timeout_s=120,
    ),
    _spec(
        algorithm_id="yolo-board",
        name="⑧ 智能制造：板材缺陷检测（改进 YOLO）",
        module="行业应用", kind="deep_learning", entry="remote_yolo_board",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "缺陷置信度阈值"),
            "iou": _NUM(0.1, 1.0, 0.5, "NMS IoU 阈值"),
        },
        expected_output="板材缺陷框标注图；输出缺陷位置与类别",
        command="部署环境：pip install ultralytics torch；YOLO26(n) 推理（非论文改进结构）",
        dependencies=_DL_DEPS,
        weights="Ultralytics 公开权重 yolo26n.pt；论文改进结构权重未公开，教学底座用通用检测权重",
        measured_result=PENDING_DEPLOY,
        timeout_s=120,
    ),
    _spec(
        algorithm_id="transformer-picking",
        name="⑨ 果园：采摘机器人目标识别",
        module="行业应用", kind="deep_learning", entry="remote_transformer_picking",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "目标置信度阈值"),
            "iou": _NUM(0.1, 1.0, 0.5, "NMS IoU 阈值"),
        },
        expected_output="果实/目标框标注图；输出目标位置与类别",
        command="部署环境：pip install ultralytics torch；YOLO26(n) 或 RT-DETR 公开权重推理",
        dependencies=_DL_DEPS,
        weights="Ultralytics 公开检测权重 yolo26n.pt（RT-DETR 权重需单独获取）；非项目书指定论文模型",
        measured_result=PENDING_DEPLOY,
        timeout_s=120,
    ),
    _spec(
        algorithm_id="cnn-transformer-orchard",
        name="⑩ 果园：CNN+Transformer 融合场景感知",
        module="行业应用", kind="deep_learning", entry="remote_cnn_transformer",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "目标置信度阈值"),
            "iou": _NUM(0.1, 1.0, 0.5, "NMS IoU 阈值"),
        },
        expected_output="场景目标/分割标注图；输出感知结果",
        command="部署环境：pip install ultralytics torch；YOLO26-seg(n) 公开权重推理（非论文融合结构）",
        dependencies=_DL_DEPS,
        weights="Ultralytics 公开分割权重 yolo26n-seg.pt；论文融合结构权重未公开",
        measured_result=PENDING_DEPLOY,
        timeout_s=120,
    ),
    # ---- 模块三：综合实践（2 项）----
    _spec(
        algorithm_id="smart-line",
        name="⑪ 智能产线机器视觉综合应用（上料→缺陷→分拣）",
        module="综合实践", kind="pipeline", entry="remote_smart_line",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "缺陷置信度阈值"),
            "station": _STR(["load", "inspect", "sort"], "inspect", "流程站点"),
        },
        expected_output="综合流程结果图与站点判定记录",
        command="部署环境：组合 ④ 二值分割 + ⑧ 板材缺陷检测；流水线编排由 6 号部署",
        dependencies=_DL_DEPS,
        weights="复用 binary-segment 与 yolo-board 的权重/依赖",
        measured_result=PENDING_DEPLOY,
        timeout_s=180,
    ),
    _spec(
        algorithm_id="orchard-harvest",
        name="⑫ 果园水果采摘综合应用（识别→采摘点→定位）",
        module="综合实践", kind="pipeline", entry="remote_orchard_harvest",
        params={
            "confidence": _NUM(0.0, 1.0, 0.25, "果实置信度阈值"),
            "station": _STR(["detect", "locate", "harvest"], "detect", "流程站点"),
        },
        expected_output="综合流程结果图与站点判定记录",
        command="部署环境：组合 ⑨ 目标识别 + ⑩ 场景感知；流水线编排由 6 号部署",
        dependencies=_DL_DEPS,
        weights="复用 transformer-picking 与 cnn-transformer-orchard 的权重/依赖",
        measured_result=PENDING_DEPLOY,
        timeout_s=180,
    ),
    # ---- 自选补充 3 项（学长授权）----
    _spec(
        algorithm_id="sobel",
        name="⑬ Sobel 边缘检测（自选补充）",
        module="自选补充", kind="classical_cv", entry="local_sobel",
        params={
            "threshold": _INT(1, 255, 80, "梯度幅值阈值"),
            "direction": _STR(["x", "y", "both"], "both", "检测方向"),
        },
        expected_output="Sobel 梯度幅值二值图；边缘像素为 255",
        command="python -m mvstudy.domains.experiments.worker（entry=local_sobel）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 CV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="orb",
        name="⑭ ORB 特征点检测（自选补充）",
        module="自选补充", kind="classical_cv", entry="local_orb",
        params={
            "max_features": _INT(10, 2000, 300, "最大特征点数"),
        },
        expected_output="特征点标注图；检测到的角点以圆点标记",
        command="python -m mvstudy.domains.experiments.worker（entry=local_orb）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 CV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
    _spec(
        algorithm_id="morphology",
        name="⑮ 形态学处理（自选补充）",
        module="自选补充", kind="classical_cv", entry="local_morphology",
        params={
            "operation": _STR(["erode", "dilate", "open", "close"], "open", "形态学操作"),
            "kernel_size": _INT(1, 31, 3, "结构元素尺寸，必须为奇数"),
        },
        expected_output="形态学处理后的二值图；噪声点减少或断裂区域连通",
        command="python -m mvstudy.domains.experiments.worker（entry=local_morphology）",
        dependencies=_CV_DEPS,
        weights="不需要权重（传统 CV 算法）",
        measured_result=LOCAL_VERIFIED,
        timeout_s=30,
    ),
]

# case_id 稳定 slug；待 2 号 29 号票录入后经 C2 发布接口对齐
COURSE_CASE_BINDINGS: list[tuple[str, str]] = [
    (f"case-{i:02d}", item["algorithm_id"]) for i, item in enumerate(COURSE_ALGORITHMS, 1)
]

BY_ID = {item["algorithm_id"]: item for item in COURSE_ALGORITHMS}

assert len(COURSE_ALGORITHMS) == 15, "课程算法必须是 15 项"
assert len(BY_ID) == 15, "algorithm_id 不得重复"
