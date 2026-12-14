"""30 号票：15 项课程算法登记与算子的验收测试。

诚实原则的测试：明确断言深度学习项标注"待部署环境实测"，
防止有人把未验证项伪装成已通过。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mvstudy.domains.experiments import registry
from mvstudy.domains.experiments.course_catalog import (
    COURSE_ALGORITHMS,
    COURSE_CASE_BINDINGS,
)
from mvstudy.domains.experiments.course_operators import (
    local_annotate,
    local_binary_segment,
    local_camera_calib,
    local_morphology,
    local_orb,
    local_preprocess,
    local_sobel,
    local_template_ocr,
    remote_mamba_pcb,
)


@pytest.fixture
def sample_image(tmp_path: Path) -> str:
    """合成 8x8 棋盘格图，64x64 像素，明暗交替。"""
    a = np.zeros((64, 64), dtype=np.uint8)
    for y in range(8):
        for x in range(8):
            if (x + y) % 2 == 0:
                a[y * 8:(y + 1) * 8, x * 8:(x + 1) * 8] = 255
    p = tmp_path / "in.png"
    Image.fromarray(a).save(p)
    return str(p)


def test_registry_has_15_course_algorithms():
    assert len(COURSE_ALGORITHMS) == 15
    assert len({a["algorithm_id"] for a in COURSE_ALGORITHMS}) == 15
    for item in COURSE_ALGORITHMS:
        spec = registry.get_algorithm(item["algorithm_id"], "1")
        assert spec is not None, f"{item['algorithm_id']} 未登记"


def test_all_15_bound_to_case_version():
    assert len(COURSE_CASE_BINDINGS) == 15
    for case_id, aid in COURSE_CASE_BINDINGS:
        assert registry.case_version_visible(case_id, 1), case_id
        items = registry.list_algorithms(case_id, 1)
        assert any(i["algorithm_id"] == aid for i in items), (case_id, aid)


def test_every_algorithm_has_required_registration_fields():
    for item in COURSE_ALGORITHMS:
        for field in ("algorithm_version", "name", "command", "dependencies",
                      "weights", "input", "input_schema", "output_schema",
                      "expected_output", "measured_result", "timeout_s", "entry"):
            assert field in item, f"{item['algorithm_id']} 缺字段 {field}"
        assert item["timeout_s"] > 0


def test_pending_items_are_honestly_marked():
    """深度学习项不得伪装成已实测。"""
    pending = [a for a in COURSE_ALGORITHMS if "待部署" in a["measured_result"]]
    assert len(pending) == 7, [a["algorithm_id"] for a in pending]
    for item in pending:
        assert item["kind"] in ("deep_learning", "pipeline")


def test_traditional_items_are_verified_local():
    verified = [a for a in COURSE_ALGORITHMS if "本机实测" in a["measured_result"]]
    assert len(verified) == 8
    for item in verified:
        assert item["kind"] == "classical_cv"


@pytest.mark.parametrize("algorithm_id,bad_params,keyword", [
    ("preprocess", {"filter_size": 4, "threshold": 128}, "奇数"),
    ("binary-segment", {"threshold": 300, "invert": False}, "不能大于"),
    ("deep-classify", {"top_k": 0, "confidence": 0.5}, "不能小于"),
    ("sobel", {"threshold": 80, "direction": "z"}, "以下之一"),
    ("morphology", {"operation": "erode", "kernel_size": 2}, "奇数"),
])
def test_invalid_params_rejected_before_queue(algorithm_id, bad_params, keyword):
    spec = registry.get_algorithm(algorithm_id, "1")
    merged, err = registry.validate_params(spec, bad_params)
    assert err, f"{algorithm_id} 应拒绝非法参数"
    assert keyword in err, err


@pytest.mark.parametrize("algorithm_id,entry,params,check", [
    ("preprocess", "local_preprocess", {"filter_size": 3, "threshold": 128}, lambda d: d["total_pixels"] == 4096),
    ("camera-calib", "local_camera_calib", {"board_width": 7, "board_height": 7}, lambda d: d["corners_found"] > 0),
    ("image-annotate", "local_annotate", {"label": "obj", "box_w": 20, "box_h": 20}, lambda d: d["box"][0] >= 0),
    ("binary-segment", "local_binary_segment", {"threshold": 127, "invert": False}, lambda d: d["foreground_pixels"] > 0),
    ("template-ocr", "local_template_ocr", {"min_area": 10, "invert": False}, lambda d: d["candidate_count"] >= 1),
    ("sobel", "local_sobel", {"threshold": 80, "direction": "both"}, lambda d: d["edge_pixels"] > 0),
    ("orb", "local_orb", {"max_features": 50}, lambda d: 0 < d["keypoints"] <= 50),
    ("morphology", "local_morphology", {"operation": "open", "kernel_size": 3}, lambda d: d["foreground_after"] > 0),
])
def test_traditional_operator_produces_real_output(sample_image, tmp_path, algorithm_id, entry, params, check):
    from mvstudy.domains.experiments.course_operators import ENTRYPOINTS
    spec = registry.get_algorithm(algorithm_id, "1")
    assert spec["entry"] == entry
    fn = ENTRYPOINTS[entry]
    out = tmp_path / f"{entry}.png"
    detail = fn(sample_image, params, str(out))
    assert out.exists() and out.stat().st_size > 0, f"{entry} 未产出图片"
    assert check(detail), f"{entry} 输出异常: {detail}"
    with Image.open(out) as img:
        assert img.size == (64, 64)


def test_deep_learning_without_weights_fails_explicitly(sample_image, tmp_path):
    """无权重时明确失败，不伪造结果。"""
    out = tmp_path / "dl.png"
    with pytest.raises(RuntimeError, match="权重|依赖"):
        remote_mamba_pcb(sample_image, {"confidence": 0.25, "iou": 0.5}, str(out))
    assert not out.exists(), "失败不得产出伪造图片"


def test_orb_is_honestly_labeled_as_approximation(sample_image, tmp_path):
    out = tmp_path / "orb.png"
    detail = local_orb(sample_image, {"max_features": 50}, str(out))
    assert "Harris" in detail["method"]
    assert "非严格 ORB" in detail["method"]
