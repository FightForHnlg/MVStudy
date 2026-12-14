"""算法登记目录（13 号票 + 30 号票课程算法）。

登记项是 A1 的唯一事实来源：参数 schema、超时、输出 schema 都从这里渲染。
edge/1 是 03 号本地样例；COURSE_ALGORITHMS 是 30 号票的 15 项课程算法
（来源：course_catalog.py，项目书 12 项 + 学长授权自选 3 项）。

诚实原则：深度学习项 measured_result 标注"待部署环境实测"，不编造指标。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .course_catalog import COURSE_ALGORITHMS, COURSE_CASE_BINDINGS

# 每个登记项：id + version 联合唯一。input_schema 用 JSON Schema 描述 params。
_REGISTRY: dict[tuple[str, str], dict[str, Any]] = {
    ("edge", "1"): {
        "algorithm_id": "edge",
        "algorithm_version": "1",
        "name": "边缘检测（本地样例）",
        "input_schema": {
            "type": "object",
            "required": ["input_file_id", "params"],
            "properties": {
                "input_file_id": {"type": "string", "description": "获准读取的 PNG 或 JPEG 文件编号"},
                "params": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "low": {"type": "integer", "minimum": 0, "maximum": 255, "default": 50},
                        "high": {"type": "integer", "minimum": 0, "maximum": 255, "default": 150},
                    },
                },
            },
        },
        "output_schema": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["file_id", "label"],
                "properties": {"file_id": {"type": "string"}, "label": {"type": "string"}},
            },
        },
        "timeout_s": 30,
        "entry": "local_edge",  # 执行器分派键；正式算子改为命令/环境标识
    }
}

# 30 号票：15 项课程算法全部登记，id+version 联合唯一
for _item in COURSE_ALGORITHMS:
    _REGISTRY[(_item["algorithm_id"], _item["algorithm_version"])] = _item

# 案例版本 → 可用算子绑定。15 项课程案例用稳定 slug，待 2 号 C2 发布后对齐。
_CASE_ALGORITHMS: dict[tuple[str, int], list[tuple[str, str]]] = {
    ("edge-case", 1): [("edge", "1")],
}
for _i, _aid in COURSE_CASE_BINDINGS:
    _CASE_ALGORITHMS[(_i, 1)] = [(_aid, "1")]


def list_algorithms(case_id: str | None = None, version: int | None = None) -> list[dict[str, Any]]:
    """A1：返回可调用的登记算法。指定案例版本时只返回其绑定；版本不可见返回 []（由路由转 404）。"""
    if case_id is not None or version is not None:
        keys = _CASE_ALGORITHMS.get((case_id, version), [])
        return [deepcopy(_REGISTRY[k]) for k in keys]
    return [deepcopy(v) for v in _REGISTRY.values()]


def case_version_visible(case_id: str, version: int) -> bool:
    return (case_id, version) in _CASE_ALGORITHMS


def get_algorithm(algorithm_id: str, algorithm_version: str) -> dict[str, Any] | None:
    item = _REGISTRY.get((algorithm_id, algorithm_version))
    return deepcopy(item) if item else None


def validate_params(spec: dict[str, Any], params: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """按 A1 的 input_schema 校验 params：类型、范围、未知键、默认值、参数间约束。

    返回 (合并默认值后的参数, 错误信息)。错误信息非空即不合法，调用方须在入队前拒绝。
    """
    if not isinstance(params, dict):
        return {}, "params 必须是对象。"
    pspec = spec["input_schema"]["properties"]["params"]
    properties: dict[str, Any] = pspec.get("properties", {})
    additional = pspec.get("additionalProperties", True)

    for key in params:
        if key not in properties and not additional:
            return {}, f"未知参数：{key}"

    merged: dict[str, Any] = {}
    for name, rule in properties.items():
        if name in params:
            value = params[name]
            expected = rule.get("type")
            if expected == "integer":
                if isinstance(value, bool) or not isinstance(value, int):
                    return {}, f"{name} 必须是整数。"
            elif expected == "number":
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return {}, f"{name} 必须是数字。"
            elif expected == "string":
                if not isinstance(value, str):
                    return {}, f"{name} 必须是文本。"
                if "enum" in rule and value not in rule["enum"]:
                    return {}, f"{name} 必须是以下之一：{', '.join(rule['enum'])}。"
                if "minLength" in rule and len(value) < rule["minLength"]:
                    return {}, f"{name} 至少 {rule['minLength']} 个字符。"
                if "maxLength" in rule and len(value) > rule["maxLength"]:
                    return {}, f"{name} 至多 {rule['maxLength']} 个字符。"
            elif expected == "boolean" and not isinstance(value, bool):
                return {}, f"{name} 必须是布尔值。"
            if "minimum" in rule and value < rule["minimum"]:
                return {}, f"{name} 不能小于 {rule['minimum']}。"
            if "maximum" in rule and value > rule["maximum"]:
                return {}, f"{name} 不能大于 {rule['maximum']}。"
            merged[name] = value
        elif "default" in rule:
            merged[name] = rule["default"]
        else:
            return {}, f"缺少参数：{name}"

    # 参数间限制由 3 号负责（A1 契约）；双阈值必须 low < high。
    if spec["algorithm_id"] == "edge" and merged.get("low", 0) >= merged.get("high", 0):
        return {}, "低阈值必须小于高阈值。"
    # 30 号票：奇数核约束（高斯/形态学结构元素）
    for key in ("filter_size", "kernel_size"):
        if key in merged and merged[key] % 2 != 1:
            return {}, f"{key} 必须为奇数。"
    return merged, ""
