"""BuildingTools multigroup/window 与 Atrium 分墙。米制，X 横 Z 高，朝 -Y。
以有向环带代替依赖编辑模式和选面顺序的 BMesh 挤出，保持编号可追溯。
"""
import math
import numpy as np


def expand(pattern,width,height,frame,options):
    from .structure import number
    if not isinstance(pattern,str) or not 1<=len(pattern)<=64 or set(pattern)-set('dwo'):
        raise ValueError('混排用 d 门、w 方窗、o 圆窗，最多 64 个')
    if not isinstance(options,dict) or set(options)-{'gap','margin','sill','head','segments','recess'}:
        raise ValueError('请核对混排参数')
    margin=number(options.get('margin',.3),0)
    gap=number(options.get('gap',frame*2),0)
    span=(width-2*margin-gap*(len(pattern)-1))/len(pattern)
    sill=number(options.get('sill',.85),0)
    head=number(options.get('head',min(height-.15,2.2)))
    if span<=2*frame or head>height or (set(pattern)-{'d'} and head-sill<=2*frame):
        raise ValueError('门窗混排后净宽或净高不够')
    rows=[]
    for i,c in enumerate(pattern):
        low=0 if c=='d' else sill
        row=dict(id='bay'+str(i+1),kind={'d':'door','o':'circle','w':'window'}[c],
                 width=span,height=head-low,offset=(i-(len(pattern)-1)/2)*(span+gap),sill_height=low)
        if c=='o':row['segments']=options.get('segments',32)
        if 'recess' in options:row['recess']=options['recess']
        rows.append(row)
    return rows


def annulus(outer,inner,depth):
    # 在 XZ 平面逆时针。外圈、内圈共用对应点，三角形拼角允许内外圈相切。
    from .structure import number
    number(depth)
    count=len(outer)
    v=[];f=[];index={}
    def vertex(pt,y):
        key=(round(float(pt[0]),10),y,round(float(pt[1]),10))
        if key not in index:index[key]=len(v);v.append(key)
        return index[key]
    def polygon(points):
        ids=list(dict.fromkeys(points))
        if len(ids)>=3:f.append(ids)
    def pair(i,j,y):return [vertex(p,y) for p in (outer[i],outer[j],inner[j],inner[i])]
    for i in range(count):
        j=(i+1)%count
        a,b=pair(i,j,-depth/2),pair(i,j,depth/2)
        polygon(a);polygon(b[::-1])
        polygon([a[1],a[0],b[0],b[1]])
        polygon([a[3],a[2],b[2],b[3]])
    return np.array(v),f


def fit(rows,info,details,depth,params):
    by_id={op['id']:op for op in info['openings']}
    for uid,(circle,segments,recess) in details.items():
        if uid not in by_id:raise ValueError('带圆框或内凹的窗需锁定后再自动重排')
        op=by_id[uid]
        frames=[r for r in rows if r['name'].startswith(uid+'_') and r['role']!='wall' and
                r['name'][len(uid)+1:].split('_')[0] in ('Lintel','JambL','JambR','MullionV','MullionH','Sill')]
        for r in frames:r['location'][1]+=recess
        op['recess']=recess
        if not circle:continue
        op.update(kind='circle',segments=segments)
        for r in frames:rows.remove(r)
        w,h=op['width']/2,op['height']/2
        radius=min(w,h)
        # 各角都插入一个采样点，即使宽高不同也不切掉墙角。
        theta={round(i*2*math.pi/segments,12) for i in range(segments)}
        theta.update(round(math.atan2(y,x)%(2*math.pi),12) for x in (-w,w) for y in (-h,h))
        unit=np.array([[math.cos(a),math.sin(a)] for a in sorted(theta)])
        outer=unit/np.max(abs(unit)/[w,h],axis=1)[:,None]
        ring=unit*radius
        center=[op['offset'],0,op['sill_height']+h]
        rows.append(dict(name=uid+'_Reveal',role='wall',location=center,geometry=annulus(outer,ring,depth)))
        if params.get('add_frames',True):
            inner=radius-params.get('frame_width',.08)
            if inner<=0:raise ValueError('圆窗框过厚')
            rows.append(dict(name=uid+'_Ring',role='window_frame',location=[center[0],recess,center[2]],
                             geometry=annulus(ring,unit*inner,depth+params.get('frame_depth_extra',.04))))
    return rows


def hip(width,depth,base_z,roof_height=1.6,eave_outset=.45,slab_thickness=.18,double_layer_eaves=True,**extra):
    """四片斜板按共用屋脊和角脊裁边。纵向等厚，方形屋面收于一点。"""
    if extra:raise ValueError('四坡屋面参数不支持 '+str(list(extra)))
    x,y=width/2+eave_outset,depth/2+eave_outset
    z=base_z+slab_thickness
    corners=[(-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)]
    ridge=[(math.copysign(max(0,x-y),a),math.copysign(max(0,y-x),b),z+roof_height) for a,b,_ in corners]
    rows=[]
    if double_layer_eaves:rows.append(dict(name='Soffit',role='roof_soffit',location=[0,0,base_z-slab_thickness*.4],size=[2*x,2*y,slab_thickness*.8]))
    for i in range(4):
        j=(i+1)%4
        top=list(dict.fromkeys((corners[i],corners[j],ridge[j],ridge[i])))
        n=len(top)
        v=np.vstack((top,np.array(top)-[0,0,slab_thickness]))
        faces=[list(range(n)),list(reversed(range(n,2*n)))]
        for a in range(n):
            b=(a+1)%n
            faces.append([b,a,a+n,b+n])
        rows.append(dict(name='Hip_'+str(i),role='roof',location=[0,0,0],geometry=(v,faces)))
    return rows
