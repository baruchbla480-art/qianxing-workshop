"""按实物做有来源的几何重组。保留手改、色界、开口、厚度及原生编号。"""
from __future__ import annotations

from collections import defaultdict,Counter
import math
import numpy as np

from .kit import tx,world
from .scene import model
from stage4_car.simplify import simplify_mesh
from stage4_native.contact import prism_matrix


def unchanged(s,key):
    info=s['info'][key]
    return not info['altered'] and not info['lock'] and not info['parent']


def safe_group(s,keys,*,palette=True):
    rows=[s['parts'][k] for k in keys]
    attrs=('g','o','solid','anchor','emission','water')+(('c',) if palette else ())
    return (all(unchanged(s,k) for k in keys) and
            len({tuple(r.get(f) for f in attrs) for r in rows})==1 and
            (not palette or len({s['info'][k]['mat'] for k in keys})==1))


def _restyle(row,key,newm,kind):
    r={k:v for k,v in row.items() if k not in ('v','f','a','native_prism')}
    r.update(i=key,k=kind,m=np.asarray(newm).ravel().tolist())
    return r


def add_prism(r,k,m):
    """显示几何按实测厚度，候选用 20001925 原生件并明确请求底色。"""
    o=_restyle(r,k,m,'mesh')
    o.update(native_prism=o['m'],v=[[x,y,z] for x in (-.05,.05) for y,z in ((0,0),(-2.7,0),(0,1.3))],
             f=[[0,1,2],[3,5,4],[0,3,4],[0,4,1],[1,4,5],[1,5,2],[2,5,3],[2,3,0]])
    return o


def _partition_triangle(a,b,c):
    """任意非退化三角形以最长边作底，沿高切成两块直角板。"""
    corners=np.asarray([a,b,c])
    distances=np.linalg.norm(corners-np.roll(corners,-1,axis=0),axis=1)
    j=np.argmax(distances)
    a,b,c=corners[[j,(j+1)%3,(j+2)%3]]
    foot=a+(b-a)*((c-a)@(b-a))/((b-a)@(b-a))
    return [(foot,t-foot,c-foot) for t in (a,b) if np.linalg.norm(t-foot)>1.e-7]


def solid_plate(row):
    """按实际两个端面、平行侧边和局部厚度识别有厚度的挤出件。"""
    vs=tx(row['v'],world(row));n=len(vs)//2
    faces=np.asarray(row['f'])
    delta=vs[n:]-vs[:n]
    gap=np.linalg.norm(delta[0])
    if (gap<1.e-6 or not np.allclose(delta,delta[0],atol=1.e-7,rtol=0)
        or not np.allclose((vs[:n]-vs[0])@delta[0],0,atol=1.e-7,rtol=0)):return []
    front=faces[np.all(faces<n,axis=1)]
    back=faces[np.all(faces>=n,axis=1)]-n
    if len(front)!=n-2 or not np.array_equal(front,back[:,[0,2,1]]):return []
    mid=(vs[:n]+vs[n:])*.5
    pieces=[];target=0.;actual=0.
    for a,b,c in mid[front]:
        target+=np.linalg.norm(np.cross(b-a,c-a))*.5
        for o,u,v in _partition_triangle(a,b,c):
            actual+=np.linalg.norm(np.cross(u,v))*.5
            pieces.append(add_prism(row,row['i']+'~'+str(len(pieces)),prism_matrix(o,u,v,gap)))
    if abs(actual-target)>1.e-8:raise ValueError('分片不能还原原截面。'+row['i'])
    return pieces


def gable(rows,links,s,keys):
    """将一排同材质、同厚度、共底的斜顶梯形，分成连续矩形底板和逐段斜顶。"""
    if len(keys)<2 or not safe_group(s,keys):return None
    first=rows[keys[0]];base=world(first);segments=[];bottom=None;thickness=None
    group=keys[0].rsplit('.',1)[0]+'.'+keys[0].split('.')[-1][0]
    outputs={};dest={};before=0.;after=0.
    for k in keys:
        r=rows[k]
        if r['k']!='mesh' or len(r['v'])!=8 or r['f']!=first['f'] or not np.array_equal(world(r),base):return None
        v=np.asarray(r['v']);a,b=v[0,0],v[1,0];h0,h1=v[3,2],v[2,2]
        hmin=min(h0,h1)
        if bottom is None:bottom=v[0,2];thickness=v[4,1]-v[0,1]
        if (a>=b or hmin<=bottom or h0==h1 or
            not np.allclose(v,[[x,y,z] for y in (-thickness/2,thickness/2)
                                for x,z in ((a,bottom),(b,bottom),(b,h1),(a,h0))],atol=1.e-8,rtol=0) or
            (segments and (a!=segments[-1][2] or h0!=segments[-1][4]))):return None
        segments.append((k,a,b,h0,h1,hmin))
        high,low=(a,b) if h0>h1 else (b,a)
        x,y,z=tx([[high,0,hmin],[low,0,hmin],[high,0,max(h0,h1)]],base)
        name=k+'~rise'
        outputs[name]=add_prism(r,name,prism_matrix(x,y-x,z-x,thickness))
        dest[name]=[k]
        before+=(b-a)*(.5*(h0+h1)-bottom)
        after+=(b-a)*.5*abs(h1-h0)
    last=bottom;bands=sorted({g[5] for g in segments})
    for j,z in enumerate(bands):
        spans=[g for g in segments if g[5]>=z]
        if any(a[2]!=b[1] for a,b in zip(spans,spans[1:])):return None
        a,b=spans[0][1],spans[-1][2]
        local=np.diag([b-a,thickness,z-last,1.]);local[:3,3]=[(a+b)*.5,0,(z+last)*.5]
        name=group+'~base'+str(j)
        outputs[name]=_restyle(first,name,base@local,'box')
        dest[name]=[g[0] for g in spans]
        after+=(b-a)*(z-last);last=z
    if abs(before-after)>1.e-7:raise ValueError('山面重组的截面面积改变')
    for k in keys:del rows[k],links[k]
    rows.update(outputs);links.update(dest)
    return dict(keys=keys,outputs=list(outputs),area_before=before,area_after=after,thickness=thickness)


def combine_rails(rows,links,s):
    # 只合并同一根扶手下连续、接触、共轴的长方体段。门洞两边不跨空隙。
    lines=defaultdict(list)
    for k,r in sorted(rows.items()):
        if k.startswith('rail.') and r['k']=='box' and ('.rail.' in k or '.top.' in k):
            lines[k.rsplit('.',1)[0]].append(k)
    pairs=[]
    for group,keys in lines.items():
        run=[]
        def flush():
            if len(run)<2:return
            name=group+'~'+run[0].split('.')[-1]
            if not safe_group(s,run):return
            m=world(rows[run[0]]);b=world(rows[run[-1]])
            a=m[:3,3]-m[:3,2]*.5;end=b[:3,3]+b[:3,2]*.5
            m[:3,2]=end-a;m[:3,3]=(a+end)*.5
            rows[name]=_restyle(rows[run[0]],name,m,'box')
            links[name]=run.copy()
            pairs.append(dict(from_parts=run.copy(),to=name))
            for k in run:del rows[k],links[k]
        for k in sorted(keys,key=lambda n:int(n.rsplit('.',1)[1])):
            if run:
                a,b=world(rows[run[-1]]),world(rows[k])
                if (np.linalg.norm(a[:3,3]+a[:3,2]*.5-b[:3,3]+b[:3,2]*.5)>2.e-6 or
                    not np.allclose(a[:3,:2],b[:3,:2],atol=1e-7,rtol=0) or
                    np.linalg.norm(np.cross(a[:3,2],b[:3,2]))>1.e-6 or a[:3,2]@b[:3,2]<=0):
                    flush();run=[]
            run.append(k)
        flush()
    return pairs


def coarsen(s,rows,links,level):
    """按用途替换可见的轮廓线。每段保留自己的来源，手改整圈保留。"""
    log=[]
    p=s['p']
    if p['code']!='A' or p['detail']!='near':return log
    lod=model(dict(p,detail='light',sign_detail='near' if level=='sign' else 'light'))
    families=defaultdict(list)
    for k in rows:
        if k.startswith('roof.roll.') or (level!='sign' and k.startswith(('sign.rim.','sign.fillet.','sign.handle.'))):
            families[k.rsplit('.',1)[0]].append(k)
    for family,items in sorted(families.items()):
        keys=sorted(items)
        if not safe_group(s,keys,palette=False):
            log.append(dict(section=family,kept='含手改或保护，保留整组'))
            continue
        if family.startswith('roof.roll.'):
            # 留下交替的主次瓦垄及整齐的边垄，不在两色之间合面。
            keep=keys[::2]
            for j,k in enumerate(keys):
                if k not in keep:
                    dest=keys[j-1]
                    links[dest].append(k)
                    del rows[k],links[k]
            loss='瓦垄间距加倍，消去间隔的一道细垄'
        else:
            keep=sorted(k for k in lod if k.rsplit('.',1)[0]==family)
            if len(keep)*2!=len(keys):raise ValueError('无法匹配招牌段数。'+family)
            for k in keys:del rows[k],links[k]
            for i,k in enumerate(keep):
                rows[k]=lod[k];links[k]=keys[i*2:i*2+2]
            loss='圆弧分段减半，边缘折角增加'
        log.append(dict(section=family,before=len(keys),after=len(keep),loss=loss))
    return log


def overlap_joins(source,rows):
    """双面薄片在贴合面多出一层。只把相邻的暗接缝各送进两毫米，端梢、材质和挑角原样保留。"""
    adjusted={}
    def grow(k,axis,start,end,neighbors):
        if k not in rows or rows[k]['k']!='box':return
        if not all(j in rows and unchanged(source,j) for j in [k,*neighbors]):return
        m=world(rows[k]);v=m[:3,axis].copy()
        n=v/np.linalg.norm(v)
        m[:3,axis]+=n*(start+end)
        m[:3,3]+=.5*n*(end-start)
        rows[k]=dict(rows[k],m=m.ravel().tolist())
        adjusted[k]=dict(local_axis=axis,join_start_m=start,join_end_m=end,neighbors=neighbors)
    for n in ('front','back'):
        wings=['roof.wing.'+n+'.'+a for a in 'LR']
        for j in (1,2,3,4):
            grow(f'roof.deck.{n}.{j}',0,.002,.002,wings)
        for side,wing in zip('LR',wings):
            grow(f'roof.verge.{n}.{side}.2',2,0,.002,[wing])
            for j in (3,4):grow(f'roof.tip.{n}.{side}.{j}',2,.002,0,[wing])
    return adjusted


def arrange(source,level):
    if level not in ('raw','near','light','sign'):raise ValueError('未知的拼法')
    rows=dict(source['parts']);links={k:[k] for k in rows}
    log={'input_objects':len(rows),'input_mesh_triangles':sum(len(r.get('f',[])) for r in rows.values()),
         'lod':[],'solid_plates':{},'gable':[],'curved':{},'rails':[]}
    if level!='raw':
        if level in ('light','sign'):
            from .distant import tier
            log['lod']=coarsen(source,rows,links,level)
            log['distant']=tier(source,rows,links,safe_group)
        if level=='near' and source['p']['code']=='A':
            log['internal_joins']=overlap_joins(source,rows)
        log['rails']=combine_rails(rows,links,source)
        for side in 'LR':
            keys=sorted(k for k in rows if k.startswith('roof.gable.'+side))
            data=gable(rows,links,source,keys)
            if data:log['gable'].append(data)
        for k,r in list(rows.items()):
            if r['k']!='mesh' or '~' in k or not unchanged(source,k):continue
            if k.startswith('scroll.peak.') or k in ('sign.cup','sign.leaf','roof.gable.front','roof.gable.back','roof.vane.flag'):
                pieces=solid_plate(r)
                if not pieces:continue
                del rows[k],links[k]
                for o in pieces:
                    rows[o['i']]=o
                    links[o['i']]=[k]
                log['solid_plates'][k]=dict(triangles=len(r['f']),prisms=len(pieces))
            elif k.startswith('roof.wing.') and len(r['v'])==16:
                # 顶部和两端截面全部锁住，只微调下侧被封檐木遮住的内部棱。
                v=tx(r['v'],world(r));f=np.asarray(r['f'])
                fixed=[i for i in range(len(v)) if i not in (7,11)]
                nv,nf,stats=simplify_mesh(v,f,tolerance_mm=6.2,max_angle=12,locked=fixed)
                log['curved'][k]=stats
                if stats['pieces_after']<stats['pieces_before']:
                    if not np.array_equal(nv[fixed],v[fixed]):raise AssertionError('越过挑角保护范围')
                    rows[k]=dict(r,v=nv.tolist(),f=nf.tolist(),m=np.eye(4).ravel().tolist())
    log.update(request_rows=len(rows),mesh_triangles=sum(len(r.get('f',[])) for r in rows.values() if not r.get('native_prism')),
               pieces_by_shape=dict(Counter('prism' if 'native_prism' in r else r['k'] for r in rows.values())))
    return rows,links,log
