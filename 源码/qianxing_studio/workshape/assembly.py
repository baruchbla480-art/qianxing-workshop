"""以归一化锚点放置构件，按成组样本推导可调尺寸。

对照 ShapeAssembly 的接点、对边间距、镜像与平移语义，以及 ShapeMOD 的少参数关系。
独立使用 NumPy 计算，不运行程序字符串或加载外部训练模型。适用于作者给出的对应构件和标尺。
"""
from copy import deepcopy
from itertools import combinations
import re

import numpy as np

from .forms import count, numeric
from ..protocol.math3d import blender_euler_to_matrix

_AXES = ('X','Y','Z')
_CENTER = (.5,.5,.5)
_FIELDS = ('size','position','rotation')
_KINDS = ('box','arch','panel','brace','gear','loft','sweep','tube','ring','round_panel','lathe','shell','stairs','surface_grid')


def _parameters(row,label):
    if not isinstance(row,dict) or len(row)>16:
        raise ValueError(label+'最多包含 16 个标量')
    return {k:float(numeric(v,label,())) for k,v in row.items()}


def _vector(value,parameters,label):
    if not isinstance(value,(list,tuple)) or len(value)!=3:
        raise ValueError(label+' 需要三维向量')
    actual = []
    for elem in value:
        if isinstance(elem,str):
            if elem not in parameters:
                raise ValueError('尚未定义参数 '+elem)
            elem = parameters[elem]
        actual.append(elem)
    return numeric(actual,label,(3,)).copy()


def _sample_set(members,examples,params,tolerance):
    """同名构件同一分量跨稿取值，先试一个驱动量，再试两个。
    拟合须满秩，保留多余观测约束；有歧义时拒绝在新输入上猜尺寸。
    """
    if not isinstance(examples,list) or not 3<=len(examples)<=128 or not params:
        raise ValueError('推导尺寸关系至少需要三组样本和一组目标参数')
    if len(members)>128:
        raise ValueError('每组样本最多 128 个构件')
    tolerance = float(numeric(tolerance,'样本允许误差',()))
    if not 0<=tolerance<=.1:
        raise ValueError('样本允许误差应在 0 至 0.1 米之间')
    order = list(params)
    data = []
    reference = {m['id'] for m in members}
    anchors = []
    for example in examples:
        if not isinstance(example,dict) or set(example)!={'parameters','members'}:
            raise ValueError('每个样本应注明 parameters 和 members')
        scalars = _parameters(example['parameters'],'样本参数')
        entries = example['members']
        if not isinstance(entries,list) or set(scalars)!=set(params) or len(entries)!=len(members):
            raise ValueError('各样本的标尺与构件必须逐项对应')
        indexed = {m['id']:m for m in entries}
        if set(indexed)!=reference or any(set(m)-{'id',*_FIELDS} for m in entries):
            raise ValueError('样本应为同名构件的尺寸、位置或旋转')
        data.append(indexed)
        anchors.append([scalars[k] for k in order])
    x = np.asarray(anchors)
    candidates = {1:[],2:[]}
    for width in candidates:
        if len(examples)<width+2:
            continue
        for selected in combinations(range(len(order)),width):
            design = np.column_stack([np.ones(len(x)),x[:,selected]])
            if np.linalg.matrix_rank(design)!=width+1:
                continue
            scale = np.array([1.]+[params[order[j]] for j in selected])
            candidates[width].append((selected,design,np.linalg.pinv(design),scale))
    relations = []
    for member in members:
        uid = member['id']
        for name in _FIELDS:
            values = [row[uid].get(name) for row in data]
            if all(v is None for v in values):
                continue
            if any(v is None for v in values):
                raise ValueError(f'样本缺少 {uid} 的 {name}')
            if name=='position' and ('between' in member or 'attach' in member):
                raise ValueError('挂接构件的位置由锚点决定，请移除重复的位置样本')
            values = numeric(values,'样本向量',(len(values),3))
            result = []
            for axis,y in enumerate(values.T):
                if np.ptp(y)<=tolerance+1.e-10:
                    result.append(float(y.mean()))
                    continue
                found = []
                for width,group in candidates.items():
                    for indices,design,inverse,scalars in group:
                        beta = inverse@y
                        error = float(np.max(np.abs(design@beta-y)))
                        if error<=tolerance+1.e-10:
                            found.append((error,float(scalars@beta),indices,beta))
                    if found:
                        break
                key = f'{uid}.{name}.{_AXES[axis]}'
                if not found:
                    raise ValueError(f'{key} 的样本不能由给定参数复现，请核对样本或手动指定')
                if np.ptp([a[1] for a in found])>2*tolerance+1.e-8:
                    raise ValueError(f'{key} 有多种互相矛盾的关系，请增加能区分它们的样本')
                error,prediction,indices,beta = min(found,key=lambda row:row[0])
                result.append(prediction)
                relations.append(dict(target=key,offset=float(beta[0]),max_error=error,
                    factors={order[j]:float(k) for j,k in zip(indices,beta[1:])},value=prediction))
            member[name] = result
    return relations


def _anchor(value,params):
    v = _vector(value,params,'挂接点')
    if np.any(v<0) or np.any(v>1):
        raise ValueError('挂接点应位于构件包围盒的 0 到 1 范围')
    return v-.5


def _align(rotation,axis,goal):
    # 最短弧旋转。初始局部坐标系决定绕长度轴的滚转角。
    origin = rotation[:,axis]
    dot = float(np.clip(origin@goal,-1.,1.))
    if dot< -1+1.e-9:
        result = rotation.copy()
        result[:,[axis,(axis+1)%3]] *= -1
        return result
    x,y,z = np.cross(origin,goal)
    cross = np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return (np.eye(3)+cross+cross@cross/(1+dot))@rotation


def _prototype(member,base):
    from .forms import mesh
    shape = member.get('kind','box')
    color = member.get('color',base)
    if shape not in _KINDS or not isinstance(color,str) or not re.fullmatch('#[a-fA-F0-9]{6}',color):
        raise ValueError('检查构件的形状类型和 #RRGGBB 颜色')
    options = member.get('options',{})
    if not isinstance(options,dict):
        raise ValueError('构件 options 需要参数表')
    if shape=='box':
        if options:
            raise ValueError('长方体直接使用 size，无需 options')
        v = np.array([[x,y,z] for z in (-.5,.5) for y in (-.5,.5) for x in (-.5,.5)])
        f = [[0,2,3,1],[4,5,7,6],[0,1,5,4],[2,6,7,3],[0,4,6,2],[1,3,7,5]]
        return v,f,[color]*len(f)
    if 'color' in options or 'assembly' in options:
        raise ValueError('子件颜色请与 kind 同级，组合内不再嵌入组合')
    spec = mesh(shape,color=color,**options)
    v = np.array(spec['vertices'])
    size = np.ptp(v,axis=0)
    if np.min(size)<1.e-8:
        raise ValueError('被装配的构件需要有厚度')
    return (v-(v.max(axis=0)+v.min(axis=0))/2)/size,spec['faces'],spec['colors']


def build(*,assembly,base):
    if not isinstance(assembly,dict) or set(assembly)-{'bounds','parameters','members','examples','tolerance','macros','discovery'}:
        raise ValueError('组合只接受 bounds、parameters、members、examples、tolerance、macros、discovery')
    values = _parameters(assembly.get('parameters',{}),'组合参数')
    box = _vector(assembly['bounds'],values,'装配范围')
    from . import macros as templates
    library = deepcopy(assembly.get('macros',{}))
    if not isinstance(library,dict) or len(library)>64:
        raise ValueError('装配宏库需按名称提供，最多 64 项')
    discovered = None
    entries = deepcopy(assembly.get('members',[]))
    if 'discovery' in assembly:
        tolerance = float(numeric(assembly.get('tolerance',1.e-6),'样本允许误差',()))
        if not 0<=tolerance<=.1:
            raise ValueError('样本允许误差应在 0 至 0.1 米之间')
        name,macro,discovered = templates.discover(assembly['discovery'],box,tolerance)
        if name in library:
            raise ValueError('宏库已有同名项，请使用新名字')
        library[name] = macro
        if not entries:
            entries = [dict(id='sample',macro=name)]
    if np.min(box)<=0 or not isinstance(entries,list) or not 1<=len(entries)<=512:
        raise ValueError('装配范围应为正，组合需要 1 至 512 个构件')
    if any(not isinstance(m,dict) or not isinstance(m.get('id'),str) or
           not re.fullmatch(r'[\w-]{1,64}',m['id']) or
           set(m)-{'id',*_FIELDS,'kind','options','color','between','axis','attach','mirror','repeat','parameters','macro','overrides'} for m in entries):
        raise ValueError('检查构件编号、挂接与可用字段。编号限文字、数字、下划线、短横线')
    if 'examples' in assembly and any('macro' in m for m in entries):
        raise ValueError('指定样本拟合仅用于普通构件。请先提炼，然后按参数使用宏')
    fitted = (_sample_set(entries,assembly['examples'],values,assembly.get('tolerance',1.e-6))
              if 'examples' in assembly else [])
    poses = {'bbox':(box,np.eye(3),np.zeros(3))}
    vertices,faces,colors,groups = [],[],[],[]
    def target(link,allow_own=False):
        if (not isinstance(link,dict) or set(link)-({'to','at','own'} if allow_own else {'to','at'})
                or link.get('to') not in poses):
            raise ValueError('挂接目标必须是 bbox 或已经放好的具名构件')
        extents,basis,center = poses[link['to']]
        return center+basis@(_anchor(link.get('at',_CENTER),values)*extents)
    for member in entries:
        uid = member['id']
        if 'macro' in member:
            local = templates.instantiate(library,member,values)
            if uid in poses or any(key.startswith(uid+'.') for key in poses):
                raise ValueError('宏实例名重复 '+uid)
            v,f,info,palette = build(assembly=local,base=base)
            if (len(vertices)+len(v)>50000 or len(faces)+len(f)>50000 or
                    len(groups)+len(info['components'])>2048):
                raise ValueError('展开宏后超过构件或点面上限，请分组搭建')
            rotation = blender_euler_to_matrix(np.radians(_vector(member.get('rotation',[0,0,0]),values,'实例旋转')))
            offset = _vector(member.get('position',[0,0,0]),values,'实例位置')
            poses[uid] = np.array(info['bounds']),rotation,offset
            for sub in info['components']:
                name = uid+'.'+sub['name']
                basis = rotation@np.array(sub['axes'])
                center = rotation@np.array(sub['position'])+offset
                poses[name] = np.array(sub['size']),basis,center
                groups.append(dict(sub,name=name,first=len(faces)+sub['first'],axes=basis.tolist(),
                               position=center.tolist(),source=uid+'.'+sub['source'],macro=member['macro']))
            faces.extend([[len(vertices)+i for i in face] for face in f])
            vertices.extend(v@rotation.T+offset)
            colors.extend(palette)
            continue
        if 'parameters' in member or 'overrides' in member:
            raise ValueError('只有宏实例允许单独提供 parameters 或 overrides')
        dims = _vector(member['size'],values,'构件尺寸')
        if np.min(dims)<=0:
            raise ValueError('构件尺寸必须为正')
        rot = blender_euler_to_matrix(np.radians(_vector(member.get('rotation',[0,0,0]),values,'构件旋转')))
        if len(set(member)&{'attach','between','position'})>1:
            raise ValueError('构件可选位置、单点挂接或双端夹持其中一项')
        if 'between' in member:
            ends = member['between']
            if not isinstance(ends,list) or len(ends)!=2:
                raise ValueError('夹持构件需要两个挂接目标')
            a,b = (target(link) for link in ends)
            dim = _AXES.index(member.get('axis','X'))
            dims[dim] = np.linalg.norm(b-a)
            if dims[dim]<1.e-7:
                raise ValueError('两个挂接点重合，不能夹持')
            rot = _align(rot,dim,(b-a)/dims[dim])
            center = (a+b)/2
        elif 'attach' in member:
            link = member['attach']
            center = target(link,True)-rot@(_anchor(link.get('own',_CENTER),values)*dims)
        else:
            center = _vector(member.get('position',[0,0,0]),values,'构件位置')
        batch = [(uid,rot,center)]
        if 'repeat' in member:
            info = member['repeat']
            if not isinstance(info,dict) or set(info)-{'count','axis','fraction','step'}:
                raise ValueError('平移阵列需要 count 和步距或相对包围盒跨度')
            copies = count(info['count'],1,512,'额外平移件数')
            if 'step' in info:
                if 'fraction' in info or 'axis' in info:
                    raise ValueError('平移阵列的步距和相对跨度不能同时指定')
                delta = _vector(info['step'],values,'平移步距')
            else:
                k = _AXES.index(info['axis'])
                delta = np.eye(3)[k]*box[k]*float(numeric(info['fraction'],'相对跨度',()))/copies
            if np.linalg.norm(delta)<1.e-7:
                raise ValueError('平移距离不能为零')
            batch.extend((f'{uid}.{i}',rot,center+i*delta) for i in range(1,copies+1))
        mirror = member.get('mirror',[])
        if not isinstance(mirror,list) or len(mirror)>3 or len(set(mirror))!=len(mirror):
            raise ValueError('镜像轴请按 X、Y、Z 指定，每轴最多一次')
        for axis in mirror:
            flip = np.eye(3)
            idx = _AXES.index(axis)
            flip[idx,idx] = -1
            if any(abs(c[idx])<1.e-8 for _,_,c in batch):
                raise ValueError('镜像中心与原件中心重合，请核对镜像轴')
            batch += [(name+'.'+axis,flip@r,flip@c) for name,r,c in batch]
        v,f,paint = _prototype(member,base)
        if (len(vertices)+len(v)*len(batch)>50000 or len(faces)+len(f)*len(batch)>50000 or
                len(groups)+len(batch)>2048):
            raise ValueError('组合超过 2048 个构件或 50000 个点面，请分组搭建')
        for name,r,c in batch:
            if name in poses:
                raise ValueError('重复构件名 '+name)
            # 镜像改变物体几何，但后续的 0、1 挂接坐标仍按新件局部轴编号。
            # 对应 ShapeAssembly 反射时将该方向挂接分量 x 替换为 1-x。
            basis = r.copy()
            for suffix in name.split('.')[1:]:
                if suffix in _AXES:
                    basis[:,_AXES.index(suffix)] *= -1
            poses[name] = dims,basis,c
            groups.append(dict(name=name,role=member.get('kind','box'),first=len(faces),count=len(f),
                               size=dims.tolist(),position=c.tolist(),axes=basis.tolist(),source=uid))
            reverse = np.linalg.det(r)<0
            faces.extend([[len(vertices)+i for i in (face[::-1] if reverse else face)] for face in f])
            vertices.extend((v*dims)@r.T+c)
            colors.extend(paint)
    info = dict(summary=f'挂接组合 · {len(groups)} 件 · 样本关系 {len(fitted)} 条',
                components=groups,relations=fitted,bounds=box.tolist(),parameters=values)
    if library:
        info['macros'] = library
    if discovered:
        info['discovered'] = discovered
        info['summary'] += f" · 提炼出 {discovered['length']} 件组成的宏"
    return np.asarray(vertices),faces,info,colors

