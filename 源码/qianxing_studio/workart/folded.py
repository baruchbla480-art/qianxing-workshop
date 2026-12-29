"""改自疯狂世界 058267536b99 的 geometric_art.py、build_folded_painting.py。GPL-3.0。
原件见 library/疯狂世界。只读工坊内 JSON。椭圆和折页用 Blender 坐标，导出走工坊。"""
import math,json,hashlib
import numpy as np
from ..config import checked_path

def parse_shapes(document: dict, width: int, height: int, flatten=None) -> list[dict]:
    raw_shapes = document.get("shapes")
    if not isinstance(raw_shapes, list) or not raw_shapes:
        raise ValueError("Input must contain a nonempty shapes array")
    shapes = []
    lengths = {1: 4, 8: 4, 16: 5, 32: 3}
    for index, raw in enumerate(raw_shapes):
        shape_type = raw.get("type")
        values = raw.get("data")
        color = raw.get("color")
        if shape_type not in lengths or not isinstance(values, list) or len(values) != lengths[shape_type]:
            raise ValueError(f"Shape {index}: supported types are rectangle 1, ellipse 8, rotated ellipse 16, circle 32")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise ValueError(f"Shape {index}: invalid geometric values")
        if not isinstance(color, list) or len(color) != 4 or not all(isinstance(v, int) and 0 <= v <= 255 for v in color):
            raise ValueError(f"Shape {index}: color must be four integer RGBA values in 0..255")
        if color[3] != 255 and not flatten:
            raise ValueError(f"Shape {index}: semi-transparent shapes need a separately verified game compositing workflow")

        if shape_type == 1:
            x0, y0, x1, y1 = values
            if x0 >= x1 or y0 >= y1:
                raise ValueError(f"Shape {index}: rectangle must have positive width and height")
            bounds = (x0, y0, x1, y1)
        else:
            if shape_type == 32:
                x, y, rx = values
                ry, angle = rx, 0.0
            else:
                x, y, rx, ry = values[:4]
                angle = values[4] if shape_type == 16 else 0.0
            if rx <= 0 or ry <= 0:
                raise ValueError(f"Shape {index}: ellipse radii must be positive")
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            dx, dy = math.hypot(rx * c, ry * s), math.hypot(rx * s, ry * c)
            bounds = (x - dx, y - dy, x + dx, y + dy)
        x0, y0, x1, y1 = bounds
        if x0 < -0.001 or y0 < -0.001 or x1 > width + 0.001 or y1 > height + 0.001:
            raise ValueError(f"Shape {index} extends outside the canvas; fit bounded shapes or explicitly handle clipping")
        shapes.append({"type": shape_type, "data": values, "color": color, "bounds": bounds})
    return shapes


def number(value, label, low=-math.inf, high=math.inf, inclusive=True):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"{label} must be finite")
    if not (low <= value <= high if inclusive else low < value < high):
        raise ValueError(f"{label} out of range: {value}")
    return value


def positive_int(value, label):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def load_layers(layers, folder, width, height, fold, flatten=None):
    if not isinstance(layers, list) or not layers:
        raise ValueError("layers must be a nonempty list")
    models = []
    names = set()
    for layer in layers:
        name = layer["name"]
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"Layer name must be a unique nonempty string: {name!r}")
        names.add(name)
        plane = layer["plane"]
        if plane not in ("ground", "backdrop", "upright"):
            raise ValueError(f"{name}: unknown plane {plane!r}")
        baseline = number(layer["baseline_y"], "baseline_y", fold, height) if plane == "upright" else fold
        path = checked_path(folder / layer["shapes"],{".json"})
        raw = path.read_bytes()
        document = json.loads(raw.decode("utf-8-sig"))
        origin = dict(layer_source=str(path),layer_sha256=hashlib.sha256(raw).hexdigest())
        embedded = None
        if "width" in document or "height" in document:
            embedded = [positive_int(document[k], f"{name}.{k}") for k in ("width", "height")]
        if embedded and "fit_size" in layer and layer["fit_size"] != embedded:
            raise ValueError(f"{name}: fit_size={layer['fit_size']} disagrees with fitted canvas {embedded}")
        fw, fh = [positive_int(n, "fit_size") for n in layer.get("fit_size", embedded or [width, height])]
        default_source = [fw, fh] if "offset_px" in layer else [width, height]
        sw, sh = [number(n, "source_size", 0, inclusive=False) for n in layer.get("source_size", default_source)]
        ox, oy = [number(n, "offset_px", 0) for n in layer.get("offset_px", [0,0])]
        if ox+sw > width or oy+sh > height:
            raise ValueError(f"{name}: source crop extends beyond image")
        entries = parse_shapes(document, fw, fh,flatten)
        if "count" in layer and len(entries) != positive_int(layer["count"], f"{name}.count"):
            raise ValueError(f"{name}: expected {layer['count']} ellipses, found {len(entries)}")
        rows = []
        for shape in entries:
            if shape['type']==1:
                left,top,right,bottom=shape['data']
                x,y,rx,ry,angle=(left+right)/2,(top+bottom)/2,(right-left)/2,(bottom-top)/2,0.
            elif shape['type']==32:
                x,y,rx=shape['data']
                ry,angle=rx,0.
            elif shape['type']==8:
                x,y,rx,ry=shape['data']
                angle=0.
            else:x, y, rx, ry, angle = shape["data"]
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            sx, sy = sw/fw, sh/fh
            rows.append((ox+x*sx, oy+y*sy, rx*c*sx, rx*s*sy, -ry*s*sx, ry*c*sy, shape["color"]))
        indices=[i for i,s in enumerate(entries) if s['type']==1]
        if indices:origin['rectangles']=indices
        models.append((name, plane, baseline, origin, rows))
    if flatten:
        return flatten_layers(models,width,height,flatten)
    return models



def flatten_layers(models,width,height,background):
    """按旧稿顺序进行 source-over。仅在作者指定底色时栅格化到原稿像素中心。"""
    from . import layers
    if width*height>4194304:raise ValueError('半透明合成最多四百万像素，请按区拆稿')
    bg=np.array(list(bytes.fromhex(background[1:])),float)
    # 折面与直立层有不同基线。先按投影顺序合成，输出保留最上层的承载面。
    rgb=np.empty((height,width,3),float)
    rgb[:]=bg
    owner=np.full((height,width),-1,int)
    for i,(_,_,_,origin,shapes) in enumerate(models):
        rectangles=set(origin.get('rectangles',[]))
        for j,(cx,cy,ax,ay,bx,by,rgba) in enumerate(shapes):
            if not rgba[3]:continue
            dx,dy=abs(ax)+abs(bx),abs(ay)+abs(by)
            t,b=max(0,math.floor(cy-dy)),min(height,math.ceil(cy+dy))
            l,r=max(0,math.floor(cx-dx)),min(width,math.ceil(cx+dx))
            y,x=np.ogrid[t:b,l:r]
            x,y=x+.5-cx,y+.5-cy
            det=ax*by-ay*bx
            u,v=(x*by-y*bx)/det,(y*ax-x*ay)/det
            hit=((abs(u)<=1)&(abs(v)<=1)) if j in rectangles else (u*u+v*v<=1)
            alpha=rgba[3]/255
            patch=rgb[t:b,l:r]
            patch[hit]=alpha*np.array(rgba[:3])+(1-alpha)*patch[hit]
            owner[t:b,l:r][hit]=i
    codes=layers.code(np.rint(rgb).astype(np.uint8))
    result=[]
    for i,(name,plane,baseline,origin,shapes) in enumerate(models):
        rows=[]
        if (owner==i).any():
            tiles,_=layers.plan(np.where(owner==i,codes,-1),16000,stack=False)
            for c,_,x,y,r,b in tiles:
                rows.append(((x+r)/2,(y+b)/2,(r-x)/2,0.,0.,(b-y)/2,[*bytes.fromhex(f'{c:06X}'),255]))
        origin=dict(origin,rectangles=list(range(len(rows))),original_count=len(shapes),background=background)
        result.append((name,plane,baseline,origin,rows))
    return result
