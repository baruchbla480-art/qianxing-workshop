"""全数检查原生整件与板件、店内陈设与围护的关系。仅作只读分析。"""
from __future__ import annotations
from collections import Counter
import numpy as np
from .checks import triangles
from .inspection import _clip_board
from .kit import world,tx


def count_contacts(rows,tolerance=.0004):
    if not 0<tolerance<=.0005:raise ValueError('不适用的穿入深度')
    keys=list(rows)
    objects=[k for k in keys if rows[k]['k']=='native' or rows[k]['g'] in {'inside','life','light','fitting'}]
    boards=[k for k in keys if rows[k]['k']=='box']
    if not boards or not objects:raise ValueError('缺少实际围护或陈设')
    meshes=dict(triangles(rows))
    low={k:v.min((0,1)) for k,v in meshes.items()}
    high={k:v.max((0,1)) for k,v in meshes.items()}
    mins=np.array([low[k] for k in boards])
    maxs=np.array([high[k] for k in boards])
    pairs=Counter()
    picked=Counter()
    contacts=[]
    soil=[]
    for key in objects:
        obj=rows[key]
        native=obj['k']=='native'
        pair_type='原生对板' if native else '陈设对围护'
        # 原生件全查。自建室内陈设只对墙、基础、檐、门窗或其他不同用途的陈设板检查。
        wanted=np.array([key!=k and (native or
                          (obj['o']!=rows[k]['o'] and rows[k]['g'] in
                           {'body','front','floor','inside','light','life','roof','porch','fitting'}))
                           for k in boards],bool)
        pairs[pair_type]+=int(wanted.sum())
        candidates=wanted & ((maxs>low[key]+tolerance)&(mins<high[key]-tolerance)).all(axis=1)
        picked[pair_type]+=int(candidates.sum())
        for i in np.flatnonzero(candidates):
            k=boards[i]
            extent=[]
            rec=_clip_board(obj,rows[k],meshes[key],tolerance,extent)
            if rec['ok']:continue
            rec['overlap_m']=(np.minimum(high[key],high[k])-np.maximum(low[key],low[k])).tolist()
            rec['limits']=[low[key].tolist(),high[key].tolist(),low[k].tolist(),high[k].tolist()]
            rec['cut_min']=np.min(extent,axis=0).tolist()
            rec['cut_max']=np.max(extent,axis=0).tolist()
            rec.update(owners=[obj['o'],rows[k]['o']],kinds=[obj['k'],rows[k]['k']])
            contacts.append(rec)
        if native and (key.startswith('land.bush.') or key in {'land.maple','land.sapling'}):
            # 取根部最低环，按草岸真实局部面核到每个点。只有叶片模型不作悬空判定。
            mass=world(rows['land.mass'])
            t=meshes[key].reshape(-1,3)
            foot=np.unique(t[t[:,2]<=t[:,2].min()+.00045].round(7),axis=0)
            below=tx(foot,np.linalg.inv(mass))
            topgap=(below[:,2]-.5)*np.linalg.norm(mass[:3,2])
            soil.append(dict(part=key,vertices=len(foot),inside=bool((abs(below[:,:2])<.5).all()),
                             minimum_m=float(topgap.min()),maximum_m=float(topgap.max())))
    return dict(objects=len(objects),native=sum(rows[i]['k']=='native' for i in objects),boards=len(boards),
                input_parts=len(rows),tolerance_m=tolerance,pairs=dict(pairs),clipped=dict(picked),
                contacts=contacts,roots=soil,skipped='自建同一构件内部及非长方体之间不适用此项。板内裁剪只测被检网格的面。')


def cutout_patch(row,board):
    """将触及檐沟的面裁出，结合原贴图检查交叠范围的所有可能双线性邻点。"""
    from io import BytesIO
    from PIL import Image
    from base64 import b64decode
    from .web import assets
    a=assets([row['a']])[str(row['a'])]
    data=b64decode(a['texture'].split(',')[1])
    from .safe import digest
    if digest(data)!=a['texture_sha256'] or not a.get('cutout'):raise ValueError('叶片图集变化或无裁切')
    tex=np.array(Image.open(BytesIO(data)).convert('RGBA'))[:,:,3]
    height,width=tex.shape
    xyz=tx(np.asarray(a['v']).reshape(-1,3),np.linalg.inv(world(board))@world(row))
    uv=np.asarray(a['uv']).reshape(-1,2)
    t=np.column_stack([xyz,uv])[np.asarray(a['tri']).reshape(-1,3)]
    touches=[]
    for idx in np.flatnonzero(np.all((t[:,:,:3].min(1)<.5)&(t[:,:,:3].max(1)>-.5),axis=1)):
        poly=list(t[idx])
        for i in range(3):
            for sign in (1,-1):
                if not poly:break
                back=poly[-1]
                w=back[i]*sign-.5
                new=[]
                for point in poly:
                    d=point[i]*sign-.5
                    if (d<=0)!=(w<=0):new.append(back+(point-back)*w/(w-d))
                    if d<=0:new.append(point)
                    back=point
                    w=d
                poly=new
        if len(poly)<3:continue
        poly=np.array(poly)
        texel=poly[:,3:]*[width,height]-.5
        lo=np.floor(texel.min(0)).astype(int)-1
        hi=np.ceil(texel.max(0)).astype(int)+1
        region=tex[np.ix_(np.arange(lo[1],hi[1]+1)%height,np.arange(lo[0],hi[0]+1)%width)]
        touches.append(dict(triangle=int(idx),uv=poly[:,3:].tolist(),alpha_max=int(region.max()),
                            texels=[lo.tolist(),hi.tolist()],vertices=tx(poly[:,:3],world(board)).round(7).tolist()))
    return dict(texture_sha256=a['texture_sha256'],dimensions=[width,height],touches=touches)


def review_shop(rows):
    """按结构与允许的嵌入量逐条归类。位置、尺寸越过范围即返回未归类。"""
    r=count_contacts(rows)
    def classify(hit):
        k,j=hit['ids']
        lo,hi,base,cap=hit['limits']
        x,y,z=hit['overlap_m']
        if j=='land.mass' and any(i['part']==k and i['inside'] and -.06<=i['minimum_m']<=0
                                   and i['maximum_m']<=.001 for i in r['roots']):
            return '根部进入土层'
        if k in {'counter.plinth','shelf.cabinet','side.board'} and j.startswith('floor.seam.') and z<=.00201:
            return '踢脚遮住木地板拼缝'
        if {k,j}=={'counter.top','order.ribbon.0'} and z<=.00101:
            return '封签下沿接进台面'
        if k.startswith('shelf.') and j.startswith('back.belt.') and y<=.038 and hi[1]<=cap[1]:
            return '后架靠墙压条'
        if k=='side.board' and j=='side.frieze.land.0' and x<=.046 and lo[0]>=base[0]:
            return '侧柜靠踢脚'
        if k=='side.worktop' and j=='wall.land' and x<=.020 and lo[0]>=base[0]:
            return '侧柜台面嵌入内墙'
        end_cut=min(hit['cut_max'][0]-lo[0],hi[0]-hit['cut_min'][0])
        if k=='light.cross' and end_cut<=.19 and (j in {'wall.land','water.head'} or
                j.startswith(('side.frieze.','roof.under.','roof.gable.'))):
            if j in {'wall.land','water.head'} and (lo[0]<base[0] if j=='wall.land' else hi[0]>cap[0]):return None
            return '灯梁两端榫接'
        if k=='land.maple' and j=='roof.gutter.L':
            m=cutout_patch(rows[k],rows[j])
            hit['texture_check']=m
            if m['touches'] and all(t['alpha_max']==0 for t in m['touches']):return '叶片透明留边'
        return None
    failed=[]
    for s in r['contacts']:
        label=classify(s)
        s['description']=label
        if label is None:failed.append(s['ids'])
    failed.extend([s['part'],'land.mass'] for s in r['roots']
                  if not s['inside'] or s['minimum_m']<-.06 or s['maximum_m']>.001)
    return dict(r,alerts=failed,reviewed=dict(Counter(s['description'] or '待查' for s in r['contacts'])),
                ok=bool(r['native'] and r['roots'] and not failed))
