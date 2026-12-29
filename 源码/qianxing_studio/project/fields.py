"""可撤回的叶路径。字面点和波浪线在参数键里也合法。"""
from copy import deepcopy

ABSENT=object()


def encode(key):
    if not isinstance(key,str):raise ValueError('参数名必须是字符串')
    return key.replace('~','~0').replace('.','~1')


def decode(key):
    return key.replace('~1','.').replace('~0','~')


def leaves(uid,root,a,b,same):
    """保留属性不存在、属性值为空和删除整个对象之间的差别。"""
    if a is not ABSENT and b is not ABSENT and same(a,b):return
    if isinstance(a,dict) and isinstance(b,dict):
        for key in sorted(a.keys()|b.keys()):
            yield from leaves(uid,root+'.'+encode(key),a.get(key,ABSENT),b.get(key,ABSENT),same)
        return
    item=dict(change_kind='attr',uid=uid,path=root,before=None if a is ABSENT else deepcopy(a),
              after=None if b is ABSENT else deepcopy(b))
    if a is ABSENT or b is ABSENT or a is None or b is None:
        item.update(before_present=a is not ABSENT,after_present=b is not ABSENT)
    yield item


def authored_source(value):
    return {k:v for k,v in value.items() if k not in ('observed','canonical_mesh','free_observed')}


def property_value(part,path):
    root,*tail=path.split('.')
    value=getattr(part,root)
    if path=='source_meta':return authored_source(value)
    for key in tail:
        if isinstance(value,dict):value=value.get(decode(key),ABSENT)
        elif isinstance(value,(list,tuple)) and key.isdecimal() and int(key)<len(value):value=value[int(key)]
        else:return ABSENT
    return value


def matches(part,change,side,same):
    state=property_value(part,change['path'])
    if state is ABSENT:return not change.get(side+'_present',change[side] is not None)
    if not change.get(side+'_present',True):return False
    return same(state,change[side])


def write(part,c,side,check_lock=True):
    from .undo import set_attr_path
    set_attr_path(part,c['path'],c[side],check_lock=check_lock,present=c.get(side+'_present'))
