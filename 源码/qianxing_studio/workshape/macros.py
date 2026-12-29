"""从一组已描述的装配方案中提取可重复使用的连续构件。
采用有序结构签名和过定约束的尺寸拟合。不同于训练实验，此处输入输出均为工坊参数数据。
"""
from copy import deepcopy
from itertools import combinations
import json
import re

import numpy as np

from .forms import count,numeric

_FIELDS = ('size','position','rotation')


def _links(row):
    if 'attach' in row:
        yield row['attach']
    yield from row.get('between',[])


def _id(name):
    if not isinstance(name,str) or not re.fullmatch(r'[\w-]{1,64}',name) or name=='bbox':
        raise ValueError('宏和构件名需要文字、数字、下划线或短横线，bbox 用于外框')
    return name


def _signature(program):
    # 忽略局部命名，保留引用的相对序号、镜像方向、连续操作和相对接点。
    members = program.get('members') if isinstance(program,dict) else None
    if not isinstance(members,list) or not 1<=len(members)<=64:
        raise ValueError('每个提炼样本需要 1 至 64 个有序构件')
    result,lowest,ids = [],[],{}
    for i,original in enumerate(members):
        if not isinstance(original,dict) or 'size' not in original:
            raise ValueError('提炼样本需给出具名构件和尺寸')
        row = deepcopy(original)
        uid = _id(row.pop('id',None))
        if uid in ids:
            raise ValueError('样本构件名重复 '+uid)
        lower = i
        for link in _links(row):
            if not isinstance(link,dict) or not isinstance(link.get('to'),str):
                raise ValueError('样本缺少挂接目标')
            target = link['to']
            if target=='bbox':
                continue
            first,_,suffix = target.partition('.')
            if first not in ids:
                raise ValueError('样本挂接目标需要在引用前定义')
            link['to'] = (ids[first]-i,suffix)
            lower = min(lower,ids[first])
        for field in _FIELDS:
            if field in row:
                numeric(row[field],'样本位姿',(3,))
                row[field] = '*'
        ids[uid] = i
        result.append(json.dumps(row,sort_keys=True,ensure_ascii=False))
        lowest.append(lower)
    return tuple(result),lowest


def _match(programs,minimum,chosen):
    # 优先取所有输入共有的最长自足段，不让所选段引用段外的件。
    sequences = [_signature(p) for p in programs]
    if chosen is not None:
        if (not isinstance(chosen,list) or len(chosen)!=len(programs) or
                any(type(i)!=int or i<0 for i in chosen)):
            raise ValueError('starts 需要逐份指定片段首件序号')
    longest = min(len(row[0]) for row in sequences)
    for size in range(longest,minimum-1,-1):
        index = []
        for n,(seq,deps) in enumerate(sequences):
            table = {}
            for i in range(len(seq)-size+1):
                if (chosen is None or i==chosen[n]) and min(deps[i:i+size])>=i:
                    table.setdefault(seq[i:i+size],[]).append(i)
            index.append(table)
        common = set(index[0]).intersection(*index[1:])
        if not common:
            continue
        signature = next(iter(common))
        if len(common)!=1 or any(len(table[signature])!=1 for table in index):
            raise ValueError('对应片段有多个可能位置，请逐份指定 starts')
        return [table[signature][0] for table in index],size
    raise ValueError('没有找到能独立复用的对应片段，请检查接点顺序或更改 min_members')


def _variables(samples,tolerance):
    # 无显式标尺时，只为其他标尺无法解释的独立变化引入新参数。
    arrays = []
    for i,row in enumerate(samples[0]['members']):
        for key in _FIELDS:
            if key not in row:
                continue
            all_values = np.array([sample['members'][i][key] for sample in samples],float)
            for column,label in zip(all_values.T,'XYZ'):
                if np.ptp(column)<=tolerance+1.e-10:
                    continue
                matched = False
                for width in (1,2):
                    if len(column)<width+2:
                        continue
                    for selected in combinations(arrays,width):
                        basis = np.column_stack((np.ones(len(column)),*selected))
                        estimate = basis@np.linalg.lstsq(basis,column,rcond=None)[0]
                        if np.max(np.abs(estimate-column))<=tolerance+1.e-10:
                            matched = True
                            break
                    if matched:
                        break
                if matched:
                    continue
                name = f"{row['id']}_{key}_{label}"
                arrays.append(column)
                if len(arrays)>16:
                    raise ValueError('样本间独立尺寸超过 16 个，请缩小候选范围')
                for obj,value in zip(samples,column):
                    obj['parameters'][name] = float(value)


def discover(config,bounds,tolerance):
    from .assembly import _sample_set,_parameters
    if not isinstance(config,dict) or set(config)-{'name','programs','min_members','starts'}:
        raise ValueError('请指定提炼的宏名、programs 和可选的最少构件数或起点')
    programs = config['programs']
    if not isinstance(programs,list) or not 3<=len(programs)<=64:
        raise ValueError('提炼需要 3 至 64 组样本')
    name = _id(config.get('name','group'))
    minimum = count(config.get('min_members',2),1,64,'宏的最少构件数')
    starts,size = _match(programs,minimum,config.get('starts'))
    members = deepcopy(programs[0]['members'][starts[0]:starts[0]+size])
    samples = []
    for i,(program,start) in enumerate(zip(programs,starts)):
        attrs = []
        for template,member in zip(members,program['members'][start:start+size]):
            attrs.append(dict(id=template['id'],**{k:member[k] for k in _FIELDS if k in member}))
        params = _parameters(program.get('parameters',{}),'样本标尺')
        samples.append(dict(parameters=params,members=attrs))
    if not any(s['parameters'] for s in samples):
        _variables(samples,tolerance)
    params = samples[0]['parameters']
    if any(set(s['parameters'])!=set(params) for s in samples):
        raise ValueError('各样本需提供相同名称的标尺')
    relations = _sample_set(members,samples,params,tolerance) if params else []
    macro = dict(bounds=bounds.tolist(),parameters=params,members=members,relations=relations)
    return name,macro,dict(name=name,starts=starts,length=size,samples=len(programs))


def instantiate(macros,instance,params):
    from .assembly import _parameters
    if set(instance)-{'macro','id','parameters','overrides','position','rotation'}:
        raise ValueError('宏实例可单设参数、构件例外、位置和旋转')
    name = _id(instance.get('macro'))
    if name not in macros:
        raise ValueError('未定义宏 '+name)
    spec = deepcopy(macros[name])
    if not isinstance(spec,dict) or set(spec)-{'bounds','members','parameters','relations'}:
        raise ValueError('宏定义需要装配范围、构件、标尺和可选的关系')
    defaults = _parameters(spec.get('parameters',{}),'宏参数')
    changed = instance.get('parameters',{})
    if not isinstance(changed,dict) or set(changed)-set(defaults):
        raise ValueError('宏使用了未定义的参数')
    defaults.update(_parameters({k:params.get(v,v) if isinstance(v,str) else v for k,v in changed.items()},'实例参数'))
    spec['parameters'] = defaults
    members = spec['members']
    if not isinstance(members,list) or any(not isinstance(m,dict) or 'macro' in m for m in members):
        raise ValueError('宏内部只允许普通构件，不能再引用其他宏')
    by_name = {m['id']:m for m in members}
    for relation in spec.pop('relations',[]):
        target = relation['target'].split('.')
        if len(target)!=3 or target[0] not in by_name or target[1] not in _FIELDS or target[2] not in ('X','Y','Z'):
            raise ValueError('宏的参数关系未能定位到构件和坐标')
        uid,field,axis = target
        factors = _parameters(relation['factors'],'关系系数')
        if set(factors)-set(defaults):
            raise ValueError('宏关系引用了未定义的标尺')
        value = float(numeric(relation.get('offset',0),'关系常量',()))
        value += sum(k*defaults[p] for p,k in factors.items())
        row = by_name[uid]
        if not isinstance(row.get(field),list) or len(row[field])!=3:
            raise ValueError('宏的目标需要三维向量')
        row[field]['XYZ'.index(axis)] = value
    changes = instance.get('overrides',{})
    if not isinstance(changes,dict):
        raise ValueError('请按局部构件名指定例外')
    for uid,override in changes.items():
        if uid not in by_name or not isinstance(override,dict) or set(override)-{*_FIELDS,'color','options','attach','between'}:
            raise ValueError('例外指向的构件或属性不正确')
        by_name[uid].update(override)
    return spec

