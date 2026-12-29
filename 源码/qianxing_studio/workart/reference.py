"""自家 miliastra_studio/art/reference.py 相机求解和剪影对照。
依据 Blender Agent Studio 3f4fc0a26，MIT，见 licenses/BlenderAgentStudio.txt。"""
import math
from typing import Any

import numpy as np


def _rodrigues(rotvec: np.ndarray) -> np.ndarray:
    theta = float(np.linalg.norm(rotvec))
    if theta < 1e-12:
        return np.eye(3, dtype=np.float64)
    k = rotvec / theta
    K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]], dtype=np.float64)
    return np.eye(3, dtype=np.float64) + math.sin(theta) * K + (1.0 - math.cos(theta)) * (K @ K)


def _project_points(
    pts_world: np.ndarray,
    r_c2w: np.ndarray,
    t_cam: np.ndarray,
    focal_px: float,
    cx: float,
    cy: float,
) -> np.ndarray:
    """Project 3D world points onto image plane (Blender camera looks along -Z, +X right, +Y up)."""
    pts_cam = (pts_world - t_cam[np.newaxis, :]) @ r_c2w  # world -> cam: R_c2w^T @ (X - t)
    depth = np.maximum(1e-5, -pts_cam[:, 2])
    u = cx + focal_px * (pts_cam[:, 0] / depth)
    v = cy - focal_px * (pts_cam[:, 1] / depth)
    return np.column_stack([u, v])


def fit_reference_camera_pnp(
    landmarks_3d: list[tuple[float, float, float]],
    landmarks_2d: list[tuple[float, float]],
    image_size: tuple[int, int],
    *,
    init_pos: tuple[float, float, float],
    init_rot_mat: np.ndarray | None = None,
    init_focal_px: float | None = None,
    heldout_3d: list[tuple[float, float, float]] | None = None,
    heldout_2d: list[tuple[float, float]] | None = None,
    max_iters: int = 40,
) -> dict[str, Any]:
    """3-32 point bounded Levenberg-Marquardt camera fit with held-out validation error (Blender Agent Studio)."""
    n = len(landmarks_3d)
    if not (3 <= n <= 32) or len(landmarks_2d) != n:
        raise ValueError("请给出 3 到 32 对立体点和图上点。点不足时先手调相机。")
    w, h = int(image_size[0]), int(image_size[1])
    pts3 = np.asarray(landmarks_3d, dtype=np.float64)
    pts2 = np.asarray(landmarks_2d, dtype=np.float64)

    r0 = np.eye(3, dtype=np.float64) if init_rot_mat is None else np.asarray(init_rot_mat, dtype=np.float64)
    t0 = np.asarray(init_pos, dtype=np.float64)
    f0 = float(w * 0.9 if init_focal_px is None else init_focal_px)
    if (pts3.shape != (n, 3) or pts2.shape != (n, 2) or t0.shape != (3,) or r0.shape != (3, 3)
            or not all(np.isfinite(a).all() for a in (pts3, pts2, t0, r0, f0))
            or not 1 <= w <= 1e6 or not 1 <= h <= 1e6 or not 0 < f0 <= 1e8
            or type(max_iters) is not int or not 1 <= max_iters <= 100
            or not np.allclose(r0.T @ r0, np.eye(3), atol=1e-4) or np.linalg.det(r0) < 0):
        raise ValueError("检查图像尺寸、焦距和相机姿态，旋转矩阵应为右手正交矩阵")
    if (np.linalg.matrix_rank(pts3 - pts3[0]) < 2 or np.linalg.matrix_rank(pts2 - pts2[0]) < 2
            or len(np.unique(pts2, axis=0)) < n or len(np.unique(pts3, axis=0)) < n):
        raise ValueError("参考点共线或重复，请在画面不同位置另选几个点")
    if np.any(((pts3 - t0) @ r0)[:, 2] >= -1e-5):
        raise ValueError("有参考点在镜头后方，请先手调初始机位")
    cx, cy = w * 0.5, h * 0.5

    # Params: [rx, ry, rz, tx, ty, tz, log_f_scale]
    p = np.zeros(7, dtype=np.float64)
    lam = 1e-2

    def _residual(pv: np.ndarray) -> np.ndarray:
        r = r0 @ _rodrigues(pv[:3])
        t = t0 + pv[3:6]
        f = f0 * math.exp(float(np.clip(pv[6], -0.6, 0.6)))
        proj = _project_points(pts3, r, t, f, cx, cy)
        return (proj - pts2).reshape(-1)

    res = _residual(p)
    best_cost = float(np.dot(res, res))
    init_rms = math.sqrt(best_cost / n)
    eps = 1e-5

    for _ in range(max_iters):
        J = np.zeros((2 * n, 7), dtype=np.float64)
        for j in range(7):
            dp = np.zeros(7)
            dp[j] = eps
            J[:, j] = (_residual(p + dp) - _residual(p - dp)) / (2.0 * eps)
        jtj = J.T @ J
        g = J.T @ res
        try:
            step = -np.linalg.solve(jtj + lam * np.eye(7), g)
        except np.linalg.LinAlgError:
            lam *= 10.0
            continue
        p_try = p + step
        p_try[:3] = np.clip(p_try[:3], -math.radians(35.0), math.radians(35.0))
        p_try[6] = float(np.clip(p_try[6], -0.5, 0.5))
        r_try = _residual(p_try)
        cost_try = float(np.dot(r_try, r_try))
        if cost_try < best_cost:
            p, res, best_cost = p_try, r_try, cost_try
            lam = max(1e-6, lam * 0.5)
            if float(np.linalg.norm(step)) < 1e-6:
                break
        else:
            lam *= 5.0

    r_fit = r0 @ _rodrigues(p[:3])
    t_fit = t0 + p[3:6]
    f_fit = f0 * math.exp(float(p[6]))
    final_rms = math.sqrt(best_cost / n)

    heldout_rms: float | None = None
    if heldout_3d is not None or heldout_2d is not None:
        hp3, hp2 = np.asarray(heldout_3d, float), np.asarray(heldout_2d, float)
        if (hp3.ndim != 2 or not 1 <= len(hp3) <= 32 or hp3.shape[1] != 3 or hp2.shape != (len(hp3), 2)
                or not np.isfinite(hp3).all() or not np.isfinite(hp2).all()):
            raise ValueError("复核点也需要一一对应")
        hp = _project_points(hp3, r_fit, t_fit, f_fit, cx, cy)
        herr = hp - np.asarray(heldout_2d, dtype=np.float64)
        heldout_rms = round(float(np.sqrt(np.mean(np.sum(herr * herr, axis=1)))), 4)

    reliable = (n >= 4 and np.linalg.matrix_rank(pts3 - pts3[0]) == 3
                and max(final_rms, heldout_rms or 0) <= max(2, .01 * min(w, h))
                and np.all(((pts3 - t_fit) @ r_fit)[:, 2] < -1e-5)
                and (heldout_rms is None or np.all(((hp3-t_fit) @ r_fit)[:,2] < -1e-5)))
    projected=_project_points(pts3,r_fit,t_fit,f_fit,cx,cy)
    lens_mm=f_fit*36./w
    if not 1<=lens_mm<=5000:
        raise ValueError('解算焦距超出 Blender 工坊机位范围，请核对图像尺寸和初始焦距')
    return {
        "ok": bool(reliable and final_rms <= init_rms + 1e-6),
        "note": "背面和遮挡处仍为推测" if reliable else "点太少、共面或偏差较大。请手调或补充不同深度的点。",
        "landmark_count": n,
        "init_rms_px": round(init_rms, 4),
        "final_rms_px": round(final_rms, 4),
        "heldout_rms_px": heldout_rms,
        "camera_position": [round(float(x), 5) for x in t_fit],
        "camera_rotation_matrix": [[round(float(x), 6) for x in row] for row in r_fit.tolist()],
        "focal_length_px": round(f_fit, 3),
        "horizontal_fov_deg": round(math.degrees(2.0 * math.atan(w / (2.0 * f_fit))), 3),
        "camera":dict(location=t_fit.tolist(),rotation_matrix=r_fit.tolist(),lens=lens_mm,width=w,height=h),
        "projected":projected.tolist(),
        "errors_px":np.linalg.norm(projected-pts2,axis=1).tolist(),
    }


def compare_silhouette_iou(actual_mask: np.ndarray, reference_mask: np.ndarray) -> dict[str, Any]:
    """Compute binary silhouette IoU, missing/excess pixel fractions, and 5-band width profile (Blender Agent Studio)."""
    a = np.asarray(actual_mask, dtype=bool)
    b = np.asarray(reference_mask, dtype=bool)
    if a.shape != b.shape:
        raise ValueError(f"Silhouette mask shape mismatch: {a.shape} != {b.shape}")
    inter = int((a & b).sum())
    union = int((a | b).sum())
    missing = int((b & ~a).sum())
    excess = int((a & ~b).sum())
    ref_area = max(1, int(b.sum()))
    iou = inter / max(1, union)

    h = a.shape[0]
    row_profile = []
    for frac in (0.1, 0.3, 0.5, 0.7, 0.9):
        row = min(h - 1, max(0, int(round(frac * (h - 1)))))
        row_profile.append({
            "v_frac": frac,
            "actual_width_px": int(a[row].sum()),
            "reference_width_px": int(b[row].sum()),
        })

    return {
        "iou": round(iou, 4),
        "missing_ratio": round(missing / ref_area, 4),
        "excess_ratio": round(excess / ref_area, 4),
        "row_width_profile": row_profile,
    }


