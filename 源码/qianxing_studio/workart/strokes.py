"""MiliastraTools miliastra_core/sketch.py 的中心线跟踪、环线、保护区和预算搜索。
GPL-3.0。原程序及许可见 reference_library/MiliastraTools。用 NumPy 实现细化与折线简化，
取消超额时直接删线的处理，超出预算上报。原稿、材质和导出走工坊。另含 raster/background.py 的边缘连通去底。
"""
from __future__ import annotations
from typing import Callable, Sequence, Any
import math
import numpy as np
ProgressCallback=Callable[[int,str],None]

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


Pixel = tuple[int, int]
Point2 = tuple[float, float]
Segment2 = tuple[Point2, Point2]
_NEIGHBOR_OFFSETS = (
    (-1, -1), (-1, 0), (-1, 1),
    (0, -1),           (0, 1),
    (1, -1),  (1, 0),  (1, 1),
)


def _edge_key(a: Pixel, b: Pixel) -> tuple[Pixel, Pixel]:
    return (a, b) if a <= b else (b, a)


def _build_skeleton_neighbors(skeleton: np.ndarray) -> dict[Pixel, list[Pixel]]:
    rows, cols = np.nonzero(skeleton)
    pixels: set[Pixel] = set(zip(rows.tolist(), cols.tolist()))
    neighbors: dict[Pixel, list[Pixel]] = {}
    for row, col in sorted(pixels):
        item: list[Pixel] = []
        for dr, dc in _NEIGHBOR_OFFSETS:
            candidate = (row + dr, col + dc)
            if candidate not in pixels:
                continue
            # 对角邻接若已有正交通路则跳过，避免 2x2 像素块形成大量伪三角支路。
            if dr != 0 and dc != 0:
                if (row + dr, col) in pixels or (row, col + dc) in pixels:
                    continue
            item.append(candidate)
        neighbors[(row, col)] = item
    return neighbors


def trace_skeleton_paths(
    skeleton: np.ndarray,
    progress_callback: ProgressCallback | None = None,
) -> list[list[Pixel]]:
    _progress(progress_callback, 0, "正在读取骨架像素")
    neighbors = _build_skeleton_neighbors(skeleton)
    if not neighbors:
        return []

    sorted_pixels = sorted(neighbors)
    total_pixels = len(sorted_pixels)
    update_stride = max(1, total_pixels // 100)
    for pixel_index, _ in enumerate(sorted_pixels):
        if pixel_index % update_stride == 0:
            _progress(
                progress_callback,
                round(45 * pixel_index / max(total_pixels, 1)),
                f"正在建立像素邻接图：{pixel_index:,}/{total_pixels:,}",
            )

    nodes = {pixel for pixel, items in neighbors.items() if len(items) != 2}
    visited_edges: set[tuple[Pixel, Pixel]] = set()
    paths: list[list[Pixel]] = []

    def trace(start: Pixel, nxt: Pixel) -> list[Pixel]:
        path = [start, nxt]
        visited_edges.add(_edge_key(start, nxt))
        previous, current = start, nxt
        while current not in nodes:
            candidates = [p for p in neighbors[current] if p != previous]
            if not candidates:
                break
            next_pixel = candidates[0]
            key = _edge_key(current, next_pixel)
            if key in visited_edges:
                break
            visited_edges.add(key)
            path.append(next_pixel)
            previous, current = current, next_pixel
        return path

    sorted_nodes = sorted(nodes)
    total_nodes = len(sorted_nodes)
    node_stride = max(1, total_nodes // 100) if total_nodes else 1
    for node_index, node in enumerate(sorted_nodes):
        if node_index % node_stride == 0:
            _progress(
                progress_callback,
                45 + round(30 * node_index / max(total_nodes, 1)),
                f"正在追踪分叉曲线：{node_index:,}/{total_nodes:,}",
            )
        if not neighbors[node]:
            continue
        for neighbor in neighbors[node]:
            key = _edge_key(node, neighbor)
            if key in visited_edges:
                continue
            path = trace(node, neighbor)
            if len(path) >= 2:
                paths.append(path)

    for start_index, start in enumerate(sorted_pixels):
        if start_index % update_stride == 0:
            _progress(
                progress_callback,
                75 + round(24 * start_index / max(total_pixels, 1)),
                f"正在追踪闭合曲线：{start_index:,}/{total_pixels:,}",
            )
        for neighbor in neighbors[start]:
            key = _edge_key(start, neighbor)
            if key in visited_edges:
                continue
            path = [start, neighbor]
            visited_edges.add(key)
            previous, current = start, neighbor
            while True:
                candidates = [p for p in neighbors[current] if p != previous]
                if not candidates:
                    break
                next_pixel = candidates[0]
                next_key = _edge_key(current, next_pixel)
                if next_key in visited_edges:
                    if next_pixel == start and path[-1] != start:
                        path.append(start)
                    break
                visited_edges.add(next_key)
                path.append(next_pixel)
                previous, current = current, next_pixel
            if len(path) >= 2:
                paths.append(path)
    _progress(progress_callback, 100, f"拓扑曲线追踪完成，共 {len(paths):,} 条")
    return paths


def _simplify_open_points(points,epsilon):
    """Douglas–Peucker 最远点递归改用栈。距离取到有限线段，避免回头弯被消掉。"""
    pts=np.asarray(points,dtype=float)
    if len(points)<3:return list(points)
    keep={0,len(points)-1}
    stack=[(0,len(points)-1)]
    while stack:
        i,j=stack.pop()
        if j<=i+1:continue
        axis=pts[j]-pts[i]
        diff=pts[i+1:j]-pts[i]
        scale=np.clip(diff@axis/max(1.e-20,axis@axis),0,1)
        e=np.linalg.norm(diff-scale[:,None]*axis,axis=1)
        k=int(e.argmax())
        if e[k]<=max(epsilon,1.e-9):continue
        p=i+1+k
        keep.add(p)
        stack.extend(((i,p),(p,j)))
    return [points[i] for i in sorted(keep)]

def _cycle_slice(points: Sequence[Point2], start: int, end: int) -> list[Point2]:
    result = [points[start]]
    index = start
    while index != end:
        index = (index + 1) % len(points)
        result.append(points[index])
    return result


def simplify_path(path: Sequence[Pixel], epsilon: float) -> list[Point2]:
    points: list[Point2] = [(float(col), float(row)) for row, col in path]
    if len(points) <= 2:
        return points
    closed = points[0] == points[-1]
    if not closed:
        return _simplify_open_points(points, epsilon)

    cycle = points[:-1]
    if len(cycle) <= 3:
        return cycle + [cycle[0]]
    array = np.asarray(cycle, dtype=np.float64)
    first = int(np.argmax(np.sum((array - array[0]) ** 2, axis=1)))
    second = int(np.argmax(np.sum((array - array[first]) ** 2, axis=1)))
    arc_a = _cycle_slice(cycle, first, second)
    arc_b = _cycle_slice(cycle, second, first)
    simple_a = _simplify_open_points(arc_a, epsilon)
    simple_b = _simplify_open_points(arc_b, epsilon)
    merged = simple_a[:-1] + simple_b[:-1]
    # 两点往返的折线会吞掉整个孔。封闭轮廓至少留下三个不同顶点。
    if len(merged)<3:
        cross=np.abs((array[:,0]-array[first,0])*(array[second,1]-array[first,1])-
                     (array[:,1]-array[first,1])*(array[second,0]-array[first,0]))
        third=int(np.argmax(cross))
        if cross[third]>0:merged=[cycle[i] for i in sorted((first,second,third))]
    if merged and merged[0] != merged[-1]:
        merged.append(merged[0])
    return merged


def _path_length_px(path: Sequence[Pixel]) -> float:
    return float(
        sum(
            math.hypot(float(b[1] - a[1]), float(b[0] - a[0]))
            for a, b in zip(path, path[1:])
        )
    )


def prefilter_short_paths(
    paths: Sequence[Sequence[Pixel]],
    min_length_px: float,
    protected_mask: np.ndarray | None = None,
) -> tuple[list[Sequence[Pixel]], dict[str, float | int]]:
    """在拟合预算搜索前，按完整路径长度排除过短线段。"""
    threshold = max(0.0, float(min_length_px))
    protected = protected_mask.astype(bool) if protected_mask is not None else None
    kept: list[Sequence[Pixel]] = []
    removed_count = 0
    removed_total_length = 0.0
    protected_path_count = 0
    for path in paths:
        path_length = _path_length_px(path)
        path_is_protected = bool(
            protected is not None
            and any(
                0 <= row < protected.shape[0]
                and 0 <= col < protected.shape[1]
                and protected[row, col]
                for row, col in path
            )
        )
        if path_is_protected:
            protected_path_count += 1
            kept.append(path)
        elif path_length + 1e-9 < threshold:
            removed_count += 1
            removed_total_length += path_length
        else:
            kept.append(path)
    return kept, {
        "exclude_segment_length_px": threshold,
        "input_path_count": len(paths),
        "budget_path_count": len(kept),
        "excluded_short_segment_path_count": removed_count,
        "excluded_short_segment_total_length_px": float(removed_total_length),
        "protected_segment_path_count": protected_path_count,
    }


def _segments_from_simplified_paths(
    paths: Sequence[Sequence[Pixel]],
    epsilon: float,
    progress_callback: ProgressCallback | None = None,
) -> tuple[list[Segment2], list[list[Point2]]]:
    segments: list[Segment2] = []
    simplified_paths: list[list[Point2]] = []
    total_paths = len(paths)
    update_stride = max(1, total_paths // 100) if total_paths else 1
    for path_index, path in enumerate(paths):
        if path_index % update_stride == 0:
            _progress(
                progress_callback,
                round(100 * path_index / max(total_paths, 1)),
                f"正在简化曲线：{path_index:,}/{total_paths:,}",
            )
        simplified = simplify_path(path, epsilon)
        if len(simplified) < 2:
            continue
        simplified_paths.append(simplified)
        for a, b in zip(simplified, simplified[1:]):
            segments.append((a, b))
    _progress(progress_callback, 100, f"曲线简化完成，得到 {len(segments):,} 条候选线段")
    return segments, simplified_paths


def fit_paths_to_budget(
    paths: Sequence[Sequence[Pixel]],
    base_epsilon: float,
    min_length_px: float,
    max_primitives: int,
    slack_ratio: float,
    image_diagonal: float,
    progress_callback: ProgressCallback | None = None,
    *,
    protected_mask: np.ndarray | None = None,
) -> tuple[list[Segment2], dict[str, Any]]:
    target = max(1, int(max_primitives))
    allowed_max = max(target, int(math.ceil(target * (1.0 + max(0.0, float(slack_ratio))))))
    base_epsilon = max(0.0, float(base_epsilon))
    budget_paths, segment_filter_summary = prefilter_short_paths(
        paths,
        min_length_px,
        protected_mask=protected_mask,
    )

    cache: dict[float, list[Segment2]] = {}

    evaluation_index = 0
    maximum_evaluations = 20

    def evaluate(epsilon: float) -> list[Segment2]:
        nonlocal evaluation_index
        key = round(float(epsilon), 6)
        if key not in cache:
            current_index = evaluation_index
            evaluation_index += 1
            start = round(current_index * 92 / maximum_evaluations)
            end = round((current_index + 1) * 92 / maximum_evaluations)
            cache[key] = _segments_from_simplified_paths(
                budget_paths,
                key,
                progress_callback=_subprogress(
                    progress_callback,
                    start,
                    end,
                    f"预算搜索 {current_index + 1}/{maximum_evaluations}，误差 {epsilon:.3f}px：",
                ),
            )[0]
            _progress(
                progress_callback,
                end,
                f"预算搜索 {current_index + 1}/{maximum_evaluations}：得到 {len(cache[key]):,} 条线段",
            )
        return cache[key]

    _progress(progress_callback, 0, f"开始基元预算搜索，目标约 {target:,} 个")
    candidates: list[tuple[float, list[Segment2]]] = [(base_epsilon, evaluate(base_epsilon))]
    if len(candidates[0][1]) > allowed_max:
        low = base_epsilon
        high = max(base_epsilon + 1.0, image_diagonal * 0.5)
        candidates.append((high, evaluate(high)))
        for _ in range(18):
            mid = (low + high) * 0.5
            result = evaluate(mid)
            candidates.append((mid, result))
            if len(result) > target:
                low = mid
            else:
                high = mid

    def objective(item: tuple[float, list[Segment2]]) -> tuple[float, float, float]:
        epsilon, segments = item
        count = len(segments)
        overflow = max(0, count - allowed_max)
        return (overflow * 1000.0 + abs(count - target), abs(count - target), epsilon)

    _progress(progress_callback, 94, "正在选择最接近目标数量的候选结果")
    best_epsilon, best_segments = min(candidates, key=objective)
    pruned = 0
    if len(best_segments) > allowed_max:
        raise ValueError(f"骨架至少需要 {len(best_segments)} 条，目标 {allowed_max} 条，未删线。可增加预算或调整提线条件。")
    _progress(progress_callback, 100, f"预算拟合完成，最终 {len(best_segments):,} 条线段")
    return best_segments, {
        "requested_max_primitives": target,
        "allowed_soft_max": allowed_max,
        "base_simplify_tolerance_px": base_epsilon,
        "effective_simplify_tolerance_px": float(best_epsilon),
        "primitive_count": len(best_segments),
        "budget_slack_ratio": float(slack_ratio),
        **segment_filter_summary,
        "budget_overflow_pruned_segments": int(pruned),
        "soft_pruned_short_segments": int(pruned),
        "budget_rule": "先按拟合线段路径长度过滤，再自适应提高曲线误差阈值以接近目标数量；仍超限时拒绝，保留原图",
    }




def _ring(mask):
    a=np.pad(mask,1)
    return [a[:-2,1:-1],a[:-2,2:],a[1:-1,2:],a[2:,2:],
            a[2:,1:-1],a[2:,:-2],a[1:-1,:-2],a[:-2,:-2]]

def thinning(mask):
    # Zhang–Suen 两个分步均从旧邻域同时移除可删像素。外围加零，以处理靠纸边的线。
    state=mask.copy()
    while True:
        changed=False
        for step in (0,1):
            ring=_ring(state)
            n=sum(ring)
            crossings=sum((~a)&b for a,b in zip(ring,ring[1:]+ring[:1]))
            t,r,b,l=ring[::2]
            protected=(t&r&b)|(r&b&l) if not step else (t&r&l)|(t&b&l)
            remove=state & (n>=2)&(n<=6)&(crossings==1)&~protected
            # 独立的 2×2 实点在标准同步细化第一步可能整块消失。保留其左上角作为中心线点。
            if remove.any():
                lost=remove&~np.logical_or.reduce(_ring(state&~remove))
                if lost.any():
                    keep=lost.copy()
                    keep[1:]&=~lost[:-1]
                    keep[:,1:]&=~lost[:,:-1]
                    remove&=~keep
            if remove.any():
                state[remove]=False
                changed=True
        if not changed:return state

def _filter(image,kernel):
    pad=len(kernel)//2
    padded=np.pad(image,pad,mode='reflect')
    out=np.zeros(image.shape,dtype=float)
    for r,row in enumerate(kernel):
        for c,value in enumerate(row):
            if value:out+=value*padded[r:r+len(image),c:c+image.shape[1]]
    return out

def _legacy_edges(mono,operator,low,high,blur):
    if blur>1:
        axis=np.arange(blur)-(blur-1)/2
        k=np.exp(-.5*(axis/(.3*((blur-1)*.5-1)+.8))**2)
        kernel=np.outer(k,k)
        mono=_filter(mono,kernel/kernel.sum())
    kernels={'Prewitt':(1,1,1),'Scharr':(3,10,3),'Sobel':(1,2,1),'Canny':(1,2,1)}
    if operator=='Laplacian':
        strength=np.abs(_filter(mono,[[0,1,0],[1,-4,1],[0,1,0]]))
    else:
        if operator not in kernels:raise ValueError('未知提线算子')
        k=np.outer(kernels[operator],[-1,0,1])
        x,y=_filter(mono,k),_filter(mono,k.T)
        strength=np.hypot(x,y)
    if not strength.max():return np.zeros_like(mono,bool)
    strength*=255/strength.max()
    if operator!='Canny':return strength>=high
    direction=np.floor(np.degrees(np.arctan2(y,x))/45+.5).astype(int)%4
    neighbors=_ring(strength)
    maxima=np.zeros_like(mono,bool)
    for d,(a,b) in enumerate(((2,6),(3,7),(4,0),(5,1))):
        maxima|=(direction==d)&(strength>neighbors[a])&(strength>=neighbors[b])
    strong=maxima&(strength>=high)
    weak=maxima&(strength>=low)
    from collections import deque
    queue=deque(zip(*np.nonzero(strong)))
    h,w=strong.shape
    while queue:
        y,x=queue.popleft()
        for dy,dx in _NEIGHBOR_OFFSETS:
            i,j=y+dy,x+dx
            if 0<=i<h and 0<=j<w and weak[i,j] and not strong[i,j]:
                strong[i,j]=True
                queue.append((i,j))
    return strong

def _otsu(mono):
    counts=np.bincount(mono.astype(np.uint8).ravel(),minlength=256)
    cumul=np.cumsum(counts)
    centers=np.cumsum(counts*np.arange(256))
    divisor=cumul*(cumul[-1]-cumul)
    return int(np.argmax((centers[-1]*cumul.astype(float)-centers*cumul[-1])**2/np.maximum(divisor,1)))

from collections import deque


def is_background_pixel(pixel: tuple[int, int, int, int], rgb: tuple[int, int, int], tolerance: int) -> bool:
    return all(abs(int(pixel[i]) - int(rgb[i])) <= tolerance for i in range(3))


def edge_connected_background_mask(
    pixels: Any,
    width: int,
    height: int,
    background_rgb: tuple[int, int, int] | None,
    tolerance: int,
) -> list[bytearray]:
    mask = [bytearray(width) for _ in range(height)]
    if background_rgb is None or width <= 0 or height <= 0:
        return mask
    queue: deque[tuple[int, int]] = deque()

    def enqueue(x: int, y: int) -> None:
        if mask[y][x]:
            return
        if not is_background_pixel(pixels[x, y], background_rgb, tolerance):
            return
        mask[y][x] = 1
        queue.append((x, y))

    for x in range(width):
        enqueue(x, 0)
        enqueue(x, height - 1)
    for y in range(height):
        enqueue(0, y)
        enqueue(width - 1, y)

    while queue:
        x, y = queue.popleft()
        if x > 0:
            enqueue(x - 1, y)
        if x + 1 < width:
            enqueue(x + 1, y)
        if y > 0:
            enqueue(x, y - 1)
        if y + 1 < height:
            enqueue(x, y + 1)
    return mask


def _opencv(script,request,pixels):
    """只启动随包固定的本地助手。外部参数没有可执行文件、脚本路径或工作目录入口。"""
    import json,os,subprocess
    from pathlib import Path
    if script not in ('stroke_edges.py','stroke_ribbon.py','raster.py'):raise ValueError('未知的图像计算助手')
    edge=script=='stroke_edges.py'
    label='边缘检测' if edge else '矩形带'
    advice=("。可由作者设置 QIANXING_OPENCV_PYTHON，或明确选择 edge_engine=legacy。旧算法会归一化微弱梯度，结果与 OpenCV 不同"
            if edge else '。可由作者设置 QIANXING_OPENCV_PYTHON，固定宽度提线仍可使用')
    # 不在搜索路径、当前目录或稿件目录寻找解释器。原件离线核对也可使用固定本机路径。
    configured=os.environ.get('QIANXING_OPENCV_PYTHON')
    if script=='raster.py':
        label='像素栅格'
        advice='。请由作者把 QIANXING_RASTER_PYTHON 指到已装 Pillow、NumPy 的本机 Python'
        configured=os.environ.get('QIANXING_RASTER_PYTHON') or configured
    path=Path(configured or r'E:\AI\开发环境\Python\python.exe')
    if not path.is_absolute() or path.anchor.startswith('\\\\'):
        raise ValueError(label+'的解释器必须为本机绝对路径'+advice)
    exe=path.resolve()
    if configured or 'QIANXING_ROOT' in os.environ or 'QIANXING_WORK' in os.environ:
        from ..config import ROOT,WORK
        if any(exe.is_relative_to(p.resolve()) for p in (ROOT,WORK)):
              raise ValueError('缺少独立本机解释器，无法使用'+label+advice)
    if (exe.name.lower()!='python.exe' or exe.anchor.startswith('\\\\') or not exe.is_file()
        or exe.is_relative_to(Path(__file__).resolve().parents[1])):
        raise ValueError('缺少独立本机解释器，无法使用'+label+advice)
    runner=Path(__file__).resolve().with_name(script)
    env={k:v for k,v in os.environ.items() if k.upper() in
         ('SYSTEMROOT','WINDIR','TEMP','TMP','LOCALAPPDATA','USERPROFILE','APPDATA','HOME')}
    env.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',OPENCV_OPENCL_RUNTIME='disabled')
    header=json.dumps(request,allow_nan=False).encode('ascii')
    try:
        p=subprocess.run([str(exe),'-I','-B','-S','-X','utf8',str(runner)],cwd=runner.parent,env=env,
              input=header+b'\n'+pixels,capture_output=True,timeout=8 if edge and max(request['size'])<=8 else 180,
              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:raise ValueError(label+'计算超时，请分区或缩小采样图重试') from exc
    except OSError as exc:raise ValueError('无法启动本机'+label+advice) from exc
    if p.returncode:raise ValueError(label+'计算未完成 '+p.stderr.decode('utf8','replace')[-380:]+advice)
    return p.stdout


def _params(operator,raw,low,high,threshold):
    # miliastra_core/sketch_config.py 默认值。原工坊 high 也用于非 Canny 的响应截断。
    choices={'Canny':dict(low_threshold=50,high_threshold=150,aperture_size=3),
             'Sobel':dict(threshold=45,kernel_size=3),'Scharr':dict(threshold=55),
             'Prewitt':dict(threshold=45),'Laplacian':dict(threshold=35,kernel_size=3)}
    if operator not in choices:raise ValueError('未知提线算子')
    if not isinstance(raw,dict):raise ValueError('edge_params 请填写当前算子的参数表')
    params=choices[operator]
    wrong=set(raw)-set(params)
    if wrong:raise ValueError(operator+' 不支持参数 '+', '.join(sorted(wrong)))
    params.update(raw)
    def assign(key,*values):
        inputs=[x for x in (raw.get(key),*values) if x is not None]
        if not inputs:return
        if any(type(x)!=int or not 0<=x<=255 for x in inputs):raise ValueError(key+' 取 0 到 255 的整数')
        if any(x!=inputs[0] for x in inputs):raise ValueError(key+' 与另一处阈值设置冲突')
        params[key]=inputs[0]
    if operator=='Canny':
        if threshold is not None:raise ValueError('Canny 请分别指定 low 和 high 阈值')
        assign('low_threshold',low)
        assign('high_threshold',high)
        if params['low_threshold']>params['high_threshold']:raise ValueError('Canny 低阈值不得超过高阈值')
        if type(params['aperture_size'])!=int or params['aperture_size'] not in (3,5,7):
            raise ValueError('Canny 的 aperture_size 只可取 3、5、7')
    else:
        assign('threshold',threshold,high)
        if 'kernel_size' in params and (type(params['kernel_size'])!=int or params['kernel_size'] not in (1,3,5,7)):
            raise ValueError(operator+' 的 kernel_size 只可取 1、3、5、7')
    return params


def edges(mono,operator,low=None,high=None,blur=3,*,edge_engine='opencv',edge_params=None,
          threshold=None,opaque=None,report=None):
    """兼容原灰度数组调用。彩色图使用 OpenCV 的 RGB 转灰度和原件的高斯、算子、阈值顺序。"""
    import hashlib,json
    if type(blur)!=int or blur%2!=1 or not 1<=blur<=31:
        raise ValueError('模糊核取 1 到 31 的奇数')
    pixels=np.asarray(mono)
    h,w=pixels.shape[:2]
    if not 0<h*w<=4194304 or pixels.shape not in ((h,w,3),(h,w)):raise ValueError('提线图像尺寸不符')
    if opaque is None:opaque=np.ones((h,w),bool)
    if edge_engine=='legacy':
        if edge_params:raise ValueError('legacy 使用旧算法，请去掉 edge_params 或改用 opencv')
        low=40 if low is None else low
        high=100 if high is None else high
        if not 0<low<=high<=255 or blur>15:raise ValueError('旧提线阈值为 1 到 255，模糊核取 1 到 15 的奇数')
        gray=pixels if pixels.ndim==2 else pixels@[.299,.587,.114]
        mask=_legacy_edges(gray,operator,low,high,blur)&opaque
        stats=dict(engine='legacy',operator=operator,operator_params=dict(low=low,high=high),blur_kernel=blur,
                   raw_edge_pixels=int(mask.sum()),warning='旧工坊按全图最大值归一，低对比边缘和线条位置可能与 OpenCV 不同')
    elif edge_engine=='opencv':
        params=_params(operator,{} if edge_params is None else edge_params,low,high,threshold)
        rgba=np.empty((h,w,4),np.uint8)
        rgb=pixels if pixels.ndim==3 else pixels[...,None]
        rgba[:,:,:3]=rgb if rgb.dtype==np.uint8 else np.rint(rgb).clip(0,255).astype(np.uint8)
        rgba[:,:,3]=opaque
        request=dict(size=[w,h],operator=operator,params=params,blur=blur)
        data=_opencv('stroke_edges.py',request,rgba.tobytes())
        header,separator,bits=data.partition(b'\n')
        if not separator or len(bits)!=(w*h+7)//8:raise ValueError('OpenCV 返回的图幅不符，未生成线条')
        stats=json.loads(header)
        mask=np.unpackbits(np.frombuffer(bits,np.uint8),count=w*h).reshape(h,w).astype(bool)
        if (stats['operator']!=operator or stats['operator_params']!=params or stats['blur_kernel']!=blur
            or stats['raw_edge_pixels']!=int(mask.sum()) or (mask&~opaque).any()):
            raise ValueError('OpenCV 返回参数或掩码不符，未生成线条')
    else:raise ValueError('edge_engine 仅可选择 opencv 或 legacy')
    if report is not None:
        stats.update(raw_mask_sha256=hashlib.sha256(mask.astype(np.uint8).tobytes()).hexdigest(),size=[w,h])
        report['edge_detection']=stats
    return mask


def _ink(rgb,opaque,options,report=None):
    mode=options.get('ink','auto')
    if mode!='edge' and options.keys()&{'edge_params','edge_engine'}:
        raise ValueError('请先设 ink=edge 再指定边缘算子参数')
    if mode=='color':
        target=bytes.fromhex(options.get('pick','#000000')[1:])
        if len(target)!=3:raise ValueError('选线颜色需要 #RRGGBB')
        mask=np.max(np.abs(rgb.astype(float)-list(target)),axis=2)<=options.get('tolerance',16)
    elif mode=='edge':
        mask=edges(rgb,options.get('operator','Canny'),options.get('low'),options.get('high'),options.get('blur',3),
                   edge_engine=options.get('edge_engine','opencv'),edge_params=options.get('edge_params'),
                   threshold=options.get('threshold'),opaque=opaque,report=report)
        if report is not None and mask.any():
            from sys import modules
            if 'bpy' in modules:
                report['edge_detection']['picture']=_comparison(mask,mask)
    elif mode=='alpha':mask=opaque.copy()
    elif mode in ('auto','dark','light'):
        gray=rgb@[.299,.587,.114]
        threshold=options.get('threshold',_otsu(gray))
        mask=gray.astype(int)<=threshold
        if mode=='light' or mode=='auto' and (mask&opaque).sum()>opaque.sum()/2:mask=~mask
    else:raise ValueError('请选择提线方式')
    mask&=opaque
    for _ in range(options.get('close',0)):
        expanded=np.logical_or.reduce([mask]+_ring(mask))
        mask=np.logical_and.reduce([expanded]+_ring(expanded))&opaque
    return mask


def extract(rgb,opaque,options,protected,budget):
    mask,protected,blocked,report=_input(rgb,opaque,options,protected)
    thin=thinning(mask)
    skeleton=trace_skeleton_paths(thin)
    # 独点不在路径图里，单独保留为短标记。
    dots=[(x,y) for (y,x),neigh in _build_skeleton_neighbors(thin).items() if not neigh]
    if not skeleton and not dots:raise ValueError('没有提取到线条，请核对明暗、阈值或选定颜色')
    if len(dots)>budget:raise ValueError(f'仅独立点就有 {len(dots)} 个，预算为 {budget}')
    pinned=[path for path in skeleton if any(protected[r,c] for r,c in path)]
    rest=[path for path in skeleton if not any(protected[r,c] for r,c in path)]
    fixed=_segments_from_simplified_paths(pinned,0.)[0]
    left=budget-len(dots)-len(fixed)
    if left<0 or left==0 and rest:raise ValueError('预算不足以保留保护区内线条和独立点')
    segments,stats=fit_paths_to_budget(rest,options.get('epsilon',.55),options.get('min_length',0.),
                                      max(1,left),0.,math.hypot(*thin.shape))
    segments+=fixed+[((x,y),(x,y)) for x,y in dots]
    if not segments:raise ValueError('没有足够长的线条，请调低最短路径长度')
    stats.update(ink_pixels=int(mask.sum()),skeleton_pixels=int(thin.sum()),paths=len(skeleton),
                 dots=len(dots),protected_paths=len(pinned),total_segments=len(segments))
    stats.update(report)
    return segments,stats


def cutout(rgb,opaque,o):
    """四连通去底。与外缘不连通的同色区域、仅对角接触的孤岛保留。"""
    if 'background' not in o:
        if 'background_tolerance' in o:raise ValueError('先设置 background 背景颜色，再指定容差')
        return opaque,{}
    value=o['background']
    tolerance=o.get('background_tolerance',0)
    color=tuple(bytes.fromhex(value[1:]))
    if len(color)!=3 or not value.startswith('#') or type(tolerance) is not int or not 0<=tolerance<=255:
        raise ValueError('背景需要 #RRGGBB 及 0 到 255 的整数容差')
    h,w=opaque.shape
    # 原件接收 PIL 的 (x,y)，工坊数组为 (y,x)。
    remove=np.asarray(edge_connected_background_mask(rgb.swapaxes(0,1),w,h,color,tolerance),bool)
    return opaque&~remove,dict(background=value,background_tolerance=tolerance,
        background_pixels=int(remove.sum()),removed_visible_pixels=int((opaque&remove).sum()))


def _input(rgb,opaque,options,protected):
    report={}
    mask=_ink(rgb,opaque,options,report)
    if any(k in options for k in ('protect_curves','exclude_curves','curve_radius','protect_paths',
                                   'exclude_paths','curve_min_length','component_min_pixels','exclude')):
        from .stroke_curves import prepare
        mask,protected,blocked,selected=prepare(mask,protected,options)
        return mask,protected,blocked,dict(report,**selected)
    return mask,protected,np.zeros_like(mask),report


def _pixel_width_to_world_width(
    width_px_value: float,
    start: Point2,
    end: Point2,
    image_size: tuple[int, int],
    target_size: tuple[float, float],
) -> float:
    width_px, height_px = image_size
    target_width_m, target_height_m = target_size
    dx = float(end[0] - start[0])
    dy = float(end[1] - start[1])
    length = math.hypot(dx, dy)
    if length <= 1e-12:
        return max(1e-6, float(width_px_value) * target_width_m / max(width_px, 1))
    nx = -dy / length
    ny = dx / length
    meters_per_px_x = float(target_width_m) / max(width_px, 1)
    meters_per_px_z = float(target_height_m) / max(height_px, 1)
    return max(
        1e-6,
        float(width_px_value) * math.hypot(nx * meters_per_px_x, ny * meters_per_px_z),
    )

def _ribbons(mask,budget,cfg):
    import json
    if budget<1:raise ValueError('没有剩余预算生成矩形带')
    params=dict(max_primitives=min(500,budget),budget_slack_ratio=.12,
        target_miss_ratio=.01,coverage_rescue_ratio=.35,straightness_tolerance_px=1.5,
        width_variation_tolerance=None,minimum_length_px=2.,width_scale=1.,
        minimum_width_px=1.,joint_overlap_px=1.,residual_min_area_px=2)
    settings={'ribbon_'+key:cfg.get(key,default) for key,default in params.items()}
    settings.update(auto_thin_wide_lines=cfg.get('auto_thin_wide_lines',True),
                    wide_line_search_radius=cfg.get('wide_line_search_radius',4),hard_budget=budget)
    if settings['ribbon_max_primitives']>200000:raise ValueError('期望矩形数量超过 200000')
    request=dict(size=mask.shape[::-1],settings=settings,refine=cfg.get('refine',False))
    data=json.loads(_opencv('stroke_ribbon.py',request,mask.astype(np.uint8).tobytes()))
    if 'error' in data:raise ValueError(data['error'])
    rects=data['rectangles']
    stats=data['summary']
    if (not rects and not stats.get('unavailable')) or len(rects)!=stats['rectangle_count'] or len(rects)>budget:
        raise ValueError('拟合结果件数不符或超过预算，未改动原稿')
    return rects,stats,data['rotated']


def _footprint(canvas,a,b,sx,sy,length,width):
    # 用将写入工坊的真实长、宽与旋转检查各个像素中心。与上游取整后填多边形的分数分开返回。
    h,w=canvas.shape
    x=(a[0]+b[0])/2
    y=(a[1]+b[1])/2
    angle=math.atan2((b[1]-a[1])*sy,(b[0]-a[0])*sx)
    c,s=math.cos(angle),math.sin(angle)
    rx=(abs(c)*length+abs(s)*width)/(2*sx)
    ry=(abs(s)*length+abs(c)*width)/(2*sy)
    i,j=max(0,math.floor(x-rx)),min(w,math.ceil(x+rx)+1)
    m,n=max(0,math.floor(y-ry)),min(h,math.ceil(y+ry)+1)
    if i>=j or m>=n:return
    dx=sx*(np.arange(i,j)-x)
    # 对于超长斜线按行分块，避免整幅图产生多张浮点副本。
    for v in range(m,n,128):
        end=min(n,v+128)
        dy=sy*(np.arange(v,end)[:,None]-y)
        canvas[v:end,i:j]|=(abs(dx*c+dy*s)<=length/2+1.e-10)&(abs(dy*c-dx*s)<=width/2+1.e-10)

    return np.s_[m:n,i:j]


def _comparison(target,canvas):
    """逐像素记录矩形带实际覆盖。后续能从外部 preview_image 取得完整图。"""
    import hashlib,struct,zlib
    from ..config import WORK,checked_path,atomic_write
    def chunk(tag,payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload))
    h,w=target.shape
    image=np.full((h,w,3),255,np.uint8)
    image[canvas&target]=[35,38,44]
    image[~canvas&target]=[220,36,36]
    image[canvas&~target]=[35,114,230]
    data=np.zeros((h,1+w*3),np.uint8)
    data[:,1:]=image.reshape(h,-1)
    content=(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))
             +chunk(b'IDAT',zlib.compress(data.tobytes()))+chunk(b'IEND',b''))
    key=hashlib.sha256(content).hexdigest()
    path=checked_path(WORK/'线稿覆盖'/(key+'.png'),{'.png'},write=True)
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        atomic_write(path,content)
    elif hashlib.sha256(path.read_bytes()).hexdigest()!=key:
        raise ValueError('线稿覆盖图被替换，请先核对文件')
    return str(path)



def _geometry(rects,canvas,s,sy,axis,refined=''):
    h,w=canvas.shape
    pieces=[]
    for rect in rects:
        a,b=rect['start'],rect['end']
        length=math.hypot((b[0]-a[0])*s,(b[1]-a[1])*sy)
        width=_pixel_width_to_world_width(rect['width_px'],a,b,(w,h),(s*w,sy*h))
        if not 0<min(length,width) or not math.isfinite(length+width):
            raise ValueError('矩形带长度或宽度异常')
        _footprint(canvas,a,b,s,sy,length,width)
        meta=dict(geometry_mode='ribbon_mesh',width_px=rect['width_px'],long_axis=axis,
                  source_path_index=rect['source_path_index'],source_point_count=rect['source_point_count'],
                  target_height_m=sy*h,residual=rect['source_path_index']<0)
        if refined:meta.update(refinement=refined)
        x,z=(length,width) if axis=='X' else (width,length)
        pieces.append((a,b,x,z,meta))
    return pieces


def _strips(mask,vertical,sx,sy,budget):
    # 对同一张二值图分别沿两个方向连续合并，孔洞、端头、变宽处不得跨越。
    from .texture import _rects
    result=[]
    mx,my=math.floor(50/sx),math.floor(50/sy)
    if not mx or not my:return None
    for x,y,u,v,ink in _rects(mask.T if vertical else mask):
        if not ink:continue
        if vertical:x,y,u,v=y,x,v,u
        for left in range(x,u,mx):
            for top in range(y,v,my):
                if len(result)>=budget:return None
                right,bottom=min(u,left+mx),min(v,top+my)
                w,h=right-left,bottom-top
                if w>=h:
                    middle=(top+bottom-1)/2
                    a,b=(left-.5,middle),(right-.5,middle)
                else:
                    middle=(left+right-1)/2
                    a,b=(middle,top-.5),(middle,bottom-.5)
                result.append(dict(start=a,end=b,width_px=min(w,h),source_point_count=w*h))
    return result


def _refine(mask,pieces,canvas,rotated,s,sy,axis,budget,summary):
    """只在逐像素复算完全一致、尺寸可写且满足件数上限的方案中选件数最少的。"""
    counts={}
    best=None
    def consider(method,candidate,painted):
        nonlocal best
        if candidate is None:
            counts[method]=dict(rejected='超出硬预算或单个像素过大')
            return
        size_ok=all(.0001<=min(x,z) and max(x,z)<=50 for _,_,x,z,_ in candidate)
        missed=int((mask&~painted).sum())
        extra=int((painted&~mask).sum())
        counts[method]=dict(count=len(candidate),missed=missed,overflow=extra,size_ok=size_ok)
        if candidate and size_ok and not missed and not extra and (best is None or len(candidate)<len(best[1])):
            best=method,candidate,painted
    if pieces:consider('hough',pieces,canvas)
    else:counts['hough']=dict(rejected=summary['unavailable'])
    available=mask.copy()
    accepted=[]
    def scans(prefix):
        for vertical,name in ((False,'rows'),(True,'columns')):
            key=prefix+name
            rest=_strips(available,vertical,s,sy,budget-len(accepted))
            if rest is None:
                consider(key,None,None)
                continue
            full=[dict(rect,source_path_index=i) for i,rect in enumerate(accepted+rest)]
            proof=np.zeros_like(mask)
            candidate=_geometry(full,proof,s,sy,axis,key)
            consider(key,candidate,proof)
    scans('')
    if rotated and math.isclose(s,sy,rel_tol=1.e-10):
        trial=np.zeros_like(mask)
        for rect in rotated:
            a,b=rect['start'],rect['end']
            length,width=math.dist(a,b)*s,rect['width_px']*s
            if not .0001<=min(length,width)<=max(length,width)<=50:continue
            box=_footprint(trial,a,b,s,sy,length,width)
            if box is None:continue
            patch=trial[box]
            if int(patch.sum())==rect['source_point_count'] and not (patch&~available[box]).any():
                available[box]&=~patch
                accepted.append(rect)
            patch[:]=False
        if accepted:scans('oriented_')
    if not best:
        raise ValueError(f'未找到符合尺寸和预算 {budget} 件的逐像素一致方案，未删线。请增大预算或调整画幅')
    selected,chosen,proof=best
    details=dict(selected=selected,methods=counts,hough=summary,
                 criterion='按采样图像素中心验算，不代表子像素边界或游戏实机一致')
    if selected!='hough':
        summary=dict(rectangle_count=len(chosen),center_path_count=None,
            skeleton_pixel_count=summary['skeleton_pixel_count'],geometry_engine=selected,
            oriented_count=len(accepted) if selected.startswith('oriented_') else 0,
            hard_budget=budget,opencv_version=summary['opencv_version'])
    return chosen,proof,summary,details


def line_geometry(rgb,opaque,options,protected,budget,s):
    if not options.get('ribbon',False):
        if 'ribbon_config' in options:raise ValueError('请先启用 ribbon 再指定矩形带参数')
        width=options.get('stroke',s)
        parts,stats=extract(rgb,opaque,options,protected,budget)
        return [(a,b,math.dist(a,b)*s+width,width,{}) for a,b in parts],stats
    if options.keys()&{'stroke','min_length','epsilon'}:
        raise ValueError('矩形带按原像素宽度拟合，请改用 ribbon_config 中的宽度、最短长度和断点距离')
    mask,fixed,blocked,report=_input(rgb,opaque,options,protected)
    cfg=options.get('ribbon_config',{})
    h,w=mask.shape
    target_height=cfg.get('target_height_m',s*h)
    sy=target_height/h
    axis=cfg.get('long_axis','X')
    refine=cfg.get('refine',False)
    if refine and (cfg.get('width_scale',1)!=1 or cfg.get('minimum_width_px',1)!=1):
        raise ValueError('逐像素精修保留原始线宽，请取消自定义 width_scale 和 minimum_width_px')
    rects,summary,rotated=_ribbons(mask,budget,cfg)
    canvas=np.zeros_like(mask)
    pieces=_geometry(rects,canvas,s,sy,axis)
    if refine:
        pieces,canvas,summary,report['refinement']=_refine(mask,pieces,canvas,rotated,s,sy,axis,budget,summary)
    forbidden=blocked&canvas
    missed=mask&~canvas
    if forbidden.any():
        y,x=np.argwhere(forbidden)[0]
        raise ValueError(f'矩形带覆盖到排除区 ({x}, {y})，请减小线宽、接头重叠或断点距离')
    if (missed&fixed).any():
        y,x=np.argwhere(missed&fixed)[0]
        raise ValueError(f'矩形带漏掉保护线 ({x}, {y})，请增加覆盖或使用骨架提线')
    extra=canvas&~mask
    locations=lambda m:np.argwhere(m)[:20,::-1].tolist()
    report.update(ink_pixels=int(mask.sum()),geometry_mode='ribbon_mesh',ribbon_mesh=summary,
        paths=summary['center_path_count'],total_segments=len(pieces),skeleton_pixels=summary['skeleton_pixel_count'],
        coverage_at_pixel_centers=dict(missed=int(missed.sum()),overflow=int(extra.sum()),
            missed_ratio=float(missed.sum()/max(1,mask.sum())),miss_examples_xy=locations(missed),
            overflow_examples_xy=locations(extra),example_limit=20,picture=_comparison(mask,canvas),
            legend='红为漏画，蓝为多画，深灰为重合。按成形矩形在每个采样像素中心重算。'))
    return pieces,report
