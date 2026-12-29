"""唯一的图像、矩阵和画面编号来自 bridge.live.Bridge，面板不另开连接。"""
import base64
import hashlib
import math
import secrets
from pathlib import Path
import bpy
import numpy as np
from bpy.app.handlers import persistent
from mathutils import Matrix
from .. import live
from ...bridge import live as bridge
from ...config import ROOT, checked_path
from ...protocol.files import atomic_write
from .geometry import hit, pieces, image_point, pixel_owners

_IMAGE = {'.png', '.jpg', '.jpeg', '.exr', '.webp', '.bmp', '.tga', '.tif', '.tiff'}


def engine():
    if bridge._bridge is not None:
        return bridge._bridge
    if getattr(bridge, '_panel_view', None) is None:
        # 独立面板只用截图和反投影，不执行打开 TCP 监听的 __init__。
        obj = object.__new__(bridge.Bridge)
        obj.session = secrets.token_hex(16)
        obj.revision = obj.sequence = 0
        obj.capture = obj.signature = obj.view = None
        bridge._panel_view = obj
    return bridge._panel_view


@persistent
def invalidate(*_):
    bridge._panel_view = None
    if bridge._bridge:
        bridge._bridge.capture = bridge._bridge.view = None
    from . import overlay
    overlay.clear()


def image_stamp(path):
    p = checked_path(path, _IMAGE)
    with p.open('rb') as file:
        sha = hashlib.file_digest(file,'sha256').hexdigest()
    return dict(path=str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p), sha256=sha)


def images_used():
    """只核项目内已使用的外部图像。源图被替换后不能按旧像素改稿。"""
    result = {}
    for img in bpy.data.images:
        if img.users and img.source == 'FILE' and not img.packed_file and img.filepath:
            raw = bpy.path.abspath(img.filepath,library=img.library)
            try:
                path = checked_path(raw, _IMAGE)
            except ValueError:
                continue
            info = path.stat()
            key = str(path)
            result[key] = [info.st_size,info.st_mtime_ns,bool(img.is_dirty)]
    return result


def matrix(frame):
    view, projection = frame.view[:2]
    return projection @ view


def camera_record(frame):
    view, projection, scene, layer, space = frame.view
    rd = space.region_3d
    row = {k:frame.capture[k] for k in ('seq','sessionId','width','height','scene','frame')}
    return dict(row, view=[list(v) for v in view], projection=[list(v) for v in projection],
                layer=layer.name, lens=space.lens, perspective=rd.view_perspective,
                distance=rd.view_distance, location=list(rd.view_location), rotation=list(rd.view_rotation),
                clip=[space.clip_start,space.clip_end], camera=scene.camera.name if scene.camera else None,
                zoom=rd.view_camera_zoom, offset=list(rd.view_camera_offset))


def _state(doc, obs, space):
    return (doc.project_uid, doc.revision, bpy.context.scene.as_pointer(), space.as_pointer(),
            tuple(sorted((uid, o.as_pointer(), bool(o.hide_select),o.display_type,tuple(o.color),
                          o.visible_get(viewport=space)) for uid,o in obs.items())),
            images_used())


def decorate_frame(frame, result):
    scene = frame.view[2]
    doc = live.read(scene)
    obs = {k:ob for k,ob in scene.get(live.LINKS,{}).items() if ob is not None}
    state = _state(doc, obs, frame.view[4])
    if getattr(frame, '_qx_seq', None) != frame.sequence:
        frame._qx_seq = frame.sequence
        frame._qx_state = state
        frame._qx_source = None
        frame._qx_choices = []
        frame._qx_camera = camera_record(frame)
    elif state != frame._qx_state:
        frame.capture = None
        return frame.snapshot(dict(force=True, maxEdge=result['maxEdge']))
    lookup = {str(ob.session_uid): k for k,ob in obs.items()}
    result.update(project=doc.project_uid, project_revision=doc.revision, camera=frame._qx_camera,
                  objects=[dict(info,uid=lookup.get(str(info['id']))) for info in result['objects']])
    return result


def capture(r):
    frame = engine()
    result = frame.snapshot(dict(maxEdge=r.get('maxEdge',1000), force=True))
    if getattr(frame, '_qx_seq', None) != frame.sequence:
        result = decorate_frame(frame, result)
    if r.get('path'):
        path = checked_path(r['path'],{'.png'},write=True)
        atomic_write(path, base64.b64decode(frame.capture['png']))
        frame._qx_source = image_stamp(path)
        result.update(source=frame._qx_source)
    return result


def require(frame, doc, obs, params):
    if type(params.get('seq')) is not int or params.get('sessionId',frame.session) != frame.session:
        raise ValueError('画面编号或会话已经过期，请重新截图')
    try:
        window,area,region,space = frame.require_capture(params)
    except (ReferenceError, ValueError) as exc:
        raise ValueError('画面已变，请重新截图。'+str(exc)) from exc
    if (window.scene != bpy.context.scene or window.view_layer != bpy.context.view_layer
            or frame._qx_state != _state(doc,obs,space)):
        raise ValueError('稿件、视图层或原图已经变化，请重新截图')
    if frame._qx_source and image_stamp(frame._qx_source['path']) != frame._qx_source:
        raise ValueError('截图原文件已被替换，请重新截图')
    return window,area,region,space


def pick(frame,doc,obs,r):
    from .scope import classify
    window,area,region,space = require(frame,doc,obs,r)
    result = dict(project=doc.project_uid, revision=doc.revision, sessionId=frame.session,seq=frame.sequence)
    if 'objectId' in r:
        raw = frame.raw_pick(r)
        uid = next((k for k,ob in obs.items() if str(ob.session_uid) == r['objectId']),None)
        if not uid:
            raise ValueError('没有对应的活稿零件')
        result.update(raw,kind='object',uid=uid)
    else:
        xy = (r.get('x'),r.get('y'))
        if 'display_rect' in r:
            xy = image_point(*xy,r['display_rect'],frame.capture['width'],frame.capture['height'])
        with bpy.context.temp_override(window=window,area=area,region=region):
            items = list(pieces(doc,obs,space))
            result.update(hit(doc,obs,items,matrix(frame),xy,r), xy=list(xy))
    if result.get('uid'):
        scope = classify(doc,obs,result['uid'],result.get('face'),r.get('expand',False))
        result.update(scope=scope,message=scope['explanation'])
    return result


def bridge_pick(frame,params):
    doc, obs, _ = live.sync()
    return pick(frame,doc,obs,params)


def box(doc,obs,r):
    frame = engine()
    window,area,region,space = require(frame,doc,obs,r)
    with bpy.context.temp_override(window=window,area=area,region=region):
        found = pixel_owners(list(pieces(doc,obs,space)),matrix(frame),frame.capture['width'],
                             frame.capture['height'],r['rect'],r.get('through',False),r.get('skip_transparent',False))
    return sorted(found)


# 七段数字在原截图上直接合成，避开依赖屏幕 DPI、字体文件和系统编码。
def _badges(frame, choices):
    w,h = frame.capture['width'],frame.capture['height']
    rgba = np.frombuffer(frame.pixels,dtype=np.uint8).reshape(h,w,4)[::-1].copy()
    bars = ((0,0,6,2),(5,0,7,6),(5,6,7,12),(0,10,6,12),(0,6,2,12),(0,0,2,6),(0,5,6,7))
    digits = ('012345','12','01643','01623','5612','05623','056234','012','0123456','012356')
    occupied=[]
    for item in choices:
        text = str(item['number'])
        x,y = item['pixel']
        half = 6+5*len(text)
        cx,cy = min(w-half-2,max(half+2,x)),min(h-14,max(14,y))
        for radius in range(0, max(w,h), 24):
            positions=[(cx+round(radius*math.cos(a*math.pi/12)),cy+round(radius*math.sin(a*math.pi/12))) for a in range(24)]
            free=next(((i,j) for i,j in positions if half+2<=i<=w-half-2 and 14<=j<=h-14 and
                       all(abs(i-u)>half+r+4 or abs(j-v)>29 for u,v,r in occupied)),None)
            if free:
                cx,cy=free
                break
        else:
            raise ValueError('此画面放不下这么多编号，请缩小候选范围')
        occupied.append((cx,cy,half))
        if math.hypot(cx-x,cy-y)>12:
            count=max(abs(x-cx),abs(y-cy))+1
            rgba[np.linspace(y,cy,count).astype(int),np.linspace(x,cx,count).astype(int)]=(255,202,83,255)
        rgba[cy-13:cy+13,cx-half-1:cx+half+1] = (255,248,225,255)
        rgba[cy-11:cy+11,cx-half+1:cx+half-1] = (29,50,59,255)
        for j,ch in enumerate(text):
            dx,dy = cx - len(text)*5 + 1 + j*10, cy - 6
            for s in digits[int(ch)]:
                x0,y0,x1,y1 = bars[int(s)]
                rgba[dy+y0:dy+y1,dx+x0:dx+x1] = (255,202,83,255)
        item['badge'] = [cx/w,cy/h]
    return base64.b64encode(bridge.png_bytes(w,h,rgba[::-1].tobytes())).decode('ascii')


def inset(area,region,frame):
    """显示截图全幅，扣除左工具栏、右侧边栏占用的区域。坐标原点为三维窗口左下。"""
    left,right=12,region.width-12
    for part in area.regions:
        if part.type=='UI' and part.width>1:
            right=min(right,part.x-region.x-10)
        elif part.type=='TOOLS' and part.width>1:
            left=max(left,part.x-region.x+part.width+10)
    height=region.height
    width=max(1,right-left)
    w,h=frame.capture['width'],frame.capture['height']
    ratio=min(width/w,max(1,height-54)/h)
    return int(left+(width-w*ratio)/2),int((height-h*ratio)/2),int(w*ratio),int(h*ratio)


def candidates(doc,obs,r,ids):
    frame = engine()
    window,area,region,space = require(frame,doc,obs,r)
    w,h = frame.capture['width'],frame.capture['height']
    if min(w,h)<40:
        raise ValueError('请放大三维窗口后重新截图')
    with bpy.context.temp_override(window=window,area=area,region=region):
        owners = pixel_owners(list(pieces(doc,obs,space)),matrix(frame),w,h,[0,0,1,1])
    choices = []
    for key in ids:
        pixels = owners.get(key,[])
        if not pixels:
            continue
        yy,xx = np.divmod(np.asarray(pixels),w)
        i = np.argmin((yy-yy.mean())**2 + (xx-xx.mean())**2)
        x,y = int(xx[i]),int(yy[i])
        choices.append(dict(uid=key, name=obs[key].name, pixel=[x,y], xy=[(x+.5)/w,(y+.5)/h]))
    if not choices:
        raise ValueError('候选件全部被遮挡或不在画面里，请换角度再截')
    choices.sort(key=lambda row:tuple(row['pixel']))
    for i,row in enumerate(choices,1):
        row['number'] = i
    png = _badges(frame,choices)
    left,bottom,width,height=inset(area,region,frame)
    for row in choices:
        x,y=row['badge']
        row['screen']=[(left+width*x)/region.width,1-(bottom+height*(1-y))/region.height]
    frame._qx_choices = choices
    return dict(choices=choices, png=png, width=w, height=h, seq=frame.sequence, sessionId=frame.session,
                invisible=[k for k in ids if k not in owners], message='在原图上点编号，或按数字选择')


def choose(doc,obs,r):
    frame = engine()
    require(frame,doc,obs,r)
    n = r.get('number')
    if type(n) is not int or not 1 <= n <= len(frame._qx_choices):
        raise ValueError('当前截图里没有这个编号')
    row = frame._qx_choices[n-1]
    result = pick(frame,doc,obs,dict(r,x=row['xy'][0],y=row['xy'][1]))
    if result['uid'] != row['uid']:
        raise ValueError('编号对应的零件已变，请重新编号')
    return result
