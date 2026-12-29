# 2026-12-26 主对话从雪松舟型线与卷边浴缸接入。改用本项目构件、身份与双读结果。
"""直接查每片 20001925 的六个角、八个面。与合并中面后的型值检查分开。"""
from collections import Counter
import numpy as np
from stage4.kit import tx,geometry,world
from .hull import _rays,_transform

def _check(a,reason):
    if not a:raise ValueError(reason)

def aperture(tris,x,y):
    """只看固定 x 截面所有三角面的竖向投影。给出经过 y 的未覆盖开区间长度。"""
    left=-np.inf;right=np.inf
    take=(tris[:,:,0].min(axis=1)<=x)&(tris[:,:,0].max(axis=1)>=x)
    for tri in tris[take]:
        cuts=[]
        for a,b in zip(tri,np.roll(tri,-1,axis=0)):
            if (a[0]<=x<=b[0]) or (b[0]<=x<=a[0]):
                dx=b[0]-a[0]
                if dx==0:cuts.extend([a[1],b[1]])
                else:cuts.append(a[1]+(b[1]-a[1])*(x-a[0])/dx)
        if cuts:
            lo,hi=min(cuts),max(cuts)
            if lo<=y<=hi:return 0.
            if hi<y:left=max(left,hi)
            if lo>y:right=min(right,lo)
    _check(np.isfinite([left,right]).all(),'底盖旁找不到两侧实物')
    return float((right-left)*1000)

def verify(p,original,expanded):
    inv=np.linalg.inv(_transform(p))
    def parts(rows,live=False):
        faces=[];labels=[];widths=[]
        for r in rows:
            v,f=geometry(r)
            name=r.get('from_id',r['i']).removeprefix(p['name']+'.')
            a=tx(v,inv@world(r));t=a[np.asarray(f)]
            if live and name.startswith('skin.'):
                _check(r.get('from_id') and r.get('gia') and 'native_prism' in r and a.shape==(6,3) and len(t)==8,'缺分片实物 '+name)
                widths.extend(np.linalg.norm(a[3:]-a[:3],axis=1)*1000)
            faces.append(t);labels.extend([name]*len(t))
        return np.vstack(faces),np.array(labels),np.asarray(widths)
    src,srcid,_=parts(original)
    dst,dstid,width=parts(expanded,True)
    _check(len(width) and np.max(np.abs(width-.1))<.0001,'单片实厚与本批 0.1 mm 转换规格不符')
    def outer(faces,labels):
        pts=faces[np.isin(labels,['skin.bottom','skin.flank','skin.rise'])].reshape(-1,3)
        return np.stack((pts.min(axis=0),pts.max(axis=0)))*1000
    env0,env1=outer(src,srcid),outer(dst,dstid)
    err=float(np.abs(env1-env0).max())
    _check(err<.052,'外轮廓超过半片厚和 0.002 mm 量化余量')
    # 预先固定舱口中央的矩形网格。按实际第一命中区分正常座板、横撑、桨、排水盖与无遮挡内底。
    h=2+max(env0[1,2],env1[1,2])/1000
    origins=[((u-.5)*p['length'],v*p['beam'],h)
             for u in np.linspace(.1783,.8221,29) for v in np.linspace(-.1367,.1335,11)]
    down=[[0.,0.,-1.]]*len(origins)
    def hits(faces,ids):
        pairs=_rays(faces,origins,down)
        _check(all(np.isfinite(v) for v,j in pairs),'舱底有贯穿缺片')
        return np.array([v for v,j in pairs]),np.array([ids[j] for v,j in pairs])
    ds,ls=hits(src,srcid);de,le=hits(dst,dstid)
    clear=ls=='skin.floor'
    _check(clear.sum()>0,'样线未覆盖开放舱底')
    _check(all(le[clear]=='skin.floor'),'有实际薄片或附件挡住原来露出的内底')
    delta=float(np.abs(ds[clear]-de[clear]).max()*1000)
    _check(delta<.15,'内底第一命中的距离变化超过 0.15 mm')
    df=np.array([v for v,j in _rays(dst[dstid=='skin.bottom'],np.asarray(origins)[clear],np.asarray(down)[clear])])
    gap=(df-de[clear])*1000
    _check(np.isfinite(gap).all() and gap.min()>1,'内外底缺片或过近')
    # 单独量脚颈到外底、排水盖到内底实际表面的压入量。接触配方定位在中面，薄片各向外伸半厚。
    contact={};drain={}
    if p['form']=='bath':
        for r in expanded:
            key=r['i'].removeprefix(p['name']+'.')
            if not (key.endswith('.neck') or key=='drain.ring'):continue
            mat=inv@world(r)
            x,y=mat[:2,3]
            v=tx(geometry(r)[0],mat)
            if key=='drain.ring':
                floor=dst[dstid=='skin.floor']
                # 中点另列，不用旁边的样线冒充中点。环盖柱面下抽测 32 点，半径 35 mm。
                a=np.arange(32)*np.pi/16+.029
                samples=[[x,y,h]]+[[x+.035*np.cos(t),y+.035*np.sin(t),h] for t in a]
                ds=np.asarray([d for d,j in _rays(floor,samples,[[0,0,-1]]*len(samples))])
                ok=np.isfinite(ds)
                gapx=aperture(floor,x,y)
                _check(ok[1:].all(),'盖板承托圈有未命中点')
                depths=(h-ds[1:]-v[:,2].min())*1000
                _check(np.max(np.abs(depths-.05))<.002,'盖板承托圈接触量异常')
                drain=dict(center_hit=bool(ok[0]),center_gap_mm=gapx,
                           center_penetration_mm=float((h-ds[0]-v[:,2].min())*1000) if ok[0] else None,
                           ring_samples=len(depths),ring_min_mm=float(depths.min()),ring_max_mm=float(depths.max()))
                if p['floor_mode']=='span':
                    _check(ok[0] and gapx==0 and abs(drain['center_penetration_mm']-.05)<.002,'跨接平底在盖板中心仍有漏点')
                press=float(np.median(depths))*.001
            else:
                dist=_rays(dst[dstid=='skin.bottom'],[[x,y,0]],[[0,0,1]])[0][0]
                press=v[:,2].max()-dist
            _check(abs(press*1000-.05)<.002,'缸脚或底盖的实际接触量超差')
            contact[key]=float(press*1000)
        _check(len(contact)==5,'少了底盖或脚颈')
    return dict(pieces=len(width)//3,thickness_mm=[float(width.min()),float(width.max())],
        exterior_bounds_mm=env1.tolist(),exterior_span_mm=(env1[1]-env1[0]).tolist(),max_envelope_shift_mm=err,
        grid_rays=len(origins),source_clear=int(clear.sum()),live_clear=int((le=='skin.floor').sum()),
        blocked_originally_clear=int((le[clear]!='skin.floor').sum()),max_clear_depth_shift_mm=delta,
        vertical_separation_mm=[float(gap.min()),float(gap.max())],all_first_hits=dict(Counter(le.tolist())),
        insertion_mm=contact,drain_center_and_ring=drain,
        note='实物按 20001925 的六角八面核。竖直间距是两次首次命中的高差，不能当法向壁厚。脚取中心，盖取一圈的中值，盖中心是否命中单列。')
