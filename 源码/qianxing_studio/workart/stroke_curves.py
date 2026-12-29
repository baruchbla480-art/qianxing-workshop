"""移植自 MiliastraTools miliastra_core/sketch.py 与 UI/sketch_edge_protection.py。
GPL-3.0，原件和许可见 reference_library/MiliastraTools。稀疏图改用等价的逐邻点遍历，
光栅化在 Blender 的 NumPy 上完成。点坐标为采样图 XY，左上角是原点。
"""
from __future__ import annotations
import hashlib
import json
import math
from typing import Any, Sequence

import numpy as np
from .strokes import _build_skeleton_neighbors, _path_length_px, _ring, thinning, Pixel, Point2


def _connected_pixel_components(pixels, neighbors):
    # 以行列顺序给分量编号，与上游 CSR 中的顶点顺序一致。
    todo=set(pixels)
    parts=[]
    for start in sorted(pixels):
        if start not in todo:continue
        todo.remove(start)
        part={start}
        stack=[start]
        while stack:
            for neighbor in neighbors[stack.pop()]:
                if neighbor in todo:
                    todo.remove(neighbor)
                    stack.append(neighbor)
                    part.add(neighbor)
        parts.append(part)
    return parts


def _draw(output,a,b):
    # OpenCV LINE_8 从低 X 端起步，恰在中线时不提前转向。
    (x,y),(u,v)=sorted((a,b))
    dx,dy=u-x,abs(v-y)
    n=max(dx,dy)
    if not n:
        output[y,x]=1
        return
    offsets=np.arange(n+1,dtype=np.int64)
    cols=x+(offsets*dx+(n-1)//2)//n
    rows=y+(1 if v>=y else -1)*((offsets*dy+(n-1)//2)//n)
    output[rows,cols]=1


def _mark(output,curve):
    if curve:
        rows,cols=zip(*curve)
        output[rows,cols]=True
        for (y,x),(v,u) in zip(curve,curve[1:]):
            if abs(x-u)>1 or abs(y-v)>1:_draw(output,(x,y),(u,v))


def _ordered_component_path(
    component: set[Pixel],
    neighbors: dict[Pixel, list[Pixel]],
) -> list[Pixel]:
    local_neighbors = {
        pixel: [neighbor for neighbor in neighbors[pixel] if neighbor in component]
        for pixel in component
    }
    endpoints = sorted(pixel for pixel, items in local_neighbors.items() if len(items) <= 1)
    start = endpoints[0] if endpoints else min(component)
    path = [start]
    visited = {start}
    previous: Pixel | None = None
    current = start
    while True:
        candidates = [
            neighbor
            for neighbor in local_neighbors[current]
            if neighbor != previous
        ]
        if not candidates:
            break
        next_pixel = candidates[0]
        if next_pixel == start:
            path.append(start)
            break
        if next_pixel in visited:
            break
        visited.add(next_pixel)
        path.append(next_pixel)
        previous, current = current, next_pixel
    return path


def _sample_outgoing_direction(
    path: Sequence[Pixel],
    side: int,
    sample_distance_px: float = 8.0,
) -> np.ndarray:
    oriented = list(path if side == 0 else reversed(path))
    start = oriented[0]
    selected = oriented[-1]
    traveled = 0.0
    for a, b in zip(oriented, oriented[1:]):
        traveled += math.hypot(float(b[1] - a[1]), float(b[0] - a[0]))
        selected = b
        if traveled >= sample_distance_px:
            break
    vector = np.asarray(
        [float(selected[1] - start[1]), float(selected[0] - start[0])],
        dtype=np.float64,
    )
    norm = float(np.linalg.norm(vector))
    if norm <= 1e-12:
        return np.asarray([1.0, 0.0], dtype=np.float64)
    return vector / norm


def trace_smooth_logical_curves(
    skeleton: np.ndarray,
) -> tuple[list[list[Pixel]], dict[str, int | str]]:
    """叉点只续接方向变化最平滑的一对分支，其余分支独立计为曲线。"""
    neighbors = _build_skeleton_neighbors(skeleton)
    if not neighbors:
        return [], {
            "junction_cluster_count": 0,
            "atomic_curve_count": 0,
            "smooth_pair_count": 0,
            "logical_curve_count": 0,
            "topology_component_engine": "pixel_adjacency",
        }

    junction_pixels = {
        pixel for pixel, items in neighbors.items() if len(items) > 2
    }
    junction_components = _connected_pixel_components(junction_pixels, neighbors)
    junction_by_pixel: dict[Pixel, int] = {}
    junction_representatives: dict[int, Pixel] = {}
    for junction_id, component in enumerate(junction_components):
        for pixel in component:
            junction_by_pixel[pixel] = junction_id
        mean_row = sum(pixel[0] for pixel in component) / len(component)
        mean_col = sum(pixel[1] for pixel in component) / len(component)
        junction_representatives[junction_id] = min(
            component,
            key=lambda pixel: (
                (pixel[0] - mean_row) ** 2 + (pixel[1] - mean_col) ** 2,
                pixel,
            ),
        )

    residual_pixels = set(neighbors) - junction_pixels
    residual_components = _connected_pixel_components(residual_pixels, neighbors)
    atomic_paths: list[list[Pixel]] = []
    endpoint_nodes: list[tuple[int | None, int | None]] = []
    for component in residual_components:
        path = _ordered_component_path(component, neighbors)
        if not path:
            continue
        if path[0] == path[-1]:
            atomic_paths.append(path)
            endpoint_nodes.append((None, None))
            continue
        nodes: list[int | None] = []
        for endpoint in (path[0], path[-1]):
            adjacent = sorted(
                {
                    junction_by_pixel[neighbor]
                    for neighbor in neighbors[endpoint]
                    if neighbor in junction_by_pixel
                }
            )
            nodes.append(adjacent[0] if adjacent else None)
        atomic_paths.append(path)
        endpoint_nodes.append((nodes[0], nodes[1]))

    incident: dict[int, list[tuple[int, int]]] = {}
    for curve_index, nodes in enumerate(endpoint_nodes):
        for side, junction_id in enumerate(nodes):
            if junction_id is not None:
                incident.setdefault(junction_id, []).append((curve_index, side))

    pairings: dict[tuple[int, int], tuple[int, int]] = {}
    for tokens in incident.values():
        if len(tokens) < 2:
            continue
        best_pair: tuple[tuple[int, int], tuple[int, int]] | None = None
        best_dot = float("inf")
        for index, token_a in enumerate(tokens):
            direction_a = _sample_outgoing_direction(
                atomic_paths[token_a[0]],
                token_a[1],
            )
            for token_b in tokens[index + 1:]:
                if token_a[0] == token_b[0]:
                    continue
                direction_b = _sample_outgoing_direction(
                    atomic_paths[token_b[0]],
                    token_b[1],
                )
                dot = float(np.dot(direction_a, direction_b))
                if dot < best_dot:
                    best_dot = dot
                    best_pair = (token_a, token_b)
        if best_pair is not None:
            token_a, token_b = best_pair
            pairings[token_a] = token_b
            pairings[token_b] = token_a

    logical_curves: list[list[Pixel]] = []
    used_curves: set[int] = set()

    def walk(start_token: tuple[int, int]) -> list[Pixel]:
        result: list[Pixel] = []
        current_token = start_token
        while current_token[0] not in used_curves:
            curve_index, entry_side = current_token
            used_curves.add(curve_index)
            path = (
                atomic_paths[curve_index]
                if entry_side == 0
                else list(reversed(atomic_paths[curve_index]))
            )
            entry_node = endpoint_nodes[curve_index][entry_side]
            exit_side = 1 - entry_side
            exit_node = endpoint_nodes[curve_index][exit_side]
            if entry_node is not None:
                representative = junction_representatives[entry_node]
                if not result or result[-1] != representative:
                    result.append(representative)
            if result and path and result[-1] == path[0]:
                result.extend(path[1:])
            else:
                result.extend(path)
            if exit_node is not None:
                representative = junction_representatives[exit_node]
                if not result or result[-1] != representative:
                    result.append(representative)
            next_token = pairings.get((curve_index, exit_side))
            if next_token is None:
                break
            current_token = next_token
        return result

    unpaired_tokens = [
        (curve_index, side)
        for curve_index, nodes in enumerate(endpoint_nodes)
        for side, junction_id in enumerate(nodes)
        if junction_id is None or (curve_index, side) not in pairings
    ]
    for token in unpaired_tokens:
        if token[0] in used_curves:
            continue
        logical_curve = walk(token)
        if logical_curve:
            logical_curves.append(logical_curve)
    for curve_index in range(len(atomic_paths)):
        if curve_index in used_curves:
            continue
        logical_curve = walk((curve_index, 0))
        if logical_curve:
            logical_curves.append(logical_curve)

    return logical_curves, {
        "junction_cluster_count": len(junction_components),
        "atomic_curve_count": len(atomic_paths),
        "smooth_pair_count": len(pairings) // 2,
        "logical_curve_count": len(logical_curves),
        "topology_component_engine": "pixel_adjacency",
    }


def exclude_short_logical_curves(
    skeleton: np.ndarray,
    min_length_px: float,
    protected_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """按平滑续接后的整条曲线长度删除短曲线。"""
    threshold = max(0.0, float(min_length_px))
    curves, topology_summary = trace_smooth_logical_curves(skeleton)
    protected = (
        protected_mask.astype(bool)
        if protected_mask is not None
        else np.zeros_like(skeleton, dtype=bool)
    )
    if protected.shape != skeleton.shape:
        raise ValueError(
            f"保护线掩码尺寸与骨架不一致：protected={protected.shape}, skeleton={skeleton.shape}"
        )
    kept_curves: list[list[Pixel]] = []
    removed_count = 0
    removed_length = 0.0
    protected_curve_count = 0
    for curve in curves:
        length = _path_length_px(curve)
        curve_is_protected = any(protected[row, col] for row, col in curve)
        if curve_is_protected:
            protected_curve_count += 1
            kept_curves.append(curve)
        elif length + 1e-9 < threshold:
            removed_count += 1
            removed_length += length
        else:
            kept_curves.append(curve)

    output = np.zeros_like(skeleton, dtype=np.uint8)
    for curve in kept_curves:
        _mark(output,curve)
    return output.astype(bool), {
        **topology_summary,
        "exclude_curve_length_px": threshold,
        "excluded_curve_count": removed_count,
        "excluded_curve_total_length_px": float(removed_length),
        "remaining_curve_count": len(kept_curves),
        "protected_curve_count": protected_curve_count,
    }

def normalize_pixel_path(
    path: Sequence[Pixel],
    image_size: tuple[int, int],
) -> list[Point2]:
    """把骨架像素路径转换为 0..1 坐标，便于跨分支缩放映射。"""
    width, height = image_size
    denominator_x = max(1, int(width) - 1)
    denominator_y = max(1, int(height) - 1)
    return [
        (
            max(0.0, min(1.0, float(col) / denominator_x)),
            max(0.0, min(1.0, float(row) / denominator_y)),
        )
        for row, col in path
    ]


def rasterize_normalized_paths(
    paths: Sequence[Sequence[Point2]],
    image_size: tuple[int, int],
) -> np.ndarray:
    """把分支中保存的归一化保护曲线映射回当前主画布。"""
    width, height = map(int, image_size)
    output = np.zeros((max(1, height), max(1, width)), dtype=np.uint8)
    scale_x = max(0, width - 1)
    scale_y = max(0, height - 1)
    for path in paths:
        points = [
            (
                int(round(max(0.0, min(1.0, float(x))) * scale_x)),
                int(round(max(0.0, min(1.0, float(y))) * scale_y)),
            )
            for x, y in path
        ]
        for start, end in zip(points, points[1:]):
            _draw(output,start,end)
        if len(points) == 1:
            output[points[0][1], points[0][0]] = 1
    return output.astype(bool)


def nearest_logical_curve(
    skeleton: np.ndarray,
    point_xy: Point2,
    *,
    max_distance_px: float = 12.0,
    curves: Sequence[Sequence[Pixel]] | None = None,
) -> tuple[list[Pixel] | None, float]:
    """返回点击点附近最近的平滑续接逻辑曲线。"""
    logical_curves = (
        [list(curve) for curve in curves]
        if curves is not None
        else trace_smooth_logical_curves(skeleton.astype(bool))[0]
    )
    if not logical_curves:
        return None, float("inf")
    point = np.asarray([float(point_xy[0]), float(point_xy[1])], dtype=np.float64)
    best_curve: list[Pixel] | None = None
    best_distance = float("inf")
    for curve in logical_curves:
        if not curve:
            continue
        points = np.asarray(
            [(float(col), float(row)) for row, col in curve],
            dtype=np.float64,
        )
        distance = float(np.sqrt(np.min(np.sum((points - point) ** 2, axis=1))))
        if distance < best_distance:
            best_curve = curve
            best_distance = distance
    if best_distance > max(0.0, float(max_distance_px)):
        return None, best_distance
    return best_curve, best_distance

def _overlapped_original_curve_mask(
    original_mask: np.ndarray,
    protected_mask: np.ndarray,
) -> tuple[np.ndarray, int]:
    """找出与保护线实质重叠的原有逻辑曲线，并返回其完整掩码。"""
    original = original_mask.astype(bool)
    protected = protected_mask.astype(bool)
    output = np.zeros_like(original, dtype=np.uint8)
    if not original.any() or not protected.any():
        return output.astype(bool), 0

    nearby_protected = np.logical_or.reduce([protected]+_ring(protected))
    if not np.any(original & nearby_protected):
        return output.astype(bool), 0

    curves, _ = trace_smooth_logical_curves(original)
    removed_count = 0
    for curve in curves:
        if not curve:
            continue
        exact_hits = [bool(protected[row, col]) for row, col in curve]
        nearby_hits = [bool(nearby_protected[row, col]) for row, col in curve]
        longest_nearby_run = 0
        current_run = 0
        for is_nearby in nearby_hits:
            current_run = current_run + 1 if is_nearby else 0
            longest_nearby_run = max(longest_nearby_run, current_run)

        # 两个精确重合像素，或至少四个连续邻近像素才算“重叠”。
        # 这样不会因为两条曲线只在叉点/交点接触一次就误删整条原线。
        if sum(exact_hits) < 2 and longest_nearby_run < 4:
            continue
        removed_count += 1
        _mark(output,curve)
    return output.astype(bool), removed_count

def curve_identifier(points):
    encoded=json.dumps([[round(float(x),6),round(float(y),6)] for x,y in points],
                       separators=(',',':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()[:20]


def _remove_specks(mask,minimum,protected):
    if minimum<=1:return mask,0
    # 扫过同一行内的连续段，保留 8 连通的组件和明确保护过的孤点。
    labels=np.zeros(mask.shape,np.int32)
    roots=[0]
    def root(i):
        while roots[i]!=i:
            roots[i]=roots[roots[i]]
            i=roots[i]
        return i
    for y,row in enumerate(mask):
        for first,end in np.flatnonzero(np.diff(np.r_[False,row,False])).reshape(-1,2):
            prior=labels[y-1,max(0,first-1):end+1] if y else ()
            found={root(int(i)) for i in prior if i}
            if not found:
                group=len(roots)
                roots.append(group)
            else:
                group=min(found)
                for v in found:roots[v]=group
            labels[y,first:end]=group
    labels=np.array([root(i) for i in range(len(roots))],np.int32)[labels]
    size=np.bincount(labels.ravel())
    keep=size>=minimum
    keep[labels[protected]]=True
    keep[0]=False
    return keep[labels],int(np.count_nonzero((~keep[1:])&(size[1:]>0)))


def _choose(thin,o,curves):
    height,width=thin.shape
    chosen={}
    picks=[]
    radius=float(o.get('curve_radius',12.))
    if 'curve_radius' in o and not (o.get('protect_curves') or o.get('exclude_curves')):
        raise ValueError('曲线选择半径需要配合保护点或排除点')
    for label in ('protect_curves','exclude_curves'):
        for point in o.get(label,()):
            if not (0<=point[0]<width and 0<=point[1]<height):raise ValueError('选线坐标超出采样图')
            curve,distance=nearest_logical_curve(thin,point,max_distance_px=radius,curves=curves)
            if not curve:raise ValueError(f'{point} 在 {radius:g} 像素内找不到可选曲线')
            path=normalize_pixel_path(curve,(width,height))
            key=curve_identifier(path)
            if key in chosen:
                if chosen[key]!=label:raise ValueError('同一条曲线不能同时选择保护和删除')
                continue
            chosen[key]=label
            picks.append(dict(id=key,point=list(point),distance_px=distance,action=label,
                              length_px=_path_length_px(curve),points=path))
    return chosen,picks


def _remove_branch_width(mask,thin,clear):
    # 在原笔画内同时从保留和待排除的中心线向外长。等距交界归保留线，
    # 不向相邻的不连通色块扩张。避免只删粗线正中一列而留下两条边线。
    keep=thin&~clear
    cut=thin&clear
    if not cut.any():return mask
    out=mask.copy()
    out[cut]=False
    free=mask&~thin
    while cut.any() and free.any():
        keep=np.logical_or.reduce(_ring(keep))&free
        cut=np.logical_or.reduce(_ring(cut))&free&~keep
        out[cut]=False
        free&=~(keep|cut)
    return out


def prepare(mask,protected,o):
    h,w=mask.shape
    protected=protected.copy()
    blocked=np.zeros_like(mask)
    for x,y,x2,y2 in o.get('exclude',()):
        if not (0<=x<x2<=w and 0<=y<y2<=h):raise ValueError('排除框超出采样图')
        blocked[y:y2,x:x2]=True
    direct=rasterize_normalized_paths(o.get('protect_paths',()),(w,h))
    erased=rasterize_normalized_paths(o.get('exclude_paths',()),(w,h))
    blocked|=erased
    if (blocked&(direct|(mask&protected))).any():raise ValueError('排除区域与保护笔画冲突')
    stats=dict(excluded_pixels=int((mask&blocked).sum()),protected_line_pixels=int(direct.sum()))
    mask=mask&~blocked
    if o.get('protect_curves') or o.get('exclude_curves') or 'curve_radius' in o:
        thin=thinning(mask)
        curves,summary=trace_smooth_logical_curves(thin)
        choice,picks=_choose(thin,o,curves)
        stats.update(summary,selected_curves=picks)
        keep=np.zeros_like(mask)
        remove=keep.copy()
        for curve in curves:
            go=choice.get(curve_identifier(normalize_pixel_path(curve,(w,h))))
            if go=='protect_curves':_mark(protected,curve)
            _mark(remove if go=='exclude_curves' else keep,curve)
        clear=remove&~keep
        if (clear&(protected|direct)).any():raise ValueError('排除曲线与保护笔画冲突')
        if clear.any():
            new=_remove_branch_width(mask,thin,clear)
            deleted=mask&~new
            if (deleted&(protected|direct)).any():raise ValueError('排除曲线将覆盖保护区')
            stats['excluded_curve_pixels']=int(deleted.sum())
            blocked|=deleted
            mask=new
    if direct.any():
        thin=thinning(mask)
        replaced,count=_overlapped_original_curve_mask(thin,direct)
        mask=_remove_branch_width(mask,thin,replaced)|direct
        protected|=direct
        stats.update(protected_overlap_replaced_curve_count=count,
                     protected_overlap_removed_pixels=int(replaced.sum()))
    mask,n=_remove_specks(mask,o.get('component_min_pixels',1),protected)
    stats['removed_small_components']=n
    threshold=o.get('curve_min_length',0.)
    if threshold>0:
        thin=thinning(mask)
        mask,report=exclude_short_logical_curves(thin,threshold,protected)
        mask|=direct
        stats.update(report,short_curve_cleanup_applied=True)
        if not mask.any():raise ValueError('曲线长度清理后为空，请调低整条曲线的最短长度')
    if not mask.any():raise ValueError('排除后没有可用线条，请核对笔画或排除范围')
    return mask,protected,blocked,stats
