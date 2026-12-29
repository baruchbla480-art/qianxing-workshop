"""离线矩形带求解进程。只接受照片掩码及经工坊检查的数值，不接收文件路径。
移植自 MiliastraTools miliastra_core/sketch.py 第 140、348–478、1734–2115 行，
GPL-3.0。原始实现和许可随包保留。本机有 ximgproc 时沿用其细化，无扩展时
改用 Zhang–Suen 双子步细化，报告真实引擎。保留十四组拟合和三轮补漏。
"""
from __future__ import annotations
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any, Callable, Sequence


def _load():
    if not (sys.flags.isolated and sys.flags.no_site):
        raise RuntimeError('矩形带计算仅供隔离模式调用')
    sys.path.append(str(Path(sys.prefix)/'Lib/site-packages'))
    global cv2,np
    import cv2
    import numpy as np
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)


@dataclass(frozen=True)
class RibbonRect:
    start: tuple[float, float]
    end: tuple[float, float]
    width_px: float
    source_path_index: int = 0
    source_point_count: int = 2

def _progress(callback: ProgressCallback | None, percent: int, message: str) -> None:
    if callback is not None:
        callback(max(0, min(100, int(percent))), message)


def _subprogress(
    callback: ProgressCallback | None,
    start: int,
    end: int,
    prefix: str = "",
) -> ProgressCallback | None:
    """把子任务 0..100 的进度映射到父任务的指定区间。"""
    if callback is None:
        return None
    lower = max(0, min(100, int(start)))
    upper = max(lower, min(100, int(end)))

    def mapped(percent: int, message: str) -> None:
        value = lower + round((upper - lower) * max(0, min(100, int(percent))) / 100.0)
        callback(value, f"{prefix}{message}" if prefix else message)

    return mapped

def _thin_array(mask):
    # Zhang–Suen，保留图片边界，与 ximgproc 对边缘的处理一致。
    plane=mask.copy().astype(bool)
    for iteration in range(max(mask.shape)+1):
        changed=False
        for phase in (0,1):
            t,tr,r,br,b,bl,l,tl=ring=(plane[:-2,1:-1],plane[:-2,2:],plane[1:-1,2:],
                plane[2:,2:],plane[2:,1:-1],plane[2:,:-2],plane[1:-1,:-2],plane[:-2,:-2])
            n=sum(ring,np.zeros_like(t,dtype=np.uint8))
            runs=sum((~p&q for p,q in zip(ring,ring[1:]+ring[:1])),np.zeros_like(t,dtype=np.uint8))
            fixed=(t&r&b)|(r&b&l) if not phase else (t&r&l)|(t&b&l)
            delete=plane[1:-1,1:-1] & (n>=2)&(n<=6)&(runs==1)&~fixed
            if delete.any():
                plane[1:-1,1:-1][delete]=False
                changed=True
        if not changed:return plane,iteration+1
    raise ValueError('中心线细化未收敛')


def zhang_suen_thinning(
    mask: np.ndarray,
    max_iterations: int = 512,
    progress_callback: ProgressCallback | None = None,
) -> tuple[np.ndarray, int]:
    del max_iterations  # OpenCV 的实现内部迭代到收敛，不暴露迭代上限。
    image = mask.astype(np.uint8)
    if image.shape[0] < 3 or image.shape[1] < 3:
        _progress(progress_callback, 100, "图像尺寸过小，跳过中心线细化")
        return image.astype(bool), 0
    _progress(progress_callback, 10, "正在使用 OpenCV Zhang-Suen 算法提取中心线")
    if not hasattr(getattr(cv2,'ximgproc',None),'thinning'):
        return _thin_array(mask)
    thinned = cv2.ximgproc.thinning(
        image * 255,
        thinningType=cv2.ximgproc.THINNING_ZHANGSUEN,
    )
    _progress(progress_callback, 100, "OpenCV 中心线细化完成")
    return thinned > 0, 1


def _component_count(mask: np.ndarray) -> int:
    if not mask.any():
        return 0
    count, _ = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    return max(0, int(count) - 1)


def _junction_count(mask: np.ndarray) -> int:
    if not mask.any():
        return 0
    padded = np.pad(mask.astype(np.uint8), 1)
    neighbors = (
        padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:]
        + padded[1:-1, :-2] + padded[1:-1, 2:]
        + padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:]
    )
    return int(np.count_nonzero(mask & (neighbors > 2)))

def skeletonize_cleaned_mask(
    cleaned: np.ndarray,
    settings: SketchGiaSettings,
    progress_callback: ProgressCallback | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """只把已清理线稿转换为中心骨架。"""
    selected_radius = 0
    explored: list[dict[str, Any]] = []
    if settings.auto_thin_wide_lines:
        max_radius = max(0, min(8, int(settings.wide_line_search_radius)))
        original_components = max(1, _component_count(cleaned))
        best: tuple[float, np.ndarray, int, int] | None = None
        candidate_count = max_radius + 1
        for candidate_index, radius in enumerate(range(candidate_count)):
            candidate_start = round(candidate_index * 92 / max(candidate_count, 1))
            candidate_end = round((candidate_index + 1) * 92 / max(candidate_count, 1))
            _progress(
                progress_callback,
                candidate_start,
                f"正在探索宽线中心：候选 {candidate_index + 1}/{candidate_count}，膨胀半径 {radius}",
            )
            if radius == 0:
                candidate_mask = cleaned
            else:
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1))
                candidate_mask = cv2.dilate(cleaned.astype(np.uint8), kernel) > 0
            candidate_skeleton, candidate_iterations = zhang_suen_thinning(
                candidate_mask,
                progress_callback=_subprogress(
                    progress_callback,
                    candidate_start,
                    candidate_end,
                    f"候选 {candidate_index + 1}/{candidate_count}：",
                ),
            )
            pixels = int(candidate_skeleton.sum())
            components = _component_count(candidate_skeleton)
            junctions = _junction_count(candidate_skeleton)
            lost_components = max(0, original_components - components)
            score = pixels + junctions * 0.35 + radius * max(1, pixels) * 0.02 + lost_components * 250.0
            explored.append(
                {
                    "dilation_radius": radius,
                    "skeleton_pixels": pixels,
                    "components": components,
                    "junction_pixels": junctions,
                    "score": float(score),
                }
            )
            if best is None or score < best[0]:
                best = (score, candidate_skeleton, candidate_iterations, radius)
        assert best is not None
        _, skeleton, thinning_iterations, selected_radius = best
    else:
        _progress(progress_callback, 40, "已关闭自动细化，直接使用清理后的线稿")
        skeleton = cleaned.astype(bool)
        thinning_iterations = 0

    _progress(progress_callback, 96, "正在统计骨架连通结构")
    summary = {
        "skeleton_pixels": int(skeleton.sum()),
        "thinning_enabled": bool(settings.auto_thin_wide_lines),
        "thinning_engine": (
            ("opencv_ximgproc_zhang_suen" if hasattr(getattr(cv2,'ximgproc',None),'thinning') else "numpy_zhang_suen")
            if settings.auto_thin_wide_lines
            else "disabled"
        ),
        "thinning_iterations": int(thinning_iterations),
        "wide_line_search_radius": int(settings.wide_line_search_radius),
        "selected_dilation_radius": int(selected_radius),
        "wide_line_candidates": explored,
    }
    _progress(progress_callback, 100, "中心骨架提取完成")
    return skeleton, summary

def _ribbon_rect_corners(rect: RibbonRect) -> np.ndarray:
    start = np.asarray(rect.start, dtype=np.float64)
    end = np.asarray(rect.end, dtype=np.float64)
    direction = end - start
    length = float(np.linalg.norm(direction))
    if length <= 1e-12:
        return np.repeat(start[None, :], 4, axis=0)
    unit = direction / length
    normal = np.asarray([-unit[1], unit[0]], dtype=np.float64)
    half_width = max(0.5, float(rect.width_px) * 0.5)
    return np.asarray(
        [
            start + normal * half_width,
            end + normal * half_width,
            end - normal * half_width,
            start - normal * half_width,
        ],
        dtype=np.float64,
    )


def _ribbon_rectangles_mask(
    rects: Sequence[RibbonRect],
    image_size: tuple[int, int],
) -> np.ndarray:
    width, height = map(int, image_size)
    canvas = np.zeros((max(1, height), max(1, width)), dtype=np.uint8)
    for rect in rects:
        corners = np.round(_ribbon_rect_corners(rect)).astype(np.int32)
        cv2.fillConvexPoly(canvas, corners, 1)
    return canvas.astype(bool)


def _ribbon_coverage_metrics(
    target_mask: np.ndarray,
    rects: Sequence[RibbonRect],
    image_size: tuple[int, int],
) -> dict[str, float | int]:
    fitted = _ribbon_rectangles_mask(rects, image_size)
    target = target_mask.astype(bool)
    intersection = int(np.logical_and(target, fitted).sum())
    union = int(np.logical_or(target, fitted).sum())
    missed = int(np.logical_and(target, ~fitted).sum())
    overflow = int(np.logical_and(~target, fitted).sum())
    target_count = max(1, int(target.sum()))
    return {
        "intersection_pixels": intersection,
        "union_pixels": union,
        "missed_pixels": missed,
        "overflow_pixels": overflow,
        "iou": float(intersection / union) if union else 1.0,
        "miss_ratio": float(missed / target_count),
        "overflow_ratio": float(overflow / target_count),
        "total_error_ratio": float((missed + overflow) / target_count),
    }


def _component_to_ribbon_rect(
    component_mask: np.ndarray,
    *,
    padding_px: float = 0.75,
    source_path_index: int = -1,
) -> RibbonRect | None:
    """使用 OpenCV 最小面积旋转矩形生成漏覆盖补片。"""
    rows, cols = np.nonzero(component_mask)
    if len(rows) == 0:
        return None
    points = np.column_stack((cols, rows)).astype(np.float32)
    rotated_rect = cv2.minAreaRect(points)
    center = np.asarray(rotated_rect[0], dtype=np.float64)
    box = cv2.boxPoints(rotated_rect).astype(np.float64)
    edge_vectors = np.roll(box, -1, axis=0) - box
    edge_lengths = np.linalg.norm(edge_vectors, axis=1)
    major_index = int(np.argmax(edge_lengths))
    major_length = float(edge_lengths[major_index]) + 1.0 + 2.0 * float(padding_px)
    minor_length = float(np.min(edge_lengths)) + 1.0 + 2.0 * float(padding_px)
    major = edge_vectors[major_index]
    major_norm = float(np.linalg.norm(major))
    if major_norm <= 1e-9:
        major = np.asarray([1.0, 0.0], dtype=np.float64)
    else:
        major = major / major_norm
    start = center - major * major_length * 0.5
    end = center + major * major_length * 0.5
    return RibbonRect(
        start=(float(start[0]), float(start[1])),
        end=(float(end[0]), float(end[1])),
        width_px=max(1.0, minor_length),
        source_path_index=int(source_path_index),
        source_point_count=int(len(points)),
    )


def _add_ribbon_residual_patches(
    target_mask: np.ndarray,
    rects: Sequence[RibbonRect],
    image_size: tuple[int, int],
    *,
    target_miss_ratio: float,
    minimum_component_area: int,
    maximum_total_rectangles: int,
) -> tuple[list[RibbonRect], int, dict[str, float | int]]:
    """在数量救援上限内，为漏覆盖区域添加旋转矩形补片。"""
    result = list(rects)
    target_ratio = max(0.0, float(target_miss_ratio))
    min_area = max(1, int(minimum_component_area))
    max_total = max(len(result), int(maximum_total_rectangles))
    added = 0

    for _ in range(3):
        metrics = _ribbon_coverage_metrics(target_mask, result, image_size)
        if float(metrics["miss_ratio"]) <= target_ratio or len(result) >= max_total:
            return result, added, metrics

        fitted = _ribbon_rectangles_mask(result, image_size)
        missed = np.logical_and(target_mask.astype(bool), ~fitted).astype(np.uint8)
        label_count, labels, stats, _ = cv2.connectedComponentsWithStats(missed, connectivity=8)
        components: list[tuple[int, int]] = []
        for label in range(1, label_count):
            area = int(stats[label, cv2.CC_STAT_AREA])
            if area >= min_area:
                components.append((area, label))
        components.sort(reverse=True)
        if not components:
            return result, added, metrics

        added_this_round = 0
        for area, label in components:
            if len(result) >= max_total:
                break
            patch = _component_to_ribbon_rect(
                labels == label,
                padding_px=0.75,
                source_path_index=-(added + 1),
            )
            if patch is None:
                continue
            result.append(patch)
            added += 1
            added_this_round += 1
        if added_this_round == 0:
            break

    return result, added, _ribbon_coverage_metrics(target_mask, result, image_size)

def _split_width(samples,variation,min_run):
    # 原检测器丢弃了这个参数。只有作者传入时才按持续的宽度变化切段。
    table=[]
    i=0
    while i<len(samples):
        j=i+1
        while j<len(samples) and samples[j]==samples[i]:j+=1
        table.append((i,j,float(samples[i])))
        i=j
    stable=[(a,b,v) for a,b,v in table if b-a>=min_run and v>0.]
    pivots=[0]
    if stable:
        _,last,ref=stable[0]
        for a,b,v in stable[1:]:
            if abs(v-ref)>variation*ref:
                pivots.append((a+last)//2)
                ref=v
            last=b
    return list(zip(pivots,pivots[1:]+[len(samples)]))


def fit_ribbon_lines_opencv(
    skeleton: np.ndarray,
    distance_map: np.ndarray,
    *,
    straightness_tolerance_px: float,
    width_variation_tolerance: float,
    minimum_length_px: float,
    width_scale: float,
    minimum_width_px: float,
    joint_overlap_px: float,
    progress_callback: ProgressCallback | None = None,
) -> tuple[list[RibbonRect], dict[str, Any]]:
    """使用 OpenCV 概率霍夫变换把中心骨架检测为旋转矩形带。"""
    variation = width_variation_tolerance
    tolerance = max(0.0, float(straightness_tolerance_px))
    minimum_length = max(1.0, float(minimum_length_px))
    overlap = max(0.0, float(joint_overlap_px))
    hough_threshold = max(2, min(100, int(round(minimum_length * 0.5 + tolerance))))
    maximum_gap = max(0, min(64, int(round(tolerance))))
    _progress(progress_callback, 15, "正在使用 OpenCV HoughLinesP 检测中心线段")
    detected = cv2.HoughLinesP(
        skeleton.astype(np.uint8) * 255,
        rho=1.0,
        theta=np.pi / 720.0,
        threshold=hough_threshold,
        minLineLength=max(1.0, minimum_length),
        maxLineGap=maximum_gap,
    )
    if detected is None:
        return [], {
            "engine": "opencv_hough_lines_p",
            "detected_line_count": 0,
            "hough_threshold": hough_threshold,
            "max_line_gap_px": maximum_gap,
        }

    lines = detected.reshape(-1, 4)
    rects: list[RibbonRect] = []
    height, width = distance_map.shape
    for line_index, (x1, y1, x2, y2) in enumerate(lines):
        if line_index % max(1, len(lines) // 100) == 0:
            _progress(
                progress_callback,
                20 + round(75 * line_index / max(len(lines), 1)),
                f"正在计算 OpenCV 线段宽度：{line_index:,}/{len(lines):,}",
            )
        start = np.asarray([float(x1), float(y1)], dtype=np.float64)
        end = np.asarray([float(x2), float(y2)], dtype=np.float64)
        vector = end - start
        length = float(np.linalg.norm(vector))
        if length < minimum_length or length <= 1e-9:
            continue
        sample_count = max(2, int(math.ceil(length)) + 1)
        sample_x = np.clip(
            np.rint(np.linspace(start[0], end[0], sample_count)).astype(np.int32),
            0,
            width - 1,
        )
        sample_y = np.clip(
            np.rint(np.linspace(start[1], end[1], sample_count)).astype(np.int32),
            0,
            height - 1,
        )
        widths = 2.0 * distance_map[sample_y, sample_x] * float(width_scale)
        chunks=([(0,sample_count)] if variation is None else
                _split_width(widths,variation,max(2,int(math.ceil(minimum_length)))))
        origin=start.copy()
        axis=vector/length
        for low,high in chunks:
            piece=widths[low:high]
            start=origin+vector*max(low-.5,0.)/(sample_count-1)
            end=origin+vector*min(high-.5,sample_count-1)/(sample_count-1)
            span=float(np.linalg.norm(end-start))
            positive_widths = piece[piece > 0.0]
            width_px = max(
                float(minimum_width_px),
                float(np.percentile(positive_widths, 80.0))
                if positive_widths.size
                else float(minimum_width_px),
            )
            unit = axis
            extension = min(overlap * 0.5, span * 0.45)
            start = start - unit * extension
            end = end + unit * extension
            rects.append(
                RibbonRect(
                    start=(float(start[0]), float(start[1])),
                    end=(float(end[0]), float(end[1])),
                    width_px=float(width_px),
                    source_path_index=int(line_index),
                    source_point_count=int(high-low),
                )
            )

    _progress(progress_callback, 100, f"OpenCV 线段检测完成，共 {len(rects):,} 个旋转矩形")
    return rects, {
        "engine": "opencv_hough_lines_p",
        "detected_line_count": int(len(lines)),
        "accepted_line_count": int(len(rects)),
        "hough_threshold": int(hough_threshold),
        "max_line_gap_px": int(maximum_gap),
        "theta_resolution_degrees": 0.25,
    }


class NoFit(ValueError):
    """有前景，但当前上游拟合器没有预算内的候选。"""


def fit_ribbon_rectangles_to_budget(
    mask: np.ndarray,
    image_size: tuple[int, int],
    settings: SketchGiaSettings,
    progress_callback: ProgressCallback | None = None,
) -> tuple[list[RibbonRect], dict[str, Any], np.ndarray]:
    """使用 OpenCV 检测线段、估计宽度并按覆盖率选择旋转矩形。"""
    target_mask = mask.astype(bool)
    if not target_mask.any():
        raise ValueError("处理线稿预览为空，无法构造矩形带网格")

    _progress(progress_callback, 2, "正在从线稿区域提取中心路径")
    skeleton, skeleton_summary = skeletonize_cleaned_mask(
        target_mask,
        settings,
        progress_callback=_subprogress(progress_callback, 3, 22),
    )
    if not skeleton.any():
        raise NoFit("线稿区域无法提取中心路径")
    _progress(progress_callback, 23, "正在准备 OpenCV 线段检测输入")
    distance_map = cv2.distanceTransform(target_mask.astype(np.uint8), cv2.DIST_L2, 5)

    target = max(1, int(settings.ribbon_max_primitives))
    slack_ratio = max(0.0, float(settings.ribbon_budget_slack_ratio))
    allowed_max = max(target, int(math.ceil(target * (1.0 + slack_ratio))))
    target_miss_ratio = max(0.0, min(1.0, float(settings.ribbon_target_miss_ratio)))
    rescue_ratio = max(slack_ratio, float(settings.ribbon_coverage_rescue_ratio))
    coverage_rescue_max = max(allowed_max, int(math.ceil(target * (1.0 + rescue_ratio))))
    base_tolerance = max(0.0, float(settings.ribbon_straightness_tolerance_px))
    diagonal = max(1.0, math.hypot(*image_size))

    candidates: list[dict[str, Any]] = []
    maximum_candidates = 14
    for candidate_index in range(maximum_candidates):
        fraction = candidate_index / max(maximum_candidates - 1, 1)
        tolerance = base_tolerance + (diagonal * 0.20 - base_tolerance) * (fraction ** 2)
        start_progress = 42 + round(44 * candidate_index / maximum_candidates)
        end_progress = 42 + round(44 * (candidate_index + 1) / maximum_candidates)
        rects, detector_summary = fit_ribbon_lines_opencv(
            skeleton,
            distance_map,
            straightness_tolerance_px=tolerance,
            width_variation_tolerance=settings.ribbon_width_variation_tolerance,
            minimum_length_px=settings.ribbon_minimum_length_px,
            width_scale=settings.ribbon_width_scale,
            minimum_width_px=settings.ribbon_minimum_width_px,
            joint_overlap_px=settings.ribbon_joint_overlap_px,
            progress_callback=_subprogress(
                progress_callback,
                start_progress,
                end_progress,
                f"候选 {candidate_index + 1}/{maximum_candidates}：",
            ),
        )
        if not rects:
            continue
        base_count = len(rects)
        rescued_rects, residual_patch_count, coverage = _add_ribbon_residual_patches(
            target_mask,
            rects,
            image_size,
            target_miss_ratio=target_miss_ratio,
            minimum_component_area=int(settings.ribbon_residual_min_area_px),
            maximum_total_rectangles=max(base_count,min(coverage_rescue_max,settings.hard_budget)),
        )
        candidates.append(
            {
                "rects": rescued_rects,
                "count": len(rescued_rects),
                "base_count": base_count,
                "residual_patch_count": int(residual_patch_count),
                "straightness_tolerance_px": float(tolerance),
                "coverage": coverage,
                "detector": detector_summary,
            }
        )

    if not candidates:
        raise NoFit("矩形带拟合没有生成任何有效矩形")

    def score(candidate: dict[str, Any]) -> tuple[float, ...]:
        count = int(candidate["count"])
        count_gap = abs(count - target) / max(target, 1)
        coverage = candidate["coverage"]
        miss_ratio = float(coverage["miss_ratio"])
        total_error = float(coverage["total_error_ratio"])
        meets_coverage = miss_ratio <= target_miss_ratio
        if meets_coverage:
            # 达到漏覆盖目标后，仍优先减少总覆盖误差，再考虑数量接近程度。
            return (0.0, total_error, count_gap)
        # 未达到覆盖目标时，覆盖完整度绝对优先于基元数量。
        return (1.0, miss_ratio, total_error, count_gap)

    hard_cap = settings.hard_budget
    usable=[item for item in candidates if item["count"]<=hard_cap]
    if not usable:
        smallest=min(candidate["count"] for candidate in candidates)
        raise NoFit(f"最小方案需 {smallest} 条矩形带，剩余预算 {hard_cap} 件，未删线")
    bounded_candidates = [
        item for item in usable if int(item["count"]) <= coverage_rescue_max
    ]
    selection_pool = bounded_candidates or usable
    selected = min(selection_pool, key=score)
    _progress(progress_callback, 90, "正在统计矩形带覆盖误差")
    summary = {
        "center_path_count": int(selected["detector"].get("accepted_line_count", 0)),
        "skeleton_pixel_count": int(skeleton.sum()),
        "requested_max_primitives": target,
        "allowed_soft_max": allowed_max,
        "coverage_rescue_max": coverage_rescue_max,
        "budget_slack_ratio": slack_ratio,
        "target_miss_ratio": target_miss_ratio,
        "rectangle_count": int(selected["count"]),
        "base_rectangle_count": int(selected["base_count"]),
        "residual_patch_count": int(selected["residual_patch_count"]),
        "base_straightness_tolerance_px": base_tolerance,
        "effective_straightness_tolerance_px": float(selected["straightness_tolerance_px"]),
        "width_scale": float(settings.ribbon_width_scale),
        "minimum_width_px": float(settings.ribbon_minimum_width_px),
        "joint_overlap_px": float(settings.ribbon_joint_overlap_px),
        "candidate_count": len(candidates),
        "bounded_candidate_count": len(bounded_candidates),
        "candidate_counts": [
            {
                "rectangle_count": int(item["count"]),
                "base_rectangle_count": int(item["base_count"]),
                "residual_patch_count": int(item["residual_patch_count"]),
                "straightness_tolerance_px": float(item["straightness_tolerance_px"]),
                "iou": float(item["coverage"]["iou"]),
                "miss_ratio": float(item["coverage"]["miss_ratio"]),
            }
            for item in candidates
        ],
        "coverage": selected["coverage"],
        "geometry_engine": "opencv_hough_lines_p",
        "residual_patch_engine": "opencv_min_area_rect",
        "detector": selected["detector"],
        "mesh_rule": "OpenCV HoughLinesP 检测中心线段，distanceTransform 估计线宽，minAreaRect 补齐漏覆盖区域；不是像素网格",
        "budget_rule": "先满足漏覆盖目标，再接近软数量预算；未满足时覆盖完整度绝对优先，并用局部旋转矩形补齐残余区域",
        "skeleton_summary": skeleton_summary,
    }
    _progress(progress_callback, 100, f"矩形带预算完成，选择 {len(selected['rects']):,} 个旋转矩形")
    return list(selected["rects"]), summary, skeleton


def _orientation_candidates(mask,budget):
    """对不规则连通区域试算单片。最终在工坊按实际旋转、缩放和像素中心验算。"""
    from fractions import Fraction
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask.astype(np.uint8),connectivity=8)
    candidates=[]
    if n-1>budget:
        return candidates
    for i,(left,top,width,height,count) in enumerate(stats[1:],1):
        # 已经是一片水平矩形时，交给横纵扫描合并。
        if count==width*height:continue
        y,x=np.nonzero(labels[top:top+height,left:left+width]==i)
        points=np.column_stack((x,y)).astype(np.float32)
        corners=cv2.boxPoints(cv2.minAreaRect(points))
        edges=np.diff(corners,axis=0)
        dx,dy=edges[np.argmax(np.sum(edges**2,axis=1))]
        if max(abs(dx),abs(dy))<.5:continue
        # 还原由两像素中心决定的有理斜率。沿正交方向在相邻两排采样点中间收边。
        if abs(dx)>=abs(dy):
            slope=Fraction(float(dy/dx)).limit_denominator(int(width))
            p,q=slope.denominator,slope.numerator
        else:
            slope=Fraction(float(dx/dy)).limit_denominator(int(height))
            p,q=slope.numerator,slope.denominator
        if not p or not q:continue
        norm=p*p+q*q
        along,across=p*x+q*y,p*y-q*x
        mid=float(across.max()+across.min())/2
        def position(d):
            return ((d*p-mid*q)/norm+float(left),(d*q+mid*p)/norm+float(top))
        rect=RibbonRect(position(float(along.min())-.5),position(float(along.max())+.5),
                        float(across.max()-across.min()+1)/math.sqrt(norm),i-1,int(count))
        candidates.append(asdict(rect))
    return candidates

def main():
    _load()
    msg=json.loads(sys.stdin.buffer.readline(32768))
    w,h=msg['size']
    if any(type(x) is not int or x<=0 for x in (w,h)) or w*h>4194304:
        raise ValueError('画幅超出工坊采样上限')
    raw=sys.stdin.buffer.read(w*h+1)
    if len(raw)!=w*h:raise ValueError('线稿掩码长度无效')
    mask=np.frombuffer(raw,np.uint8).reshape(h,w)>0
    cfg=SimpleNamespace(**msg['settings'])
    refine=msg.get('refine',False)
    try:
        rects,summary,_=fit_ribbon_rectangles_to_budget(mask,(w,h),cfg)
    except NoFit as exc:
        if not refine:raise
        rects=[]
        summary=dict(rectangle_count=0,center_path_count=None,skeleton_pixel_count=None,
                     geometry_engine='opencv_hough_lines_p',unavailable=str(exc))
    rotated=_orientation_candidates(mask,cfg.hard_budget) if refine else []
    summary.update(opencv_version=cv2.__version__,hard_budget=cfg.hard_budget,
        width_variation_tolerance=cfg.ribbon_width_variation_tolerance)
    return dict(rectangles=[asdict(r) for r in rects],summary=summary,rotated=rotated)


if __name__=='__main__':
    try:
        result=main()
    except ImportError as exc:
        result=dict(error='当前解释器缺少可用的 OpenCV 或 NumPy，固定宽度提线仍可使用。'+str(exc)[:200])
    except (ValueError,RuntimeError) as exc:
        result=dict(error=str(exc)[:500])
    print(json.dumps(result,ensure_ascii=True,allow_nan=False))
