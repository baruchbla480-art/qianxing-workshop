"""GLB 只读输入、局部材质分离。仅接受可证明不丢 UV 和透明信息的静态子集。"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import io
import json
import struct

import numpy as np
from PIL import Image

from stage3_fallback.geometry import unpack_glb, _access, _index, _nodes
from stage4.safe import ROOT, WORK, DRAFT, digest, serialize, check_path

TRIAL = WORK/'贴图试验'
LOG = DRAFT/'贴图'
OLD = ROOT/'草稿/第三阶段/反重力/交付/样件/提灯'
ORIGINAL = OLD/'01_原稿/lantern_source_original.glb'
OLD_REQUEST = OLD/'05_同预算与超限对照/request_same_budget_uniform.json'
ORIGINAL_HASH = 'e55cdbb4d5673b17eabf3f284b863ba0eed07fdd7a88bdb8a0d357117a3811f4'
OLD_REQUEST_HASH = '53f5ea9c5b0c7a278279c8202423f3fc85855dcfcd03d37314d812694260c738'
PATCH = (9, 9, 20, 20)  # 半开像素区，跨徽记原两面公用的 UV 对角线。


def require(test, message):
    if not test:
        raise ValueError(message)


def read_old():
    raw, prior = [check_path(p, roots=(OLD,), file=True).read_bytes() for p in (ORIGINAL, OLD_REQUEST)]
    require((digest(raw), digest(prior)) == (ORIGINAL_HASH, OLD_REQUEST_HASH), '旧输入或原试验预算已变更，停止比较')
    req = json.loads(prior)
    require((OLD_REQUEST.parent/req['parts'][0]['glb']).resolve() == ORIGINAL and
            req['budget'] == 272 and req['parts'][0]['convert_options']['mode'] == 'voxel',
            '旧对照并非同一整件及同预算')
    return raw, req['budget']


def pack(doc, binary):
    d = deepcopy(doc)
    d['buffers'][0]['byteLength'] = len(binary)
    raw = serialize(d)
    raw += b' '*(-len(raw) % 4)
    binary += b'\0'*(-len(binary) % 4)
    return (struct.pack('<4sIII4s', b'glTF', 2, 28+len(raw)+len(binary), len(raw), b'JSON')+
            raw+struct.pack('<I4s', len(binary), b'BIN\0')+binary)


def image(doc, binary, tex):
    require(not tex.get('extensions') and tex.get('texCoord', 0) == 0, '仅接受未变换的 UV0')
    t = _index(doc, 'textures', tex['index'])
    samp = _index(doc, 'samplers', t.get('sampler'))
    require([samp.get(k) for k in ('magFilter', 'minFilter', 'wrapS', 'wrapT')] ==
            [9728, 9728, 33071, 33071], '仅验证最近邻及边缘钳制，不擅自更换采样')
    im = _index(doc, 'images', t.get('source'))
    require('uri' not in im and 'bufferView' in im and im.get('mimeType') == 'image/png',
            '缺图或外链，只接收内嵌 PNG')
    v = _index(doc, 'bufferViews', im['bufferView'])
    start = v.get('byteOffset', 0)
    with Image.open(io.BytesIO(binary[start:start+v['byteLength']])) as src:
        require(src.format == 'PNG' and max(src.size) <= 1024 and not src.is_animated,
                '仅接受静态内嵌 PNG，最长边 1024 像素以内')
        a = np.asarray(src.convert('RGBA'))
    require((a[..., 3] == 255).all(), '透明纹理没有按底色处理，须先明确透明转换方式')
    return a[..., :3].copy()


def srgb(factor, pixel=None):
    """glTF 基础色因子是线性值。贴图数据是 sRGB，在线性空间乘完再转回。"""
    lin = np.asarray(factor, float)
    require(lin.shape == (4,) and np.isfinite(lin).all() and (lin >= 0).all() and
            (lin <= 1).all() and lin[3] == 1, '基础色因子不合法或含透明通道')
    lin = lin[:3]
    if pixel is not None:
        encoded = pixel.astype(float)/255.
        lin = lin * np.where(encoded <= .04045, encoded/12.92, ((encoded+.055)/1.055)**2.4)
    encoded = np.where(lin <= .0031308, 12.92*lin, 1.055*lin**(1/2.4)-.055)
    return np.rint(255*encoded).astype('u1')


@dataclass
class Surface:
    node: int
    index: int
    material: int
    world: np.ndarray
    v: np.ndarray
    f: np.ndarray
    rgb: np.ndarray
    uv: np.ndarray | None


def surfaces(blob):
    doc, binary = unpack_glb(blob)
    require(not doc.get('extensionsUsed'), '扩展材质或特殊几何需另行适配')
    out = []
    for instance, (mesh, world) in enumerate(_nodes(doc, 'project_yup')):
        require(np.linalg.det(world[:3, :3]) < -1e-12, '不接受镜像或零缩放实例')
        for k, prim in enumerate(mesh['primitives']):
            attrs = prim['attributes']
            require(prim.get('mode', 4) == 4 and not prim.get('targets') and 'indices' in prim and
                    'POSITION' in attrs and not set(attrs)-{'POSITION','NORMAL','TANGENT','TEXCOORD_0'},
                    '只接收有索引的静态三角网格，不静默丢弃顶点色')
            v = _access(doc, binary, attrs['POSITION'], {'VEC3'}).astype(float)
            v = v @ world[:3,:3].T + world[:3,3]
            f = _access(doc, binary, prim['indices'], {'SCALAR'}, indices=True).reshape(-1,3).astype('i4')
            require(f.min() >= 0 and f.max() < len(v), '顶点索引越界')
            mid = prim.get('material')
            mat = _index(doc, 'materials', mid)
            require(mat.get('alphaMode','OPAQUE') == 'OPAQUE' and not mat.get('extensions') and
                    not any(k in mat for k in ('normalTexture','occlusionTexture','emissiveTexture')) and
                    not any(mat.get('emissiveFactor', [])), '透明、法线、遮蔽或发光另处理')
            pbr = mat.get('pbrMetallicRoughness', {})
            require(not pbr.get('metallicRoughnessTexture'), '暂不支持金属粗糙度贴图')
            factor = pbr.get('baseColorFactor',[1]*4)
            ref = pbr.get('baseColorTexture')
            uv = pix = None
            if 'TEXCOORD_0' in attrs:
                uv = _access(doc,binary,attrs['TEXCOORD_0'],{'VEC2'}).astype(float)
                require(len(uv) == len(v) and (uv >= 0).all() and (uv <= 1).all(), 'UV 越界或数量不符')
            if ref is not None:
                require(uv is not None, '引用贴图但缺 UV0')
                pix = image(doc, binary, ref)
            out.append(Surface(instance,k,mid,world,v,f,srgb(factor,pix),uv))
    require(out, '没有活动网格')
    return out


def patch_texture(blob, node, primitive, xy, pixels):
    """按实际节点索引和图元选择。共享网格、材质、纹理、图片逐层分离，只追加二进制。"""
    surfaces(blob)
    doc, binary = unpack_glb(blob)
    target = _index(doc, 'nodes', node)
    mid = target['mesh']
    mesh = _index(doc, 'meshes', mid)
    require(type(primitive) is int and 0 <= primitive < len(mesh['primitives']), '选中部分不存在')
    # 仅允许当前场景中真实存在的节点。共享同一网格的不同节点分别判断。
    reachable = set()
    todo = list(_index(doc,'scenes',doc.get('scene',0))['nodes'])
    while todo:
        i = todo.pop()
        require(i not in reachable, '节点成环或有重复挂接')
        reachable.add(i)
        todo.extend(doc['nodes'][i].get('children',[]))
    require(node in reachable, '选中节点不在当前场景')
    if sum(n.get('mesh') == mid for n in doc['nodes']) > 1:
        target['mesh'] = len(doc['meshes'])
        mesh = deepcopy(mesh)
        doc['meshes'].append(mesh)
    prim = mesh['primitives'][primitive]
    mat = deepcopy(_index(doc,'materials',prim['material']))
    ref = mat['pbrMetallicRoughness'].get('baseColorTexture')
    require(ref, '选区没有可编辑底色贴图')
    tex = deepcopy(doc['textures'][ref['index']])
    raw = image(doc,binary,ref)
    x,y = xy
    require(pixels.ndim == 3 and pixels.shape[-1] == 3 and pixels.dtype == np.uint8, '局改应为 RGB8 色块')
    h,w = pixels.shape[:2]
    require(type(x) is int and type(y) is int and min(x,y) >= 0 and min(w,h) > 0 and
            x+w <= raw.shape[1] and y+h <= raw.shape[0], '局改像素越界')
    raw[y:y+h,x:x+w] = pixels
    buf = io.BytesIO()
    Image.fromarray(raw).save(buf,format='PNG')
    data = buf.getvalue()
    doc['bufferViews'].append({'buffer':0,'byteOffset':len(binary),'byteLength':len(data)})
    tex['source'] = len(doc['images'])
    doc['images'].append({'bufferView':len(doc['bufferViews'])-1,'mimeType':'image/png'})
    ref['index'] = len(doc['textures'])
    doc['textures'].append(tex)
    prim['material'] = len(doc['materials'])
    doc['materials'].append(mat)
    edited = pack(doc,binary+data)
    surfaces(edited)
    return edited


def stamp(blob, node=0):
    """同源测试印。朱砂近色细边、金色开口花结、深色细线与一个青色像素。"""
    pix = np.full((11,11,3), [196,40,40], 'u1')
    pix[[0,-1],:] = (199,43,42)
    pix[:,[0,-1]] = (199,43,42)
    pix[[2,8],2:9] = (240,196,60)
    pix[3:8,[2,8]] = (240,196,60)
    pix[2,6] = (196,40,40)
    pix[5,3:8] = (48,38,43)
    pix[4,4] = (50,210,201)
    return patch_texture(blob,node,24,PATCH[:2],pix)
