"""直线净空、间距、配方范围和件数约束。只报告可行值，不擅自缩小或删件。"""
from math import floor,isfinite,hypot,ceil
from copy import deepcopy

MAX_PARTS=16_000


class LimitError(ValueError):
    def __init__(self,reason,feasible_range,alternatives,*,object_id=None):
        self.object_id=object_id
        self.feasible_range=feasible_range
        self.alternatives=alternatives
        super().__init__(' · '.join([reason,*alternatives]))

    def report(self):
        return dict(object_id=self.object_id,feasible_range=deepcopy(self.feasible_range),
                    alternatives=list(self.alternatives))


def capacity(total,kept=0,limit=MAX_PARTS,unit=1,*,title='本稿'):
    if total<=limit:return
    available=max(0,limit-kept)
    maximum=available//unit
    raise LimitError(f'{title}需要 {total:,} 件，上限 {limit:,} 件，超出 {total-limit:,} 件',
                     dict(max_total=limit,max_add=available,max_count=maximum,unit=unit,requested=total),
                     [f'现有 {kept:,} 件保留时，最多再放 {available:,} 件'+
                      (f'，每份 {unit} 件时能放 {maximum} 份' if unit>1 else ''),
                      '可把重复结构合并，或分区另存为多份稿'])


def scalar(value,name,*,positive=False,nonnegative=False):
    if type(value) not in (int,float) or not isfinite(value) or abs(value)>1.e9:
        raise ValueError(name+' 需要有限的普通数值')
    if positive and value<=0:raise ValueError(name+' 要大于零')
    if nonnegative and value<0:raise ValueError(name+' 不能为负')
    return float(value)


def check_budget(total,budget):
    if budget is None:return
    if type(budget)!=int or budget<0:raise ValueError('请用非负整数设置件数预算')
    if total>budget:
        raise LimitError(f'需要 {total} 件，超过预算 {total-budget} 件，未删除任何物体',
            dict(max_total=budget,requested=total,excess=total-budget),
            [f'当前最多导出 {budget} 件，可按分组拆开，或将预算调到 {total} 件'])


def bounded_value(current,requested,allowed,*,integer=False,digits=6):
    """已知可行起点到不可行端点间的单调约束。只返回再次执行也成功的值。"""
    if not allowed(current):raise ValueError('原参数已不可行，需要先处理现有冲突')
    if allowed(requested):return requested
    lo,hi=current,requested
    for _ in range(64):
        mid=(lo+hi)/2
        if integer:mid=floor(mid)
        if mid==lo or mid==hi:break
        if allowed(mid):lo=mid
        else:hi=mid
        if not integer and abs(hi-lo)<10.**(-digits-3):break
    if integer:return int(lo)
    rounded=round(lo,digits)
    if allowed(rounded):return rounded
    return lo


def stairs(params,part_id):
    """最短踏面、最大步高取旧模板约束。进深不足一级时也不能强行塞入。"""
    depth=scalar(params.get('available_depth'),'楼梯进深',positive=True)
    minimum=scalar(params.get('min_tread',.24),'最小踏面',positive=True)
    target=scalar(params.get('target_riser',.18),'目标步高',positive=True)
    height=scalar(params.get('total_height'),'总高',positive=True)
    if not .04<target<=.35:
        raise LimitError('旧稿楼梯的目标步高应大于 0.04 米且不超过 0.35 米',
                         dict(max_riser=.35,exclusive_min_riser=.04),['可先用 0.18 米试排'],object_id=part_id)
    n=max(0,floor(depth/minimum+1.e-10))
    needed=max(1,ceil(height/.35-1.e-10))
    if needed>n:
        raise LimitError(f'{part_id} 进深 {depth:g} 米，最小踏面 {minimum:g} 米，最多 {n} 级，最多升高 {n*.35:.9g} 米',
              dict(max_steps=n,max_total_height=n*.35,min_available_depth=needed*minimum,max_tread=depth/needed),
              [f'保留总高 {height:g} 米至少需要 {needed} 级，进深加到 {needed*minimum:.9g} 米',
               f'或将踏面改为不超过 {depth/needed:.9g} 米并先核对通行'],object_id=part_id)
    if min(n,max(1,round(height/target)))>MAX_PARTS:
        capacity(min(n,max(1,round(height/target))),title='这段楼梯')


def room(bounds,obstacles=(),*,margin=0.,gap=0.):
    """切出净空。两端各留 margin，障碍两边和同排相邻件留 gap。"""
    if not isinstance(bounds,(list,tuple)) or len(bounds)!=2:raise ValueError('请给出两端位置')
    a,b=(scalar(v,'边界位置') for v in bounds)
    if not isinstance(obstacles,(list,tuple)):raise ValueError('占位需要一组区间')
    if len(obstacles)>MAX_PARTS:raise ValueError('一次最多核对 16,000 个占位区间')
    blocked=[]
    for row in obstacles:
        if not isinstance(row,(list,tuple)) or len(row)!=2:raise ValueError('每处占位需要两个边界位置')
        low,high=sorted(scalar(v,'占位') for v in row)
        blocked.append((low-gap,high+gap))
    last,end=a+margin,b-margin
    spans=[]
    for low,high in sorted(blocked):
        if high<=last:continue
        if low>=end:break
        if low>last:spans.append((last,low))
        last=max(last,high)
        if last>=end:break
    if last<end:spans.append((last,end))
    return spans


def fit(bounds,size,count=1,*,margin=0.,gap=0.,obstacles=(),unit=1,available=MAX_PARTS):
    """一维直线排列。跨段同宽最大值由各段分配数决定，不跨越中间障碍。"""
    if type(count)!=int or count<1 or count>1_000_000_000:raise ValueError('请填写正整数份数，最多十亿份')
    if type(unit)!=int or unit<1:raise ValueError('每份件数应为正整数')
    if type(available)!=int or available<0:raise ValueError('剩余件数应为非负整数')
    gap=scalar(gap,'间隙',nonnegative=True)
    margin=scalar(margin,'端部留白',nonnegative=True)
    size=scalar(size,'单件宽度',positive=True)
    spans=room(bounds,obstacles,margin=margin,gap=gap)
    widths=[hi-lo for lo,hi in spans]
    def enough(width,space):
        # 以十亿分之一米容差吸收十进制换算误差。
        k=max(0,floor((space+gap)/(width+gap)))
        if (k+1)*width+k*gap<=space+min(width*.000001,1.e-9):k+=1
        return k
    how_many=[enough(size,length) for length in widths]
    max_count=sum(how_many)
    permitted=available//unit
    at_most=min(max_count,permitted)
    maximum=0.
    if len(widths)==1:
        maximum=max(0.,(widths[0]-gap*(count-1))/count)
    elif widths:
        # 对给定段长 L，n 件各自的最大长度为 (L+间隙)/n−间隙。
        # 多段的第 count 大候选就是全局最大等宽值。大请求用单调搜索定位候选项。
        lo,hi=0.,max(widths)
        for _ in range(64):
            mid=(hi+lo)/2
            n=sum(int((s+gap)/(mid+gap)) for s in widths)
            if n>=count:lo=mid
            else:hi=mid
        if lo>0:
            choices=[(s+gap)/n-gap for s in widths if (n:=int((s+gap)/(lo+gap)))>0]
            maximum=max(0.,min(choices,default=0.))
    remaining=min(count,at_most)
    places=[]
    for (a,b),n in zip(spans,how_many):
        n=min(remaining,n)
        if n<=0:continue
        start=a+.5*(b-a-(n-1)*(size+gap))
        places.append(dict(first=start,count=n,pitch=size+gap,interval=[a,b]))
        remaining-=n
        if not remaining:break
    reasons=[]
    suggestions=[]
    if max_count<count:
        reasons.append('净空不足')
        if max_count:suggestions.append(f'保持 {size:.6g} 米宽可排 {max_count} 份')
        if maximum>0:suggestions.append(f'排 {count} 份时每份最多 {maximum:.9g} 米')
        if not obstacles:
            required=count*size+(count-1)*gap+2*margin
            suggestions.append(f'或将两端拉开到 {required:.9g} 米，还差 {required-(bounds[1]-bounds[0]):.9g} 米')
        else:suggestions.append('或挪开中间占位、减少留白后重算')
    if count>permitted:
        reasons.append('件数不足')
        suggestions.append(f'每份 {unit} 件，还能放 {permitted} 份，也可以减少每份用件或拆成多稿')
    ok=not reasons
    msg=' · '.join([f'可放 {count} 份，最多 {at_most} 份，排 {count} 份每份最宽 {maximum:.9g} 米' if ok else '、'.join(reasons),*suggestions])
    return dict(fits=ok,requested=count,width=size,max_count=at_most,space_count=max_count,
                budget_count=permitted,max_width=maximum if count<=permitted else None,space_width=maximum,
                gaps=spans,packing=places,alternatives=suggestions,message=msg)


def project_bounds(obj,axis,graph):
    import numpy as np
    ob=obj.evaluated_get(graph)
    mesh=ob.to_mesh()
    try:
        if mesh is None or not len(mesh.vertices):raise ValueError(obj.name+' 没有可测的表面')
        pts=np.empty(3*len(mesh.vertices),np.float32)
        mesh.vertices.foreach_get('co',pts)
        m=np.asarray(ob.matrix_world)
        v=pts.reshape((-1,3))@(axis @ m[:3,:3])+axis@m[:3,3]
        return [float(v.min()),float(v.max())]
    finally:ob.to_mesh_clear()


def inspect(doc,obs,r):
    import bpy,numpy as np
    from .transaction import vec3
    axis=r.get('axis','X')
    if isinstance(axis,str):
        if axis not in ('X','Y','Z'):raise ValueError('请选 X、Y、Z 或给出三维方向')
        axis=np.eye(3)['XYZ'.index(axis)]
    else:axis=np.array(vec3(axis,'排列方向'))
    length=hypot(*axis)
    if length<1.e-10:raise ValueError('不能沿零向量排布')
    axis=axis/length
    graph=bpy.context.evaluated_depsgraph_get()
    info={}
    def limits(key):
        if not isinstance(key,str) or key not in obs:raise ValueError(f'没有找到物件 {key}')
        if key not in info:info[key]=project_bounds(obs[key],axis,graph)
        return info[key]
    if 'bounds' in r:bounds=r['bounds']
    else:
        ids=r.get('between')
        if not isinstance(ids,(tuple,list)) or len(ids)!=2 or ids[0]==ids[1]:
            raise ValueError('请选两件作为边界，或给出两端位置')
        (a,b),(c,d)=sorted((limits(k) for k in ids),key=lambda row:sum(row))
        bounds=[b,c]
    occupied=r.get('occupied',[])
    if not isinstance(occupied,(list,tuple)):raise ValueError('占位应为零件编号列表')
    obstacles=[limits(k) for k in occupied]
    if 'item' in r:
        low,high=limits(r['item'])
        width=high-low
    else:width=r.get('width')
    available=max(MAX_PARTS-len(doc.active_parts()),0)
    if 'budget' in r:
        budget=r['budget']
        if type(budget)!=int or budget<0:raise ValueError('新增件数预算应为非负整数')
        available=min(available,budget)
    outcome=fit(bounds,width,r.get('count',1),margin=r.get('margin',0.),gap=r.get('gap',0.),
                obstacles=obstacles,available=available,unit=r.get('unit',1))
    return dict(outcome,axis=axis.tolist(),bounds=list(bounds),measured=info,revision=doc.revision,
                scope='沿指定方向量两件外沿间的直线净空，只扣已指定的占位')


def draw(layout,context,button):
    region,body=layout.panel('QX_FIT',default_closed=True)
    region.label(text='量两件之间能放多少',icon='DRIVER_DISTANCE')
    if not body:return
    p=context.scene.qx
    body.label(text='选两件作边界，按上面的尺寸核算')
    row=body.row(align=True)
    row.prop(p,'fit_axis',expand=True)
    body.prop(p,'fit_count')
    body.prop(p,'fit_gap')
    body.prop(p,'fit_margin')
    ids=[ob.get('qx_id') for ob in context.selected_objects if ob.get('qx_id')]
    button(body,'量净空和最大宽度',dict(cmd='fit_space',axis=p.fit_axis,between=ids,
                width=p.size['XYZ'.index(p.fit_axis)],count=p.fit_count,gap=p.fit_gap,margin=p.fit_margin),'DRIVER_DISTANCE')
    if p.fit_result:
        import textwrap
        for line in textwrap.wrap(p.fit_result,max(10,int(context.region.width/15))):
            body.label(text=line)
