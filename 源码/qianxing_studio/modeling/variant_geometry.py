"""Pascal 的图为 X、Z 平面，工坊用 X、-Z、Y。此处只负责将变体部件转成可改的白模。"""
from collections import defaultdict
from functools import lru_cache
import math
import numpy as np
from ..vendor.pascal.runtime import Worker
from ..project.migrate.v1.parametric import _compile_wall_opening

RUNNER=Worker('variants.mjs')
KIND={'wall-thickness':'墙厚','wall-height':'墙高','room-proportions':'房间比例','open-plan':'开敞',
      'door-positions':'门位置','fence-style':'栏杆式样','zone-labels':'房间名称'}
SLOTS=dict(posts='栏柱',infill='栏板',base='栏座',rail='横栏')
TONES=dict(posts='#75402D',infill='#B87444',base='#675448',rail='#A25836')


def number(value,label):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError(label+' 需要有限数值')
    return float(value)


def planar(point):
    if not isinstance(point,(list,tuple)) or len(point)!=2:raise ValueError('需要平面上两个坐标')
    return np.array([number(point[0],'横向位置'),-number(point[1],'纵深位置')])


def frame(n):
    start,end=planar(n.get('start')),planar(n.get('end'))
    dx,dy=end-start
    length=math.hypot(dx,dy)
    if length<1.e-5:raise ValueError(f"{n.get('name') or n['id']} 两端重合")
    return start,length,math.atan2(dy,dx)


def position(start,angle,along,across,z):
    c,s=math.cos(angle),math.sin(angle)
    return [float(start[0]+along*c-across*s),float(start[1]+along*s+across*c),float(z)]


def box(title,xyz,dim,angle,tone,role,kind='box',rotation=None):
    if min(dim)<1.e-7 or not all(map(math.isfinite,dim)):raise ValueError(title+' 尺寸无效')
    return dict(cmd='create',kind=kind,name=title,position=list(map(float,xyz)),size=list(map(float,dim)),
                color=tone,rotation=rotation if rotation is not None else [0,0,math.degrees(angle)],role=role)


def _wedge(title,p,leg_y,leg_z,thickness,tone,role,*,outward=None):
    """直角片的直角点是物体支点，沿 −Y 和 +Z 走。法向厚度按 X 轴。"""
    from mathutils import Matrix
    y,z=-np.array(leg_y,dtype=float),np.array(leg_z,dtype=float)
    a,b=np.linalg.norm(y),np.linalg.norm(z)
    if min(a,b,thickness)<1.e-7:raise ValueError(title+' 尖角已经退化')
    y,z=y/a,z/b
    if abs(y@z)>1.e-4:raise ValueError('直角片两腿不垂直')
    x=np.cross(y,z)
    origin=np.array(p,dtype=float)
    if outward is not None:
        origin-=x*math.copysign(.5*thickness,float(x@outward))
    e=Matrix(np.column_stack((x,y,z)).tolist()).to_euler('XYZ')
    return box(title,origin,(thickness,a,b),0,tone,role,'triangle_patch',list(map(math.degrees,e)))


def _cap(name,points,tone,role):
    tip=points[np.argmax(points[:,2])]
    low=points[points[:,2]<tip[2]-1.e-6]
    corners=low[np.linalg.norm(low[:,:2]-tip[:2],axis=1)>1.e-5]
    if len(corners)!=4:raise ValueError(name+' 方帽底面轮廓异常')
    corners=sorted(corners,key=lambda v:math.atan2(v[1]-tip[1],v[0]-tip[0]))
    center=(sum(corners)+tip)*.2
    for a,b in zip(corners,corners[1:]+corners[:1]):
        mid=(a+b)*.5
        for leg in (a,b):
            yield _wedge(name,mid,leg-mid,tip-mid,.002,tone,role,outward=mid-center)
    axis=corners[1]-corners[0]
    c=sum(corners)/4
    c[2]+=.001
    side=math.hypot(*axis[:2])
    yield box(name,c,[side,side,.002],math.atan2(axis[1],axis[0]),tone,role)


def _infill(name,values,start,angle,tone,role):
    """用上游实际截面分段。斜切、圆头和尖头都直接取它的折点。"""
    low=np.min(values,axis=0)
    high=np.max(values,axis=0)
    depth=high[1]-low[1]
    y=(low[1]+high[1])*.5
    xs=sorted({round(x,6) for x in values[:,0]})
    ridge=[(x,float(np.max(values[np.abs(values[:,0]-x)<1.e-6,2]))) for x in xs]
    for (a,h),(b,k) in zip(ridge,ridge[1:]):
        top=min(h,k)
        base=position(start,angle,(a+b)/2,y,(low[2]+top)/2)
        yield box(name,base,[b-a,depth,top-low[2]],angle,tone,role)
        if abs(h-k)>1.e-6:
            p=np.asarray(position(start,angle,a if h>k else b,y,top))
            q=np.asarray(position(start,angle,b if h>k else a,y,top))
            yield _wedge(name,p,q-p,[0.,0.,abs(h-k)],depth,tone,role)


def fence(n):
    start,length,angle=frame(n)
    if n.get('path') or abs(n.get('curveOffset',0))>1.e-7:
        raise ValueError('曲线栏杆需沿曲线布置，请保留原路径')
    if length>5000:raise ValueError('围栏超过 5000 米，请分段')
    for key in ('postSpacing','picketSpacing','postSize','height','thickness'):
        if key in n and number(n[key],key)<=0:raise ValueError(key+' 需要大于零')
    data=RUNNER.call(dict(action='fence',fence=n))
    c,s=math.cos(angle),math.sin(angle)
    matrix=np.array([[c,-s,0],[s,c,0],[0,0,1.]])
    runs=defaultdict(list)
    for part in data['parts']:
        slot=part['slot']
        tone=n.get('colors',{}).get(slot,n.get('color',TONES[slot]))
        role='fence.'+slot
        name=SLOTS[slot]
        pts=np.asarray(part['points'],dtype=float)[:,[0,2,1]]*[1,-1,1]
        if part.get('shape')=='pyramid':
            yield from _cap(name,pts,tone,role)
            continue
        local=(pts-[*start,0]) @ matrix
        low,high=local.min(axis=0),local.max(axis=0)
        if np.max(np.minimum(np.abs(local-low),np.abs(local-high)))>1.e-5:
            if part.get('shape')=='picket':
                yield from _infill(name,local,start,angle,tone,role)
                continue
            raise ValueError(name+' 不是沿栏线的长方体，请保留原形状')
        runs[(slot,tone,*np.round(low[1:],5),*np.round(high[1:],5))].append((low,high))
    # 仅合并同一材质槽连续且端面重合的分段。保留独竖杆和间隙。
    for (slot,tone,*_),items in runs.items():
        spans=[]
        for low,high in sorted(items,key=lambda item:item[0][0]):
            if spans and abs(low[0]-spans[-1][1][0])<2.e-6 and np.allclose(
                    [low[1:],high[1:]],[spans[-1][0][1:],spans[-1][1][1:]],rtol=0.,atol=2.e-6):
                spans[-1][1][0]=high[0]
            else:spans.append((low,high))
        for low,high in spans:
            center=(low+high)*.5
            yield box(SLOTS[slot],position(start,angle,*center),high-low,angle,tone,'fence.'+slot)


def wall(n,doors):
    start,length,angle=frame(n)
    title=n.get('name') or '墙'
    height=number(n.get('height',2.7),'墙高')
    thickness=number(n.get('thickness',.2),'墙厚')
    color=n.get('color','#E8D2AB')
    if not doors:
        yield box(title,position(start,angle,length/2,0,height/2),(length,thickness,height),angle,color,'wall')
        return
    holes=[]
    for d in doors:
        t=d.get('wallT')
        center=number(d.get('position',[length/2])[0],'门心') if t is None else number(t,'门心比例')*length
        width=number(d.get('width',1.),'门宽')
        h=number(d.get('height',2.05),'门高')
        if width<=0 or h<=0:raise ValueError('门洞宽高必须为正数')
        holes.append((center-width/2,center+width/2,h,d))
    holes.sort(key=lambda row:row[0])
    splits=[0.]
    for current,following in zip(holes,holes[1:]):
        if following[0]-current[1]<.04:
            raise ValueError(f"{title} 两扇门间仅余 {following[0]-current[1]:.3f} 米，请调整门距或减少门数")
        splits.append((current[1]+following[0])/2)
    splits.append(length)
    for i,(a,b,h,d) in enumerate(holes):
        lo,hi=splits[i],splits[i+1]
        center=(lo+hi)/2
        trim=number(d.get('frameThickness',.055),'门框宽度')
        params=dict(width=hi-lo,height=height,thickness=thickness,opening_width=b-a,opening_height=h,
                min_pier_width=.02,opening_offset_x=(a+b)/2-center,add_frame=trim>0,frame_width=trim,
                frame_depth=thickness+.04)
        compiled=_compile_wall_opening(dict(id=n['id'],name=title,params=params),n['id'],n['id'],np.eye(4),
                        part_prefix=d['id']+'.',template_id=None,part_overrides={},openings_out=[])
        for p in compiled:
            x,y,z=p.position
            dims=[p.scale[j]*p.unit_size[j] for j in (0,2,1)]
            frame_part='frame' in p.semantic_role
            yield box('门套' if frame_part else title,position(start,angle,center+x,-z,y),
                     dims,angle,d.get('frameColor','#824032') if frame_part else color,p.semantic_role)


def members(graph):
    nodes=graph['nodes']
    doors=defaultdict(list)
    for node in nodes.values():
        if node['type']=='door':
            host=node.get('wallId',node.get('parentId'))
            if host not in nodes or nodes[host]['type']!='wall':raise ValueError('门没有对应的墙')
            doors[host].append(node)
    for uid,n in nodes.items():
        if n['type']=='wall':generator=wall(n,doors[uid])
        elif n['type']=='fence':generator=fence(n)
        elif n['type'] in ('zone','level','building','site','door'):continue
        else:raise ValueError(f"{n['type']} 不能由墙、门和围栏生成器展开，请单独放置")
        level=number(n.get('baseElevation',0),'底面高')
        for i,op in enumerate(generator):
            op['position'][2]+=level
            op.update(params=dict(variant_node=uid,variant_piece=i,variant_role=n['type']))
            yield op
