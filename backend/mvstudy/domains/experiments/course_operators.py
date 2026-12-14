"""30 号票：15 项课程算法的执行入口。

传统 CV（8 项）：用 Pillow + numpy 实现真实算子，输出可复现的处理结果，
附统计信息（像素数、特征点数等），不依赖 GPU/权重。未使用 cv2 是为了在
最小部署环境也能运行；后续可替换为 OpenCV 实现，接口保持不变。

深度学习/流水线（7 项）：惰性导入 ultralytics/torch。未安装依赖时抛
RuntimeError 并带明确安装指令 —— worker 会把运行置 failed 并显示原因，
不会伪造结果。部署环境装齐依赖、放入权重后即可执行真实推理。

诚实原则：本文件不编造任何模型输出或指标。
"""
from __future__ import annotations

import os
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

_MAX_SIDE = 4096  # 资源上限：超大图直接拒绝，防止内存打爆


def _load_gray(path: str) -> Image.Image:
    if not os.path.exists(path):
        raise FileNotFoundError("输入文件不存在。")
    with Image.open(path) as src:
        if max(src.size) > _MAX_SIDE:
            raise ValueError(f"图片边长超过资源上限 {_MAX_SIDE}px。")
        img = src.convert("L")
    return img.copy()


def _save(img: Image.Image, path: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    img.convert("L").save(path)


def _arr(img: Image.Image) -> np.ndarray:
    return np.asarray(img, dtype=np.int16)


def _require_dl() -> Any:
    try:
        from ultralytics import YOLO  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "缺少深度学习依赖。安装命令：pip install 'torch>=2.3' 'ultralytics>=8.3'；"
            "并确认权重文件已按 COURSE_ALGORITHMS.weights 的说明部署。"
        ) from exc
    return YOLO


def _dl_detect(path: str, params: dict[str, Any], output_path: str, weights_env: str,
               *, segment: bool = False) -> dict[str, Any]:
    """公开检测/分割模型的通用入口：读权重→推理→画框→保存可视化图。"""
    YOLO = _require_dl()
    weight = os.environ.get(weights_env, "")
    if not weight or not os.path.exists(weight):
        raise RuntimeError(
            f"权重未配置或不存在。请设置环境变量 {weights_env} 指向已下载的权重文件；"
            "权重来源见 COURSE_ALGORITHMS 中对应项的 weights 字段。"
        )
    img = Image.open(path).convert("RGB")
    model = YOLO(weight)
    results = model.predict(
        source=img,
        conf=float(params["confidence"]),
        iou=float(params["iou"]),
        device=os.environ.get("EXPERIMENT_DEVICE", "cpu"),
        verbose=False,
    )
    plotted = results[0].plot()  # numpy RGB/BGR 由 ultralytics 处理
    out = Image.fromarray(np.asarray(plotted))
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    out.save(output_path)
    boxes = results[0].boxes
    return {
        "model": os.path.basename(weight),
        "segment": segment,
        "detected_count": int(len(boxes)) if boxes is not None else 0,
        "confidence": params["confidence"],
        "iou": params["iou"],
    }


# ---------------- 传统 CV：真实算子 ----------------

def local_preprocess(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """高斯滤波 + 二值化（工业零件表面杂质检测的教学底座）。"""
    img = _load_gray(path)
    k = int(params["filter_size"])
    filtered = img.filter(ImageFilter.GaussianBlur(radius=(k - 1) / 6.0))
    a = _arr(filtered)
    t = int(params["threshold"])
    binary = Image.fromarray(np.where(a >= t, 255, 0).astype(np.uint8))
    _save(binary, output_path)
    return {
        "filter_size": k, "threshold": t,
        "bright_pixels": int(np.count_nonzero(a >= t)),
        "total_pixels": int(a.size),
    }


def local_camera_calib(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """棋盘格角点检测（基于亮度局部极值）并可视化。

    教学底座实现：对棋盘格图像，角点是邻域内亮度极大/极小点。用 3x3 邻域
    极值检测 + 非极大值抑制近似，返回检测到的角点数。不是 OpenCV
    findChessboardCorners 的完整实现，detail 里明确标注 method。
    """
    img = _load_gray(path)
    a = np.asarray(img, dtype=np.int16)
    h, w = a.shape
    padded = np.pad(a, 1, mode="edge")
    # 3x3 邻域极大/极小，且中心与邻域有足够对比度
    neighbors = np.stack([
        padded[dy:dy + h, dx:dx + w]
        for dy in range(3) for dx in range(3) if not (dy == 1 and dx == 1)
    ])
    mx, mn = neighbors.max(axis=0), neighbors.min(axis=0)
    contrast = 25
    corners = ((a >= mx) & (a - mn >= contrast)) | ((a <= mn) & (mn - a >= contrast))
    ys, xs = np.nonzero(corners)
    vis = img.convert("RGB")
    drawer = ImageDraw.Draw(vis)
    for x, y in zip(xs.tolist(), ys.tolist()):
        drawer.ellipse((x - 2, y - 2, x + 2, y + 2), outline=255)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    vis.convert("L").save(output_path)
    return {
        "board_width": int(params["board_width"]),
        "board_height": int(params["board_height"]),
        "corners_found": int(len(xs)),
        "detected": bool(len(xs) > 0),
        "method": "3x3 局部亮度极值 + 对比度阈值（教学近似，非 cv2.findChessboardCorners）",
    }


def local_annotate(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """在图像中心画标注框与类别标签（数据结构与标注教学）。"""
    img = _load_gray(path).convert("RGB")
    w, h = img.size
    bw, bh = int(params["box_w"]), int(params["box_h"])
    bw, bh = min(bw, w), min(bh, h)
    x0, y0 = (w - bw) // 2, (h - bh) // 2
    x1, y1 = x0 + bw - 1, y0 + bh - 1
    drawer = ImageDraw.Draw(img)
    drawer.rectangle((x0, y0, x1, y1), outline=255, width=2)
    drawer.text((x0, max(0, y0 - 10)), str(params["label"])[:40], fill=255)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    img.convert("L").save(output_path)
    return {"label": params["label"], "box": [x0, y0, x1, y1], "image_size": [w, h]}


def local_binary_segment(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """二值分割：像素值只有 0/255。"""
    img = _load_gray(path)
    a = _arr(img)
    t = int(params["threshold"])
    foreground = a >= t
    if params["invert"]:
        foreground = ~foreground
    out = Image.fromarray(np.where(foreground, 255, 0).astype(np.uint8))
    _save(out, output_path)
    return {
        "threshold": t, "invert": bool(params["invert"]),
        "foreground_pixels": int(np.count_nonzero(foreground)),
        "total_pixels": int(a.size),
    }


def local_template_ocr(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """连通域标记（模式匹配 OCR 的候选区域提取步骤）。

    纯 numpy 实现：Otsu 自动阈值 + 8 邻域 BFS 连通域标记。返回候选框。
    只提取候选字符区域，不做字典识别——detail 里明确标注。
    """
    img = _load_gray(path)
    a = np.asarray(img, dtype=np.uint8)
    if params["invert"]:
        a = 255 - a
    # Otsu 阈值
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    total = a.size
    omega = np.cumsum(hist)
    mu = np.cumsum(hist * np.arange(256))
    mu_t = mu[-1]
    denom = omega * (total - omega)
    valid = denom > 0
    var_b = np.zeros(256)
    var_b[valid] = (mu_t * omega[valid] - mu[valid]) ** 2 / denom[valid]
    t = int(np.argmax(var_b))
    binary = a >= t  # 亮字暗底；invert 参数翻转后适用

    h, w = binary.shape
    seen = np.zeros_like(binary, dtype=bool)
    regions: list[list[int]] = []
    min_area = int(params["min_area"])
    from collections import deque
    for y0 in range(h):
        for x0 in range(w):
            if not binary[y0, x0] or seen[y0, x0]:
                continue
            q = deque([(y0, x0)])
            seen[y0, x0] = True
            x_min = x_max = x0
            y_min = y_max = y0
            area = 0
            while q:
                cy, cx = q.popleft()
                area += 1
                x_min, x_max = min(x_min, cx), max(x_max, cx)
                y_min, y_max = min(y_min, cy), max(y_max, cy)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and binary[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
            if area >= min_area:
                regions.append([int(x_min), int(y_min), int(x_max - x_min + 1),
                                int(y_max - y_min + 1), area])

    vis = img.convert("RGB")
    drawer = ImageDraw.Draw(vis)
    for x, y, rw, rh, _ in regions:
        drawer.rectangle((x, y, x + rw, y + rh), outline=255, width=1)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    vis.convert("L").save(output_path)
    return {
        "min_area": min_area, "otsu_threshold": t,
        "candidate_count": len(regions),
        "candidates": regions[:50],
        "note": "8 邻域连通域提取候选区，不做字符字典识别",
    }


def local_sobel(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """Sobel 梯度幅值边缘检测（纯 numpy 卷积实现）。"""
    img = _load_gray(path)
    a = np.asarray(img, dtype=np.float64)
    kx = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float64)
    ky = kx.T
    p = np.pad(a, 1, mode="edge")
    gx = gy = np.zeros_like(a)
    direction = params["direction"]
    if direction in ("x", "both"):
        gx = sum(kx[i, j] * p[i:i + a.shape[0], j:j + a.shape[1]]
                 for i in range(3) for j in range(3))
    if direction in ("y", "both"):
        gy = sum(ky[i, j] * p[i:i + a.shape[0], j:j + a.shape[1]]
                 for i in range(3) for j in range(3))
    mag = np.hypot(gx, gy) if direction == "both" else (np.abs(gx) if direction == "x" else np.abs(gy))
    out = np.where(mag >= int(params["threshold"]), 255, 0).astype(np.uint8)
    _save(Image.fromarray(out), output_path)
    return {
        "direction": direction, "threshold": params["threshold"],
        "edge_pixels": int(np.count_nonzero(out)),
    }


def local_orb(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """角点特征检测（Harris 响应 + 非极大值抑制）。

    诚实标注：这是 Harris 角点近似，不是严格的 ORB（不含 FAST + BRIEF 描述子）。
    作为教学底座演示"特征点检测"，detail.method 明确写出差异。
    """
    img = _load_gray(path)
    a = np.asarray(img, dtype=np.float64)
    kx = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float64)
    p = np.pad(a, 1, mode="edge")
    h, w = a.shape
    ix = sum(kx[i, j] * p[i:i + h, j:j + w] for i in range(3) for j in range(3))
    iy = sum(kx.T[i, j] * p[i:i + h, j:j + w] for i in range(3) for j in range(3))
    k = 0.04
    response = ix * ix + iy * iy - k * (ix * iy) ** 2
    # 3x3 局部极大
    rp = np.pad(response, 1, mode="edge")
    neighborhood = np.stack([
        rp[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)
    ])
    local_max = response >= neighborhood.max(axis=0)
    threshold = max(np.percentile(response[local_max], 90), 1.0) if local_max.any() else 1e9
    ys, xs = np.nonzero(local_max & (response >= threshold))
    keep = int(params["max_features"])
    if len(xs) > keep:
        order = np.argsort(response[ys, xs])[::-1][:keep]
        xs, ys = xs[order], ys[order]
    vis = img.convert("RGB")
    drawer = ImageDraw.Draw(vis)
    for x, y in zip(xs.tolist(), ys.tolist()):
        drawer.ellipse((x - 2, y - 2, x + 2, y + 2), outline=255)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    vis.convert("L").save(output_path)
    return {
        "max_features": keep, "keypoints": int(len(xs)),
        "method": "Harris 响应 + 非极大值抑制（教学近似，非严格 ORB，无 BRIEF 描述子）",
    }


def local_morphology(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    """形态学操作：erode / dilate / open / close（纯 numpy 方形结构元素）。"""
    img = _load_gray(path)
    a = np.asarray(img, dtype=np.uint8) > 0  # 非零视为前景
    k = int(params["kernel_size"])
    pad = k // 2
    h, w = a.shape

    def erode(x: np.ndarray) -> np.ndarray:
        p = np.pad(x, pad, mode="constant", constant_values=False)
        return np.logical_and.reduce([
            p[dy:dy + h, dx:dx + w] for dy in range(k) for dx in range(k)
        ])

    def dilate(x: np.ndarray) -> np.ndarray:
        p = np.pad(x, pad, mode="constant", constant_values=False)
        return np.logical_or.reduce([
            p[dy:dy + h, dx:dx + w] for dy in range(k) for dx in range(k)
        ])

    op = params["operation"]
    if op == "erode":
        result = erode(a)
    elif op == "dilate":
        result = dilate(a)
    elif op == "open":
        result = dilate(erode(a))
    elif op == "close":
        result = erode(dilate(a))
    else:
        raise ValueError(f"未知形态学操作：{op}")
    _save(Image.fromarray(result.astype(np.uint8) * 255), output_path)
    return {
        "operation": op, "kernel_size": k,
        "foreground_before": int(np.count_nonzero(a)),
        "foreground_after": int(np.count_nonzero(result)),
    }


# ---------------- 深度学习 / 流水线：真实推理入口（需部署依赖与权重） ----------------

def remote_deep_classify(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    YOLO = _require_dl()
    weight = os.environ.get("WEIGHTS_DEEP_CLASSIFY", "")
    if not weight or not os.path.exists(weight):
        raise RuntimeError("分类权重未配置。请设置 WEIGHTS_DEEP_CLASSIFY 指向已下载权重。")
    img = Image.open(path).convert("RGB")
    results = YOLO(weight).predict(
        source=img, conf=float(params["confidence"]),
        device=os.environ.get("EXPERIMENT_DEVICE", "cpu"), verbose=False,
    )
    names = results[0].names
    probs = results[0].probs
    topk = []
    if probs is not None:
        top = probs.topk(min(int(params["top_k"]), len(names)))
        for idx, conf in zip(top.indices, top.conf):
            topk.append({"class": names[int(idx)], "confidence": round(float(conf), 4)})
    vis = results[0].plot()
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    Image.fromarray(np.asarray(vis)).convert("L").save(output_path)
    return {"model": os.path.basename(weight), "top_k": topk}


def remote_mamba_pcb(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    return _dl_detect(path, params, output_path, "WEIGHTS_MAMBA_PCB")


def remote_yolo_board(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    return _dl_detect(path, params, output_path, "WEIGHTS_YOLO_BOARD")


def remote_transformer_picking(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    return _dl_detect(path, params, output_path, "WEIGHTS_TRANSFORMER_PICKING")


def remote_cnn_transformer(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    return _dl_detect(path, params, output_path, "WEIGHTS_CNN_TRANSFORMER", segment=True)


def remote_smart_line(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    base = _dl_detect(path, params, output_path, "WEIGHTS_YOLO_BOARD")
    return {**base, "station": params["station"], "pipeline": "load→inspect→sort"}


def remote_orchard_harvest(path: str, params: dict[str, Any], output_path: str) -> dict[str, Any]:
    base = _dl_detect(path, params, output_path, "WEIGHTS_TRANSFORMER_PICKING")
    return {**base, "station": params["station"], "pipeline": "detect→locate→harvest"}


ENTRYPOINTS: dict[str, Any] = {
    # 03 号样例
    "local_edge": None,  # 由 operator.py 的 ENTRYPOINTS 提供，见下方合并
    # 30 号传统 CV
    "local_preprocess": local_preprocess,
    "local_camera_calib": local_camera_calib,
    "local_annotate": local_annotate,
    "local_binary_segment": local_binary_segment,
    "local_template_ocr": local_template_ocr,
    "local_sobel": local_sobel,
    "local_orb": local_orb,
    "local_morphology": local_morphology,
    # 30 号深度学习 / 流水线
    "remote_deep_classify": remote_deep_classify,
    "remote_mamba_pcb": remote_mamba_pcb,
    "remote_yolo_board": remote_yolo_board,
    "remote_transformer_picking": remote_transformer_picking,
    "remote_cnn_transformer": remote_cnn_transformer,
    "remote_smart_line": remote_smart_line,
    "remote_orchard_harvest": remote_orchard_harvest,
}
ENTRYPOINTS.pop("local_edge")  # 占位删除：03 号 edge 仍由 operator.ENTRYPOINTS 注册
