"""独立拼装稿。在当前视图中按实物三角面判断可见，穿透只跳过遮挡。"""
import bpy
import numpy as np
import re
from ..protocol import PRIMITIVE_SPECS
from .reduce_plan import _triangles

def _viewport():
    area=getattr(bpy.context,'area',None)
    if not area or area.type!='VIEW_3D':
        area=next((a for a in getattr(bpy.context.screen,'areas',()) if a.type=='VIEW_3D'),None)
    if not area:raise ValueError('框选与可见选择需要打开三维视图')
    region=next(r for r in area.regions if r.type=='WINDOW')
    w,h=region.width,region.height
    if min(w,h)<2:raise ValueError('需要有尺寸的三维视图')
    return w,h,np.array(area.spaces.active.region_3d.perspective_matrix)

def _visible(objects,rect=None,through=False):
    if through and rect is None:return set(objects)
    w,h,matrix=_viewport()
    left,top,right,bottom=rect or (0,0,1,1)
    if through:
        inside=set()
        for key,ob in objects.items():
            x,y,z,d=matrix@np.asarray(ob.matrix_world)[:,3]
            if d>0 and -d<=z<=d and left<=(x/d+1)*.5<=right and top<=(1-y/d)*.5<=bottom:
                inside.add(key)
        return inside
    # The viewport uses bottom-up rows. Only allocate depth and owner for
    # pixels in the selection rectangle, before applying any shape/colour filter.
    lo=np.floor([left*w,(1-bottom)*h]).astype(int)
    hi=np.minimum([w,h],np.floor([right*w,(1-top)*h]).astype(int)+1)
    dims=tuple((hi-lo)[::-1])
    owner=np.full(dims,-1,np.int32)
    depth=np.full(dims,np.inf)
    keys=list(objects)
    for index,key in enumerate(keys):
        tri=_triangles(objects[key])
        ndc=tri@matrix[:,:3].T+matrix[:,3]
        if np.any((ndc[:,:,3]<=0).any(1)&(ndc[:,:,3]>0).any(1)):
            raise ValueError('镜头穿过零件，请拉远后重选')
        ndc=ndc[(ndc[:,:,3]>0).all(1)]
        uv=ndc[:,:,:3]/ndc[:,:,3:]
        uv[:,:,:2]=(uv[:,:,:2]+1)*[w/2,h/2]-.5
        for t in uv:
            x0,y0=np.maximum(lo,np.ceil(t[:,:2].min(0))).astype(int)
            x1,y1=np.minimum(hi,np.floor(t[:,:2].max(0))+1).astype(int)
            if x0>=x1 or y0>=y1:continue
            a,b,c=t
            b=b-a
            c=c-a
            det=b[0]*c[1]-b[1]*c[0]
            if abs(det)<1e-10:continue
            x=np.arange(x0,x1)[None,:]-a[0]
            for start in range(y0,y1,128):
                end=min(y1,start+128)
                y=np.arange(start,end)[:,None]-a[1]
                r=(x*c[1]-y*c[0])/det
                s=(y*b[0]-x*b[1])/det
                z=a[2]+r*b[2]+s*c[2]
                roi=np.s_[start-lo[1]:end-lo[1],x0-lo[0]:x1-lo[0]]
                ok=(r>=-1e-8)&(s>=-1e-8)&(r+s<=1.00000001)&(abs(z)<=1)&(z<depth[roi])
                depth[roi][ok]=z[ok]
                owner[roi][ok]=index
    return {keys[i] for i in np.unique(owner) if i>=0}

def choose(doc,obs,r):
    from ..commands import select
    if not doc.settings.get('qx_branch'):raise ValueError('请先另存可编辑拼装')
    objects={k:o for k,o in obs.items() if o.type=='MESH' and o.visible_get()}
    mode=r.get('by','shape')
    through=r.get('through',False)
    rect=r.get('rect')
    if type(through)!=bool:raise ValueError('穿透需要布尔值')
    if 'rect' in r and (not isinstance(rect,list) or len(rect)!=4 or
            not all(type(x) in (int,float) and 0<=x<=1 for x in rect) or
            rect[0]>=rect[2] or rect[1]>=rect[3]):
        raise ValueError('框选需要左上、右下四个 0 到 1 的坐标，范围不可为空')
    tolerance=r.get('tolerance',40 if mode=='custom' else 0)
    if type(tolerance) not in (int,float) or not 0<=tolerance<=442:raise ValueError('颜色容差为 0 到 442')
    current=r.get('id')
    if mode=='custom':
        if current is not None:raise ValueError('自定条件不需要参照编号')
        shape=r.get('shape','any')
        if not isinstance(shape,str) or shape not in PRIMITIVE_SPECS and shape not in ('any','triangle_patch'):
            raise ValueError('请选择一种基础体或不限形状')
        color=r.get('color')
        if 'color' in r and (not isinstance(color,str) or not re.fullmatch('#[0-9a-fA-F]{6}',color)):
            raise ValueError('颜色需要 #RRGGBB')
    else:
        if mode not in ('shape','color','both') or 'shape' in r or 'color' in r:
            raise ValueError('请按参照件选择，或使用自定条件')
        if not current:
            ob=bpy.context.view_layer.objects.active
            if ob and ob.select_get():current=ob.get('qx_id')
        if current not in objects or objects[current].hide_select:raise ValueError('先选中要对照的拼装件')
        ref=doc.parts[current]
        color=ref.appearance['color'] if mode!='shape' else None
    target=bytes.fromhex(color[1:]) if color else None
    def matches(p):
        if mode=='custom':
            if shape!='any' and shape!=p.shape:return False
        elif mode!='color' and (p.shape,p.prefab_id)!=(ref.shape,ref.prefab_id):return False
        if target is None:return True
        rgb=bytes.fromhex(p.appearance['color'][1:])
        return sum((a-b)**2 for a,b in zip(rgb,target))<=tolerance**2
    visible=_visible(objects,rect,through)
    ids=[k for k in objects if k in visible and not objects[k].hide_select and matches(doc.parts[k])]
    matched=ids
    hits=set(ids)
    old=[k for k,o in obs.items() if o.select_get()]
    if r.get('operation')=='add':ids=list(dict.fromkeys(old+ids))
    elif r.get('operation')=='remove':ids=[k for k in old if k not in hits]
    elif r.get('operation')=='invert':
        selected=set(old)
        ids=[k for k in old if k not in hits]+[k for k in ids if k not in selected]
    elif r.get('operation','replace')!='replace':raise ValueError('选择模式无效')
    result=select(obs,ids)
    return dict(result,reference=current,by=mode,through=through,matched=matched,message=f"已选 {len(result['selected'])} 件")
