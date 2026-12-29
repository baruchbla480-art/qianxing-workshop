"""同一部位在多组中的联动。每组保存相对底稿的变换和只在此处生效的例外。

组内复制、矩阵分解、撤回分别复用 E06、现场同步与 E04。相对变换与受保护
属性按 TrenchBroom LinkedGroupUtils.cpp 的 updateLinkedGroups、preserveProtectedProperties。
"""
from collections import defaultdict
from copy import deepcopy
from mathutils import Euler, Matrix
import numpy as np
from . import fields, live, proposals, transaction as tx
from .undo import _lock_aspect_for_path as aspect
from .schema import new_uid, LOCK_FIELDS
from ..protocol.appearance import strict_bool

TITLES={'linked_copy':'联动复制','linked_exception':'仅此处不同','unlink_parts':'解除联动',
        'linked_split':'拆出独立的联动组','copy_parameters':'传给选中件','variant_copy':'另做一版',
        'link_report':'核对联动'}
PROTECT=(('position','位置'),('rotation','旋转'),('size','尺寸'),('color','颜色'),
         ('material','材质'),('structure','结构'),('style','风格'),('delete','删除'),
         ('params','参数'),('all','整件'))
LOCAL_PARAMS={'keep_world_stamp','slot_history','component_ref','definition_path','source_asset','child_order','author','instance','source_uid','definition',
              'definition_id','component_id','recipe_instance','recipe_key','source','owner','id','uid','children'}
LOCAL={'name','state','parent_uid','export_group','export_enabled','locks','lock_owners','source_meta',
       'link','mesh_digest','template_uid','generated_baseline'}
INCLUDE={'kind','prefab_id','shape'}
TRANSFORM_FIELDS={'rotation_euler','location','scale','size'}
INHERITS={'structure':{'geometry','group','topology','delete'},'appearance':{'color','material'},
          'transform':{'position','size','rotation'}}


def local_param(name):
    return name in LOCAL_PARAMS or name.startswith(('qx_','_')) or name.endswith(('_id','_ids','_uid','_uids'))


def relation(data):
    if not isinstance(data,dict):raise ValueError('联动关系需要一份字典')
    if not data:return {}
    for key in ('family','member','instance'):
        if not isinstance(data.get(key),str) or not data[key].strip():raise ValueError('联动缺少编号 '+key)
    name=data.get('variant','')
    if not isinstance(name,str) or len(name)>100:raise ValueError('变体名称过长或为空')
    offset=np.asarray(data.get('offset'),dtype=float)
    if (offset.shape!=(4,4) or not np.isfinite(offset).all() or not np.allclose(offset[3],[0,0,0,1])
        or abs(np.linalg.det(offset))<1e-10):raise ValueError('联动变换必须可逆且数值有限')
    exc=data.get('exceptions',[])
    if not isinstance(exc,list) or not all(isinstance(x,str) and x in LOCK_FIELDS for x in exc):
        raise ValueError('未知的联动例外')
    return dict(family=data['family'],member=data['member'],instance=data['instance'],offset=offset.tolist(),
                variant=name,exceptions=sorted(set(exc)))


def protected(link,key):
    value=link.get('exceptions',[])
    return 'all' in value or key in value or any(key in INHERITS.get(a,()) for a in value)


def local(path):
    root,*keys=path.split('.')
    return root in LOCAL or (root=='params' and keys and local_param(fields.decode(keys[0])))


def locate(source,target,base):
    delta=Matrix(target.link['offset']) @ Matrix(source.link['offset']).inverted()
    matrix=delta @ tx.transform(source)
    point,quat,scale=live.signed_trs(matrix,target.scale)
    if not np.allclose(matrix,Matrix.LocRotScale(point,quat,scale),rtol=2e-6,atol=2e-6):
        raise ValueError(f'{target.name} 的联动会产生斜切，请先将它拆开')
    base.location=list(point)
    base.rotation_euler=list(quat.to_euler('XYZ',Euler(target.rotation_euler,'XYZ')))
    base.size=[abs(a*b/c) for a,b,c in zip(source.size,scale,source.scale)]
    base.scale=list(scale)


def projected(old,p,target,paths):
    a,b=deepcopy(target),deepcopy(target)
    if any(path.split('.')[0] in TRANSFORM_FIELDS for path in paths):
        locate(old,target,a)
        locate(p,target,b)
    if any(path in INCLUDE for path in paths):
        from .patch import change_template
        change_template(b,p.prefab_id)
        if 'size' in {path.split('.')[0] for path in paths}:
            locate(p,target,b)
    for c in paths.values():
        path=c['path']
        if path.split('.')[0] in TRANSFORM_FIELDS|INCLUDE:continue
        fields.write(b,c,'after',False)
    return live.compare({target.uid:a},{target.uid:b})


def propagate(before,work):
    """收集整批直接修改后才应用派生值。多个来源写出不同结果，整批保留原样。"""
    family=defaultdict(list)
    members=set()
    changed={}
    direct_shape={}
    reparent={}
    for p in work.active_parts():
        if not p.link:continue
        l=p.link
        key=(l['family'],l['member'])
        slot=(*key,l['instance'])
        if slot in members:raise ValueError(f'{p.name} 联动编号重复')
        members.add(slot)
        family[key].append(p)
        old=before.parts.get(p.uid)
        if not old or old.link!=l or p.uid in getattr(work,'_qx_rebuilt_links',()):continue
        if old.source_meta.get('free_token')!=p.source_meta.get('free_token'):
            direct_shape[p.uid]=p
        if old.parent_uid!=p.parent_uid:reparent[p.uid]=p
        delta=live.compare({p.uid:old},{p.uid:p})
        delta={c['path']:c for c in delta if c['change_kind']=='attr' and not local(c['path'])}
        if p.uid in direct_shape or old.mesh_digest!=p.mesh_digest:
            # 实测包围盒变大不等于缩放意图。自由造型按真正的点传播，手捏和修改器走显式试改。
            delta={k:c for k,c in delta.items() if not k.startswith('size.')}
            if p.uid in direct_shape:delta={k:c for k,c in delta.items() if k not in INCLUDE}
        if l.get('variant'):
            # 改点和换父件只改本地元数据，可能没有普通属性差异，也要记住手调。
            exceptions=set(l['exceptions'])|{aspect(path) for path in delta}
            if p.uid in direct_shape or old.mesh_digest!=p.mesh_digest:exceptions.add('geometry')
            if p.uid in reparent:exceptions.add('group')
            l['exceptions']=sorted(exceptions)
        if not delta:continue
        changed[p.uid]=delta
    pending={}
    notes=[]
    _geometry(before,work,family,direct_shape,reparent,notes)
    for values in family.values():
        for src in values:
            if src.uid not in changed or src.link.get('variant'):continue
            paths={k:c for k,c in changed[src.uid].items() if not protected(src.link,aspect(k))}
            if not paths:continue
            for dst in values:
                if src is dst or dst.uid not in before.parts:continue
                accept={k:c for k,c in paths.items() if not protected(dst.link,aspect(k))}
                if not accept:continue
                for c in projected(before.parts[src.uid],src,dst,accept):
                    path=c['path']
                    if protected(dst.link,aspect(path)):continue
                    if fields.matches(dst,c,'after',live.same):continue
                    direct=changed.get(dst.uid,{})
                    other=pending.get((dst.uid,path))
                    if path in direct or (other and (other.get('after_present')!=c.get('after_present') or
                                                    not live.same(other['after'],c['after']))):
                        raise ValueError(f'{dst.name} 的 {path} 收到了两种联动值，整批未执行。可将该属性设为例外')
                    pending[(dst.uid,path)]=c
    for (uid,path),c in pending.items():
        dst=work.parts[uid]
        tx.allowed(before.parts[uid],path)
        fields.write(dst,c,'after',False)
        notes.append((uid,path))
    for uid in {key for key,path in pending}:work.parts[uid].__post_init__()
    if before.variants and any(live.is_linked_wall(before,p) for p in before.active_parts()):
        # 只推导事务副本。后续 diff、validate、授权与撤回记录仍走唯一的公共入口。
        from ..modeling import wall_links
        wall_links.propagate(before,work)
    return notes


def _geometry(before,work,family,changes,parents,notes):
    import bpy
    from ..modeling import free
    refs=bpy.context.scene.get(live.LINKS,{})
    rel={(p.link['family'],p.link['member'],p.link['instance']):p for group in family.values() for p in group}
    for src in (changes|parents).values():
        group=family[src.link['family'],src.link['member']]
        if src.link.get('variant'):continue
        for dst in group:
            if src==dst or dst.uid not in before.parts:continue
            if src.uid in parents and not protected(src.link,'group') and not protected(dst.link,'group'):
                parent=work.parts.get(src.parent_uid)
                if parent and (not parent.link or parent.link['family']!=src.link['family']):
                    raise ValueError('父件在联动组外，请先预演各组关系或设为结构例外')
                new=rel.get((src.link['family'],parent.link['member'],dst.link['instance'])) if parent else None
                if parent and new is None:raise ValueError('没有找到对应的联动父件')
                if dst.uid in parents and dst.parent_uid!=(new.uid if new else None):raise ValueError('父子关系有冲突')
                dst.parent_uid=new.uid if new else None
                notes.append((dst.uid,'parent_uid'))
            if src.uid not in changes or any(protected(item.link,x) for item in (src,dst) for x in ('geometry','topology','size')):continue
            if dst.uid in changes:raise ValueError('同一联动部位收到多个形状，已停止整批')
            prior=before.parts[dst.uid]
            if {'mesh','modifiers'}&set(prior.manual_override_fields) or prior.source_meta.get('uncertain'):
                raise ValueError(f'{dst.name} 已手调或来源不明，请先设为结构例外或明确预演形状同步')
            a,b=refs.get(src.uid),refs.get(dst.uid)
            if not a or not b or a.type!='MESH' or b.type!='MESH':raise ValueError('联动原稿缺少网格')
            if a.modifiers or b.modifiers:raise ValueError('修改器结果不能直接联动，请选中部位预演形状同步')
            if len(a.data.vertices)!=len(b.data.vertices) or [list(f.vertices) for f in a.data.polygons]!=[list(f.vertices) for f in b.data.polygons]:
                raise ValueError('两件的拓扑不同，须先核对面来源')
            meta=src.source_meta
            if meta.get('vertex_edits'):
                free.vertices_plan(work,refs,dict(id=dst.uid,points=meta['vertex_edits']))
            else:
                spec=meta['free']
                same=free.same_topology(b.data,spec)
                if same:spec={k:deepcopy(spec[k]) for k in ('vertices','faces')}
                elif (b.data.uv_layers or len(b.material_slots)>1 or protected(dst.link,'color') or protected(dst.link,'material')
                      or 'materials' in prior.manual_override_fields):
                    raise ValueError('改变联动拓扑会丢失保留的表面，请拆出例外或单独预演')
                request=dict(id=dst.uid,update=True,mesh=spec)
                if not same and meta.get('form') and prior.source_meta.get('form'):
                    request.update(cmd='shape',kind=meta['form']['kind'],mesh={k:spec[k] for k in ('vertices','faces')})
                free.plan(work,request,refs)
                if 'form' in meta:dst.source_meta['form']=deepcopy(meta['form'])
                if 'construction' in meta:dst.source_meta['construction']=deepcopy(meta['construction'])
            notes.append((dst.uid,'geometry'))


def _shape_preview(doc,obs,r,actor):
    from ..modeling import free
    src=tx.by_id(doc,r.get('source') or r.get('source_uid'))
    ob=obs[src.uid]
    if src.source_meta.get('uncertain') or ob.type!='MESH':raise ValueError('请先确认来源并选择网格')
    work=deepcopy(doc)
    mesh=ob.data
    raw=dict(vertices=[list(v.co) for v in mesh.vertices],faces=[list(f.vertices) for f in mesh.polygons])
    ids=selected(doc,obs,r)
    for uid in ids:
        if uid==src.uid:continue
        if obs[uid].type!='MESH' or not free.same_topology(obs[uid].data,raw):
            raise ValueError('传形状要求原控制网格的点面一一对应，其他情况请使用明确的替换')
        free.plan(work,dict(id=uid,mesh=raw,update=True),obs)
        p=work.parts[uid]
        if p.link:p.link['exceptions']=sorted(set(p.link['exceptions'])|{'geometry'})
    if not set(ids)-{src.uid}:raise ValueError('请先指定接收形状的零件')
    return proposals.commit_plan(doc,work,obs,r,actor,'预演控制网格同步 · 保留各自的修改器和外观',preview_only=True)


def selected(doc,obs,r):
    ids=r.get('ids',[r['id']] if r.get('id') else [k for k,ob in obs.items() if ob.select_get()])
    if not isinstance(ids,(list,tuple)) or not ids or not all(isinstance(k,str) and k for k in ids):
        raise ValueError('请先选择零件')
    if len(ids)!=len(set(ids)):raise ValueError('零件重复')
    for key in ids:tx.by_id(doc,key)
    return list(ids)


def _create(doc,obs,r,actor):
    from ..protocol.blender_groups.actions import Plan
    plan=Plan(doc,obs,dict(r,cmd='group_array'),actor)
    plan.duplicate()
    maps=plan.result['copies']
    bases=[doc.parts[k] for k in maps[0]]
    family={p.link['family'] for p in bases if p.link}
    instances={p.link['instance'] for p in bases if p.link}
    if len(family)>1 or len(instances)>1:raise ValueError('一次从同一份联动组复制。独立零件可一起复制')
    group=next(iter(family),new_uid('family'))
    origin=next(iter(instances),new_uid('instance'))
    ops=[]
    original={}
    for p in bases:
        if p.link:
            original[p.uid]=p.link
            continue
        link=relation(dict(family=group,member=new_uid('member'),instance=origin,offset=np.eye(4)))
        ops.append(dict(cmd='edit',id=p.uid,link=link))
        original[p.uid]=link
    step={k:index for index,row in enumerate(maps) for k in row.values()}
    tokens=[new_uid('instance') for mapping in maps]
    variant=r['cmd']=='variant_copy'
    label=r.get('variant','变体')
    if variant and (not isinstance(label,str) or not label.strip()):raise ValueError('请给变体起个名字')
    for item in plan.ops:
        src=doc.parts[item['id']]
        clone=deepcopy(src)
        tx.edit(clone,item)
        base=original[src.uid]
        offset=tx.transform(clone) @ tx.transform(src).inverted() @ Matrix(base['offset'])
        i=step[item['new_id']]
        name=(label if len(tokens)==1 else f'{label} {i+1}') if variant else ''
        item['link']=relation(dict(base,instance=tokens[i],offset=offset,variant=name,
                                  exceptions=r.get('exceptions',base['exceptions'])))
        if variant:item['group']=name
        ops.append(item)
    return ops,dict(plan.result,family=group,instances=tokens)


def _members(doc,ids,whole):
    selected={k:tx.by_id(doc,k) for k in ids}
    if not all(p.link for p in selected.values()):raise ValueError('选择里有尚未联动的零件')
    instances={p.link['instance'] for p in selected.values()}
    if whole:
        return [p for p in doc.active_parts() if p.link.get('instance') in instances]
    return list(selected.values())


def _parameters(doc,ids,r):
    src=tx.by_id(doc,r.get('source',r.get('source_uid')))
    attrs=r.get('fields',['params','appearance','material_slot','collision','climbable'])
    if not isinstance(attrs,list) or not attrs:raise ValueError('请选择要传递的属性')
    ops=[]
    for uid in ids:
        if uid==src.uid:continue
        dest=tx.by_id(doc,uid)
        options={}
        for field in attrs:
            if field=='params':
                options['params']={k:deepcopy(v) for k,v in src.params.items() if not local_param(k)}
            elif field=='appearance':
                options['appearance']=deepcopy(src.appearance)
            elif field=='color':
                options.update(color=src.appearance.get('color'),color_strength=src.appearance.get('color_strength',100.),
                               custom_color_enabled=src.appearance.get('custom_color_enabled',False))
            elif field in ('material_slot','collision','climbable','is_static','size','model_visible'):
                options[field]=deepcopy(getattr(src,field))
            elif isinstance(field,str) and field.startswith('params.') and field[7:] in src.params and not local_param(field[7:]):
                options.setdefault('params',{})[field[7:]]=deepcopy(src.params[field[7:]])
            else:raise ValueError(f'不能传递 {field}，请只选设置项')
        ops.append(dict(cmd='edit',id=dest.uid,**options))
    if not ops:raise ValueError('选中一件或多件接收参数的零件，最后选参数来源')
    return ops,dict(source=src.uid)


def dispatch(doc,obs,r,actor='user',*,preview_only=False):
    from .. import command
    prior=proposals.replay(doc,r)
    if prior:return prior
    cmd=r['cmd']
    if r.get('project',doc.project_uid)!=doc.project_uid or r.get('revision',doc.revision)!=doc.revision:
        raise ValueError('稿件有变，先重新查看再改')
    result={}
    if cmd in ('linked_copy','variant_copy'):
        ops,result=_create(doc,obs,r,actor)
    elif cmd=='copy_parameters':
        if r.get('fields')==['geometry']:return _shape_preview(doc,obs,r,actor)
        ops,result=_parameters(doc,selected(doc,obs,r),r)
    else:
        ids=selected(doc,obs,r)
        chosen=_members(doc,ids,strict_bool(r.get('whole_group',cmd in ('linked_split','unlink_parts')),'整组'))
        if cmd=='link_report':
            keys={p.link['family'] for p in chosen}
            return dict(links=[dict(id=p.uid,name=p.name,**p.link) for p in doc.active_parts() if p.link.get('family') in keys])
        ops=[]
        key=new_uid('family')
        if cmd=='linked_split':
            if len({p.link['family'] for p in chosen})!=1 or len({p.link['instance'] for p in chosen})<2:
                raise ValueError('请从同一联动组里选出至少两份')
        for p in chosen:
            info=deepcopy(p.link)
            if cmd=='linked_exception':
                add=strict_bool(r.get('enabled',True),'启用例外')
                fields_requested=r.get('fields',[])
                if not isinstance(fields_requested,list) or not fields_requested or any(k not in LOCK_FIELDS for k in fields_requested):
                    raise ValueError('请选定要独立保留的属性')
                existing=set(info['exceptions'])
                info['exceptions']=sorted(existing.union(fields_requested) if add else existing.difference(fields_requested))
            elif cmd=='linked_split':info['family']=key
            elif cmd=='unlink_parts':info={}
            else:raise ValueError('未知的联动操作')
            ops.append(dict(cmd='edit',id=p.uid,link=info))
    batch=proposals.wrap(r,dict(cmd='batch',operations=ops,project=doc.project_uid,revision=doc.revision,
                                label=r.get('label',TITLES[cmd])))
    answer=proposals.preview(doc,obs,batch,actor) if preview_only or r.get('preview_only') else command(batch,actor=actor)
    answer.update(result)
    return answer


def draw(layout,context,button):
    p=context.scene.qx
    layout.prop(p,'show_links',icon='TRIA_DOWN' if p.show_links else 'TRIA_RIGHT',emboss=False)
    if not p.show_links:return
    box=layout.box()
    active=context.active_object
    key=active.get('qx_id') if active else None
    if not key:
        box.label(text='选中一件后可单独锁定属性')
        button(box,'登记我的物体','sync','FILE_REFRESH')
        return
    try:part=live.read(context.scene).parts.get(key)
    except ValueError:part=None
    if not part:
        button(box,'重新同步','sync','FILE_REFRESH')
        return
    ids=[ob.get('qx_id') for ob in context.selected_objects if ob.get('qx_id')]
    box.label(text=part.name,icon='OBJECT_DATA')
    grid=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
    for field,label in PROTECT:
        locked=bool(part.locks.get(field))
        button(grid,label,dict(cmd='lock',id=key,locks={field:not locked}),'LOCKED' if locked else 'UNLOCKED')
    if len(ids)>1:
        button(box,'传参数给其余选中件',dict(cmd='copy_parameters',source=key,ids=ids),'DUPLICATE')
        button(box,'预演传形状（保留材质）',dict(cmd='copy_parameters',source=key,ids=ids,fields=['geometry']),'MESH_DATA')
    box.prop(p,'link_offset')
    box.prop(p,'link_count')
    button(box,'联动复制',dict(cmd='linked_copy',ids=ids,count=p.link_count,offset=list(p.link_offset)),'LINKED')
    box.prop(p,'variant_label')
    button(box,'另做一版',dict(cmd='variant_copy',ids=ids,variant=p.variant_label,offset=list(p.link_offset)),'COPYDOWN')
    if part.link:
        info=part.link
        box.label(text=info['variant'] or '联动组 '+info['family'][-5:])
        box.prop(p,'link_exception')
        exception=p.link_exception in info.get('exceptions',[])
        button(box,'恢复跟随' if exception else '这里保留不同',dict(cmd='linked_exception',id=key,
               fields=[p.link_exception],enabled=not exception),'UNLINKED' if exception else 'LINKED')
        row=box.row(align=True)
        button(row,'解除联动',dict(cmd='unlink_parts',ids=ids))
        if len(ids)>1:button(row,'另成一组',dict(cmd='linked_split',ids=ids))
