"""MiliastraTools miliastra_core/sketch.py 的五种原版边缘算子，GPL-3.0。
原件及许可证随包保存在 reference_library/MiliastraTools。
输入为工坊采样后的 RGB 和可见性，绕过 PIL 再解码。二进制流只传像素和数值，不传文件名。
"""
from __future__ import annotations
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any


def _odd_kernel(value: int, *, minimum: int = 1, maximum: int = 31) -> int:
    value = max(minimum, min(maximum, int(value)))
    if value % 2 == 0:
        value += 1
    return min(value, maximum if maximum % 2 == 1 else maximum - 1)


def _rgba_arrays(image: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rgba = np.asarray(image, dtype=np.uint8)
    rgb = rgba[..., :3]
    alpha = rgba[..., 3]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return rgb, alpha, gray


def _normalize_response(response: np.ndarray) -> np.ndarray:
    response = np.abs(response.astype(np.float32))
    maximum = float(response.max()) if response.size else 0.0
    if maximum <= 1e-12:
        return np.zeros(response.shape, dtype=np.uint8)
    return np.clip(response / maximum * 255.0, 0.0, 255.0).astype(np.uint8)


def detect_edges(image: np.ndarray, settings: SimpleNamespace) -> tuple[np.ndarray, dict[str, Any]]:
    _, alpha, gray = _rgba_arrays(image)
    blur_kernel = _odd_kernel(settings.blur_kernel)
    if blur_kernel > 1:
        gray_work = cv2.GaussianBlur(gray, (blur_kernel, blur_kernel), 0)
    else:
        gray_work = gray

    operator = str(settings.edge_operator)
    params = settings.edge_params
    if operator == "Canny":
        low = int(params.get("low_threshold", 50))
        high = int(params.get("high_threshold", 150))
        aperture = int(params.get("aperture_size", 3))
        aperture = aperture if aperture in (3, 5, 7) else 3
        response = cv2.Canny(gray_work, low, high, apertureSize=aperture, L2gradient=True)
        threshold = 0
    elif operator == "Sobel":
        kernel = int(params.get("kernel_size", 3))
        kernel = kernel if kernel in (1, 3, 5, 7) else 3
        threshold = int(params.get("threshold", 45))
        gx = cv2.Sobel(gray_work, cv2.CV_32F, 1, 0, ksize=kernel)
        gy = cv2.Sobel(gray_work, cv2.CV_32F, 0, 1, ksize=kernel)
        response = _normalize_response(cv2.magnitude(gx, gy))
    elif operator == "Scharr":
        threshold = int(params.get("threshold", 55))
        gx = cv2.Scharr(gray_work, cv2.CV_32F, 1, 0)
        gy = cv2.Scharr(gray_work, cv2.CV_32F, 0, 1)
        response = _normalize_response(cv2.magnitude(gx, gy))
    elif operator == "Laplacian":
        kernel = int(params.get("kernel_size", 3))
        kernel = kernel if kernel in (1, 3, 5, 7) else 3
        threshold = int(params.get("threshold", 35))
        response = _normalize_response(cv2.Laplacian(gray_work, cv2.CV_32F, ksize=kernel))
    elif operator == "Prewitt":
        threshold = int(params.get("threshold", 45))
        kernel_x = np.asarray([[-1, 0, 1], [-1, 0, 1], [-1, 0, 1]], dtype=np.float32)
        kernel_y = kernel_x.T
        gx = cv2.filter2D(gray_work, cv2.CV_32F, kernel_x)
        gy = cv2.filter2D(gray_work, cv2.CV_32F, kernel_y)
        response = _normalize_response(cv2.magnitude(gx, gy))
    else:
        raise ValueError(f"不支持的边缘算子：{operator}")

    if operator == "Canny":
        mask = response > 0
    else:
        mask = response >= threshold
    mask &= alpha >= int(settings.alpha_threshold)
    return mask, {
        "operator": operator,
        "blur_kernel": blur_kernel,
        "operator_params": dict(params),
        "raw_edge_pixels": int(mask.sum()),
    }


def main():
    if not (sys.flags.isolated and sys.flags.no_site):
        raise RuntimeError('只在隔离的本机解释器内计算边缘')
    sys.path.append(str(Path(sys.prefix)/'Lib/site-packages'))
    global cv2,np
    import cv2
    import numpy as np
    cv2.ocl.setUseOpenCL(False)
    cv2.setNumThreads(1)
    msg=json.loads(sys.stdin.buffer.readline(4096))
    w,h=msg['size']
    if any(type(x) is not int or x<=0 for x in (w,h)) or w*h>4194304:
        raise ValueError('采样图超过四百万像素，请先裁切或设置采样长边')
    raw=sys.stdin.buffer.read(w*h*4+1)
    if len(raw)!=w*h*4:raise ValueError('边缘检测像素长度不符')
    settings=SimpleNamespace(edge_operator=msg['operator'],edge_params=msg['params'],
                             blur_kernel=msg['blur'],alpha_threshold=1)
    mask,stats=detect_edges(np.frombuffer(raw,np.uint8).reshape(h,w,4),settings)
    stats.update(engine='opencv',opencv_version=cv2.__version__)
    sys.stdout.buffer.write(json.dumps(stats,allow_nan=False).encode('ascii')+b'\n'+np.packbits(mask).tobytes())


if __name__=='__main__':
    try:main()
    except (ImportError,OSError) as exc:
        sys.exit('缺少可用的 OpenCV 或 NumPy，'+str(exc)[:200])
    except (ValueError,RuntimeError) as exc:
        sys.exit(str(exc)[:250])

