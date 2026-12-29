"""疯狂世界 prepare_painting_cutout.py 058267536b99，GPL-3.0。
保留原版边缘修整、行采样、补丁选取、渐变目标。无 SciPy 时用本机 OpenCV 与 NumPy。
只由 cw_images.py 的隔离进程传入经过工坊检查的图片和本次独立输出位置。
"""
import json
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageOps
try:
    from scipy import ndimage as nd
    ENGINE='SciPy'
except ImportError:
    import cv2
    cv2.setNumThreads(1)
    ENGINE='OpenCV + NumPy'
    class nd:
        @staticmethod
        def distance_transform_edt(a):
            return cv2.distanceTransform(a.astype('uint8'),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)
        @staticmethod
        def gaussian_filter(a,sigma):
            return cv2.GaussianBlur(a,(5,5),sigma,borderType=cv2.BORDER_REFLECT)
        @staticmethod
        def label(a,structure=None):
            n,labels=cv2.connectedComponents(a.astype('uint8'),connectivity=4 if structure is None else 8)
            return labels,n-1
        @staticmethod
        def maximum_filter(a,size,mode):
            return cv2.dilate(a.astype('uint8'),np.ones((size,size),'uint8'),borderType=cv2.BORDER_REPLICATE)>0
        @staticmethod
        def uniform_filter(a,size,mode):
            return cv2.blur(a,(size,size),borderType=cv2.BORDER_REPLICATE)
        @staticmethod
        def binary_dilation(a,iterations):
            return cv2.dilate(a.astype('uint8'),cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3)),
                              iterations=iterations,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0


def load_mask(size, mask_path, polygon_path):
    if mask_path:
        with Image.open(mask_path) as image:
            mask = ImageOps.exif_transpose(image)
            if mask.size != size:
                raise ValueError("mask size must match image size after applying EXIF orientation")
            return np.array(mask.convert("L")) >= 128
    data = json.loads(polygon_path.read_text(encoding="utf-8-sig"))
    if data["size"] != list(size):
        raise ValueError("polygon size must match image size")
    result = np.zeros(size[::-1], dtype=bool)
    for polygon in data["polygons"]:
        layer = Image.new("1", size)
        draw = ImageDraw.Draw(layer)
        for i, ring in enumerate([polygon["outer"], *polygon.get("holes", [])]):
            if len(ring) < 3 or any(len(p) != 2 or any(type(v) is not int or v < 0 or v >= limit for v, limit in zip(p, size)) for p in ring):
                raise ValueError("each ring needs at least three in-frame integer pixel coordinates")
            draw.polygon([tuple(p) for p in ring], fill=int(i == 0))
        result |= np.asarray(layer)
    return result


def refine_cypress(rgb, mask, band):
    distance = nd.distance_transform_edt(mask) - nd.distance_transform_edt(~mask)
    r, g, b = rgb.astype(np.float32).transpose(2, 0, 1)
    # Reproduce the warm/dark cypress cue, measured in pixels of edge displacement.
    shift = np.clip((r - b + 1) / 9, -2.4, 2.4) + np.clip((65 - (r + g + b) / 3) / 20, -1.4, 1.4)
    score = nd.gaussian_filter(distance + np.clip(shift, -band, band), 0.52)
    ys, xs = np.where((np.abs(distance) <= band) & ((score > 0) != mask))
    padded = np.pad(mask, 1)
    for i in np.argsort(-np.abs(score[ys, xs]), kind="stable"):
        y, x = ys[i], xs[i]
        window = padded[y:y + 3, x:x + 3]
        # Simple-point test: preserve connected foreground and background locally.
        fg = window.copy()
        fg[1, 1] = False
        bg = ~window
        bg[1, 1] = False
        labels, _ = nd.label(bg)
        adjacent = labels[[0, 1, 1, 2], [1, 0, 2, 1]]
        if nd.label(fg, np.ones((3, 3)))[1] == 1 and len(np.unique(adjacent[adjacent > 0])) == 1:
            window[1, 1] = score[y, x] > 0
    return padded[1:-1, 1:-1]


def fill_rows(rgb, area):
    clean = rgb.copy()
    for y in np.flatnonzero(area.any(axis=1)):
        row = area[y]
        edges = np.flatnonzero(np.diff(np.r_[False, row, False])).reshape(-1, 2)
        for i, (left, right) in enumerate(edges):
            columns = np.arange(left, right)
            left_n = min(16, left - (edges[i - 1, 1] if i else 0))
            right_n = min(16, (edges[i + 1, 0] if i + 1 < len(edges) else len(row)) - right)
            if not (left_n or right_n):
                raise ValueError(f"row {y} has no known water pixels; try --fill patches")
            if left_n:
                lrgb = rgb[y, left - 1 - (columns - left) % left_n]
            if right_n:
                rrgb = rgb[y, right + (right - 1 - columns) % right_n]
            if left_n and right_n:
                weight = ((columns - left + 1) / (right - left + 1))[:, None]
                clean[y, columns] = np.rint((1 - weight) * lrgb + weight * rrgb)
            else:
                clean[y, columns] = lrgb if left_n else rrgb
    return clean


def fill_patches(rgb, area, radius, seams):
    h, w = area.shape
    side = radius * 2 + 1
    # Donors contain exclusively observed pixels, including edge-clamped samples.
    valid = ~nd.maximum_filter(area, size=side, mode="nearest")
    all_y, all_x = np.where(valid)
    if not len(all_y):
        raise ValueError("no intact donor patch fits; reduce --patch-radius")
    source = np.pad(rgb, ((radius, radius), (radius, radius), (0, 0)), mode="edge")
    clean = rgb.copy()
    known = ~area.copy()
    if seams == "poisson":
        donor_y, donor_x = np.indices((h, w), dtype=np.int32)
    rng = np.random.default_rng(1889)
    while not known.all():
        coverage = nd.uniform_filter(known.astype(np.float32), size=side, mode="nearest")
        y, x = np.unravel_index(np.argmax(np.where(known, -1, coverage)), known.shape)
        nearby = (abs(all_y - y) <= 5 * radius) & (abs(all_x - x) <= 20 * radius)
        candidates = np.flatnonzero(nearby)
        if not len(candidates):
            candidates = np.arange(len(all_y))
        sample = rng.choice(candidates, min(len(candidates), 230), replace=False)
        ry, rx = all_y[sample], all_x[sample]
        top, left = max(0, y - radius), max(0, x - radius)
        sl = np.s_[top:min(h, y + radius + 1), left:min(w, x + radius + 1)]
        ky, kx = np.where(known[sl][::2, ::2])
        ky, kx = top + 2 * ky, left + 2 * kx
        cost = 0.008 * (ry - y)**2 + 0.0008 * (rx - x)**2
        if len(ky):
            colors = source[radius + ry[:, None] + ky - y, radius + rx[:, None] + kx - x]
            cost += ((colors.astype(np.float32) - clean[ky, kx])**2).mean(axis=(1, 2))
        best = np.argmin(cost)
        dy, dx = np.indices(known[sl].shape)
        patch = source[radius + ry[best] + top + dy - y, radius + rx[best] + left + dx - x]
        # Feather previously synthesized overlap toward the new patch at the advancing front.
        distance = nd.distance_transform_edt(known[sl])
        weight = np.clip(1 - distance / max(1, radius / 2), 0, 1) * area[sl]
        clean[sl] = np.rint(clean[sl] * (1 - weight[..., None]) + patch * weight[..., None])
        if seams == "poisson":
            new = ~known[sl]
            donor_y[sl][new] = np.clip(ry[best] + top + dy[new] - y, 0, h - 1)
            donor_x[sl][new] = np.clip(rx[best] + left + dx[new] - x, 0, w - 1)
        known[sl] = True
    if seams == "poisson":
        blend_gradients(rgb, area, clean, donor_y, donor_x)
    return clean


def blend_gradients(rgb, area, clean, donor_y, donor_x):


    h, w = area.shape
    y, x = np.where(area)
    idx = np.arange(len(x))
    ids = np.full((h, w), -1, dtype=np.int32)
    ids[y, x] = idx
    # The screen term anchors mean patch colour even for broad occlusions.
    screen = 0.014
    rhs = clean[y, x].astype(float) * screen
    rows, cols, values = [idx], [idx], [np.full(len(x), 4 + screen)]
    sy, sx = donor_y[y, x], donor_x[y, x]
    src = rgb.astype(np.float32)
    for dy, dx in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        ny, nx = np.clip(y + dy, 0, h - 1), np.clip(x + dx, 0, w - 1)
        ty, tx = donor_y[ny, nx], donor_x[ny, nx]
        fy, fx = np.clip(sy + dy, 0, h - 1), np.clip(sx + dx, 0, w - 1)
        by, bx = np.clip(ty - dy, 0, h - 1), np.clip(tx - dx, 0, w - 1)
        # A donor gradient can reach beyond its patch into the removed foreground.
        forward_known, backward_known = ~area[fy, fx], ~area[by, bx]
        gradient = (src[sy, sx] - src[fy, fx]) * forward_known[:, None]
        gradient += (src[by, bx] - src[ty, tx]) * backward_known[:, None]
        samples = forward_known.astype(np.int8) + backward_known
        rhs += gradient * (((y != ny) | (x != nx)) / np.maximum(samples, 1))[:, None]
        inside = area[ny, nx]
        rhs[~inside] += src[ny[~inside], nx[~inside]]
        rows.append(idx[inside])
        cols.append(ids[ny[inside], nx[inside]])
        values.append(-np.ones(inside.sum()))
    if ENGINE=='SciPy':
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import splu
        matrix = coo_matrix((np.concatenate(values), (np.concatenate(rows), np.concatenate(cols))),
                            shape=(len(x), len(x))).tocsc()
        result = splu(matrix).solve(rhs)
    else:
        # 同一有屏蔽项的正定方程，稀疏邻接乘法与三通道共轭梯度，避免建立稠密矩阵。
        def apply(v):
            r=v*(4+screen)
            for row,col in zip(rows[1:],cols[1:]):r[row]-=v[col]
            return r
        result=clean[y,x].astype(float)
        residual=rhs-apply(result)
        direction=residual.copy()
        rr=np.sum(residual*residual,axis=0)
        for _ in range(600):
            if max(rr)<1e-14:break
            ad=apply(direction)
            step=rr/np.maximum(1e-30,np.sum(direction*ad,axis=0))
            result+=direction*step
            residual-=ad*step
            rnew=np.sum(residual*residual,axis=0)
            direction=residual+direction*(rnew/np.maximum(rr,1e-30))
            rr=rnew
        if np.max(abs(rhs-apply(result)))>1e-6:raise ValueError('补景梯度未收敛，请缩小区域')
    clean[y, x] = np.rint(np.clip(result, 0, 255))

def make(p,out):
    with Image.open(p['image']) as image:
        if image.width*image.height>16777216:raise ValueError('抠图超过 16777216 像素，请分区处理')
        ref=ImageOps.exif_transpose(image).convert('RGBA')
        rgb=np.asarray(ref.convert('RGB'))
    polygons=None
    if 'polygons' in p:
        polygons=out/'polygons.json'
        polygons.write_text(json.dumps(dict(size=list(ref.size),polygons=p['polygons'])),encoding='utf8')
    matte=load_mask(ref.size,p.get('mask'),polygons)
    if p.get('refine') and matte.any() and not matte.all():
        matte=refine_cypress(rgb,matte,p.get('band',4))
    if not matte.any():raise ValueError('前景为空')
    output=dict(mask=out/'mask.png',foreground=out/'foreground.png')
    count=0
    if p.get('fill'):
        area=nd.binary_dilation(matte,iterations=p['margin']) if p.get('margin') else matte
        if area.all():raise ValueError('没有可用于补景的背景像素')
        if p['fill']=='rows':
            background=fill_rows(rgb,area)
        else:
            background=fill_patches(rgb,area,p.get('patch_radius',10),p.get('seams','feather'))
        output['background']=out/'background.png'
        Image.fromarray(background).save(output['background'])
        count=int(area.sum())
    Image.fromarray(matte.astype('uint8')*255).save(output['mask'])
    ref.putalpha(Image.fromarray(np.where(matte,np.asarray(ref.getchannel('A')),0).astype('uint8')))
    ref.save(output['foreground'])
    return dict(files={k:str(v) for k,v in output.items()},size=list(ref.size),foreground=int(matte.sum()),
                connected=int(nd.label(matte,np.ones((3,3)))[1]),filled=count,engine=ENGINE)

