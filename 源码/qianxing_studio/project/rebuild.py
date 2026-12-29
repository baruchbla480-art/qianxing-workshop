"""生成器共用的三方合并、接口签名和局部重算。
基准是上次生成器的结果。锁、已删除状态、后来的手改均来自当前稿。
"""
from copy import deepcopy
import math
from mathutils import Vector,Matrix,Euler
from . import fields,live,proposals,transaction as tx
from .schema import PartRecord
from .undo import three_way_merge_part, _lock_aspect_for_path as aspect
from .fingerprint import _digest
from ..protocol.appearance import strict_bool

TITLES={'remember_parts':'记下部位原稿','regenerate':'保留手改重算','connect_sockets':'连接接口',
        'disconnect_socket':'分开接口','inspect_sockets':'核对接口'}
EPSILON=.0001


class Conflict(ValueError):
    def __init__(self,rows):
        self.rows=rows
        parts='、'.join(f"{v.get('name',v['uid'])} 的 {v.get('field','接口')}" for v in rows[:3])
        super().__init__(f'{parts} 有冲突，整批未写入。请选保留手改或采用新值')


def snapshot(part):
    record=part.to_dict()
    for key in ('generated_baseline','manual_override_fields','link','locks','lock_owners','mesh_digest','source_meta'):
        record.pop(key,None)
    return record


def prior(part):
    if not part.generated_baseline:raise ValueError(f'{part.name} 尚未记下生成时的原稿')
    p=PartRecord.from_dict(deepcopy(part.generated_baseline))
    if p.uid!=part.uid:raise ValueError(f'{part.name} 的原稿编号不符')
    return p


def socket_params(part,key):
    data=part.anchors.get(key)
    if not isinstance(data,dict):raise ValueError(f'{part.name} 缺少接口 {key}')
    return data


def local_position(part,key):
    data=socket_params(part,key)
    return Vector(tx.vec3(data.get('position',[0.,0.,0.]),'接口位置'))


def point(part,key):
    return tx.transform(part) @ local_position(part,key)


def direction(part,key):
    normal=socket_params(part,key).get('normal')
    if normal is None:return None
    n=Vector(tx.vec3(normal,'接口朝向'))
    if n.length<1.e-9:raise ValueError(f'{part.name} 的接口 {key} 缺朝向')
    return (tx.transform(part).to_3x3().inverted().transposed() @ n).normalized()


def signature(part):
    """Atrium DungeonRoomEditing 的稳定身份、格位、角色与相邻边，按接口名排序。"""
    rows=[]
    for key,s in sorted(part.anchors.items()):
        if not isinstance(s,dict):raise ValueError(f'{part.name} 的接口 {key} 数据格式错误')
        edge={k:s[k] for k in ('type','kind','role','mate','position','normal','wall','profile','width',
                'height','size','clear_width','clear_height','socket_type','clearance','up','mate_gap') if k in s}
        rows.append((key,edge))
    return _digest([part.uid,part.parent_uid,part.semantic_role,part.params.get('cell'),
                    part.params.get('exterior_wall'),part.params.get('sockets'),rows])


def validate_pair(a,k,b,m,*,aligned=True):
    sa,sb=socket_params(a,k),socket_params(b,m)
    for key in ('type','profile','width','height','size','clear_width','clear_height','socket_type'):
        if key in sa and key in sb and not live.same(sa[key],sb[key]):
            raise ValueError(f'{a.name} 的 {k} 与 {b.name} 的 {m} 接口不合，{key} 为 {sa[key]} 和 {sb[key]}')
    n,v=direction(a,k),direction(b,m)
    if n is not None and v is not None and n.dot(v)>-1.+1.e-5:
        raise ValueError(f'{a.name} 的 {k} 与 {b.name} 的 {m} 方向没有相对')
    difference=point(a,k)-point(b,m)
    gap=sa.get('mate_gap',0.)
    if (type(gap) not in (float,int) or not math.isfinite(gap) or gap!=sb.get('mate_gap',0.)):
        raise ValueError('两侧接口间隙不一致，请重新连接')
    if gap:
        if n is None or v is None:raise ValueError('留缝的接口缺少法线')
        difference+=n*gap
    if aligned and difference.length>EPSILON:
        raise ValueError(f'{a.name} 的 {k} 与 {b.name} 的 {m} 差 {difference.length*1000:.3f} 毫米，未拼合')
    return difference


def edges(doc,keys=None):
    for p in doc.active_parts():
        if keys is not None and p.uid not in keys:continue
        for name,s in p.anchors.items():
            if not isinstance(s,dict) or not s.get('mate'):continue
            target=s['mate']
            if not isinstance(target,dict) or not target.get('id') or not target.get('port'):
                raise ValueError(f'{p.name} 的 {name} 接口没有完整的目标')
            other=tx.by_id(doc,target['id'])
            port=target['port']
            if socket_params(other,port).get('mate')!={'id':p.uid,'port':name}:
                raise ValueError(f'{p.name} 的 {name} 接口没有回接')
            yield p,name,other,port


def check_edges(doc,keys=None):
    rows=[]
    for p,name,b,port in edges(doc,keys):
        delta=validate_pair(p,name,b,port)
        rows.append(dict(id=p.uid,port=name,other=b.uid,other_port=port,error_mm=delta.length*1000,
                         gap=socket_params(p,name).get('mate_gap',0.)))
    return rows


def _contact_frame(part,port):
    # 旧工作台 anchors._orthonormal_frame。切向用正变换，法线用逆转置，保留镜像和非等比尺度。
    n=direction(part,port)
    if n is None:raise ValueError('自动转向需要两个接口都指定局部法线')
    up=Vector(tx.vec3(socket_params(part,port).get('up',[0,0,1]),'接口上方向'))
    if up.length<1.e-8:raise ValueError('接口上方向不能为零')
    u=(tx.transform(part).to_3x3() @ up).normalized()
    if abs(u.dot(n))>.9999:u=Vector((1,0,0) if abs(n.x)<.9 else (0,1,0))
    x=u.cross(n).normalized()
    return Matrix((x,n.cross(x),n)).transposed()

def connect(work,r):
    if not r.get('id') or not r.get('port'):raise ValueError('请选择第一个接口')
    p=tx.by_id(work,r['id'])
    a=r['port']
    target=socket_params(p,a)
    if r['cmd']=='disconnect_socket':
        mate=target.get('mate')
        if not mate:raise ValueError('接口还没有接上')
        other=tx.by_id(work,mate['id'])
        back=socket_params(other,mate['port'])
        if back.get('mate')!={'id':p.uid,'port':a}:raise ValueError('回接信息有变，请先核对两边')
        del target['mate']
        del back['mate']
        target.pop('mate_gap',None)
        back.pop('mate_gap',None)
        return
    if not r.get('other') or not r.get('other_port'):raise ValueError('请选择第二个接口')
    other=tx.by_id(work,r['other'])
    b=r['other_port']
    if p.uid==other.uid:raise ValueError('不能接向同一零件')
    dest=socket_params(other,b)
    if dest.get('mate') or target.get('mate'):raise ValueError('接口已有连接，请先分开原来的一对')
    spin=r.get('spin',0.)
    gap=r.get('gap',0.)
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in (gap,spin)) or abs(gap)>10000:
        raise ValueError('接口转角和间隙应为有限数值')
    if strict_bool(r.get('auto_align',False),'自动转向') or spin:
        frame=_contact_frame(p,a) @ Matrix.Diagonal(Vector((-1,1,-1)))
        current=_contact_frame(other,b)
        wanted=frame @ Matrix.Rotation(math.radians(spin),3,'Z')
        old=Euler(other.rotation_euler,'XYZ')
        other.rotation_euler=list((wanted @ current.transposed() @ old.to_matrix()).to_euler('XYZ',old))
    if gap:target['mate_gap']=dest['mate_gap']=gap
    delta=validate_pair(p,a,other,b,aligned=False)
    other.location=list(Vector(other.location)+delta)
    target['mate']=dict(id=other.uid,port=b)
    dest['mate']=dict(id=p.uid,port=a)


def adjust_neighbors(before,work,direct):
    """只解算与直接修改项相邻的件。不能推动更远的件来掩盖闭环错误。"""
    translations={}
    for p,k,b,m in edges(work,direct):
        delta=validate_pair(p,k,b,m,aligned=False)
        if b.uid in direct:
            if delta.length>EPSILON:validate_pair(p,k,b,m)
            continue
        if b.uid in translations and (translations[b.uid]-delta).length>EPSILON:
            raise ValueError(f'{b.name} 的两个接口要求不同位置，整批未重算')
        translations[b.uid]=delta
    moved=set()
    for key,delta in translations.items():
        if delta.length>EPSILON:
            p=work.parts[key]
            tx.allowed(before.parts[key],'location')
            p.location=list(Vector(p.location)+delta)
            moved.add(key)
    return moved


def merge(base,current,candidate,decisions,*,keep_locked=True):
    if current.state=='deleted_by_user':return deepcopy(current),[],['已保留删除']
    locked=[]
    if (current.is_locked('topology') or current.is_locked('all')) and signature(base)!=signature(candidate):
        raise ValueError(f'{current.name} 锁住的接口或连接关系与新方案不合，未重算')
    if candidate.state=='deleted_by_user' and keep_locked and current.is_locked('delete'):
        return deepcopy(current),[],['state']
    candidate=deepcopy(candidate)
    # 自换件的形状和支点属于用户，重新生成只改仍由配方管理的属性。
    if current.params.get('qx_authored_part'):
        for key in ('kind','shape','prefab_id','scale','size','appearance','material_slot'):
            setattr(candidate,key,deepcopy(getattr(base,key)))
    wanted=deepcopy(candidate)
    modified=deepcopy(current)
    for c in live.compare({base.uid:base},{base.uid:candidate}):
        if c['change_kind']!='attr':continue
        path=c['path']
        lock=aspect(path)
        choice=decisions.get(path,decisions.get(lock))
        if choice not in (None,'current','proposal'):raise ValueError('冲突取舍请设为 current 或 proposal')
        if keep_locked and current.is_locked(lock):
            locked.append(path)
            fields.write(candidate,c,'before',False)
            fields.write(wanted,c,'before',False)
        elif choice=='current':
            fields.write(candidate,c,'before',False)
        elif choice=='proposal':
            fields.write(modified,c,'before',False)
    merged,conflicts=three_way_merge_part(base,modified,candidate)
    for row in conflicts:row.update(name=current.name)
    if conflicts:return current,conflicts,locked
    if merged.prefab_id!=current.prefab_id and merged.kind in ('primitive','native'):
        from .patch import change_template
        changed=deepcopy(current)
        change_template(changed,merged.prefab_id)
        merged.source_meta=changed.source_meta
        merged.params['source_asset']=changed.params['source_asset']
    if current.generated_baseline and not current.is_locked('all'):merged.generated_baseline=snapshot(wanted)
    return merged,[],locked


def remap_ports(p,mapping,*,detach=False):
    for key,s in p.anchors.items():
        if not isinstance(s,dict) or not s.get('mate'):continue
        m=s['mate']
        if m['id'] in mapping:m['id']=mapping[m['id']]
        elif detach:
            s.pop('mate')
            s.pop('mate_gap',None)


def regenerate(doc,work,r):
    rows=r.get('operations',r.get('updates'))
    if not isinstance(rows,list) or not rows:raise ValueError('重算需要指定部位和调整值')
    keep=strict_bool(r.get('keep_locked',True),'跳过锁定项')
    pending={}
    skipped={}
    for request in rows:
        if not isinstance(request,dict) or not request.get('id'):raise ValueError('每个重算项需要稳定的部位编号')
        key=request['id']
        if key not in doc.parts:raise ValueError('找不到重算部位 '+str(key))
        current=doc.parts[key]
        if current.state=='deleted_by_user':
            skipped[key]=['state']
            continue
        if key not in pending:pending[key]=prior(current)
        if request.get('cmd','edit')=='delete':pending[key].state='deleted_by_user'
        elif request.get('cmd','edit')=='edit' and not set(request)&{'locks','link','state'}:
            tx.edit(pending[key],request)
        else:raise ValueError('重算只接受部位修改和删除，不能在重算里切换保护状态')
    conflicts=[]
    for key,planned in pending.items():
        current=doc.parts[key]
        merged,errors,protected=merge(prior(current),current,planned,r.get('decisions',{}).get(key,{}),keep_locked=keep)
        if protected:skipped[key]=protected
        conflicts.extend(errors)
        work.parts[key]=merged
    if conflicts:raise Conflict(conflicts)
    direct={k for k in pending if work.parts[k].state!='deleted_by_user'}
    moved=adjust_neighbors(doc,work,direct)
    tx.move_descendants(doc,work)
    checked=check_edges(work)
    return dict(requested=list(pending),neighbors=sorted(moved),preserved=skipped,interfaces=checked)


def dispatch(doc,obs,r,actor='user',*,preview_only=False):
    from .linked import selected
    replayed=proposals.replay(doc,r)
    if replayed:return replayed
    work=deepcopy(doc)
    cmd=r['cmd']
    result={}
    if r.get('decisions') and actor!='user':raise ValueError('手改冲突由你本人处理，AI 只能预演')
    if cmd=='inspect_sockets':
        return dict(interfaces=check_edges(doc),ports={p.uid:p.anchors for p in doc.active_parts() if p.anchors})
    if cmd=='remember_parts':
        for k in selected(doc,obs,r):
            part=work.parts[k]
            part.generated_baseline=snapshot(part)
    elif cmd=='regenerate':
        try:result=regenerate(doc,work,r)
        except Conflict as error:
            return dict(conflicts=error.rows,revision=doc.revision,changed=False,message=str(error))
    else:
        connect(work,r)
        tx.move_descendants(doc,work)
        result['interfaces']=check_edges(work)
    answer=proposals.commit_plan(doc,work,obs,r,actor,TITLES[cmd],preview_only=preview_only)
    answer.update(result)
    return answer
