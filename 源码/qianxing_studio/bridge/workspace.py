"""把纳西妲 ProjectStore 的标签映射到当前 Blender 文件的 Scene 数据块。
关闭只收起标签，保留其对象、历史和 Blender 原生数据。各稿的身份用 project_uid 锁定。
"""
import math
import bpy
from ..project import live, patch
from ..project.schema import ProjectDocument
from ..protocol.appearance import strict_bool

LIMIT = 32
ARCHIVED = "qx_closed_tab"


_metadata={}


def metadata(scene,doc=None):
    # 列 32 份稿件时只留小摘要，不把所有物件、历史和嵌入的 GIA 一起留在内存中。
    key=scene.as_pointer()
    code=hash(scene.get(live.KEY,''))
    if key not in _metadata or _metadata[key][0]!=code:
        if doc is None:doc=live.read(scene)
        _metadata[key]=(code,dict(id=doc.project_uid,name=doc.name,revision=doc.revision,source='Blender',
                                  nodeCount=len(doc.active_parts()),hasTerrain=bool(doc.settings.get('terrain')),
                                  atmosphere=doc.settings.get('atmosphere','studio')))
    return dict(_metadata[key][1],blenderName=scene.name)


def entries(current=None):
    result={}
    for scene in bpy.data.scenes:
        if live.KEY not in scene or scene.library:continue
        row=metadata(scene,current if scene==bpy.context.scene else None)
        uid=row['id']
        if uid in result:
            raise ValueError("有两份场景使用同一稿件编号。请在 Blender 中保留一份或重新导入副本")
        result[uid]=(scene,row)
    return result


def summary(current=None):
    active=bpy.context.scene
    opened,archived=[],[]
    for scene,row in entries(current).values():
        (archived if scene.get(ARCHIVED,False) and scene!=active else opened).append(row)
    return dict(activeSceneId=metadata(active,current)['id'],scenes=opened,archived=archived,
                limit=LIMIT,message=f"已打开 {len(opened)} 份 · 收起 {len(archived)} 份")


def _active(scene):
    window=bpy.context.window
    if not window or bpy.context.mode!='OBJECT':
        raise ValueError('切换稿件前先回到物体模式')
    if window.scene!=scene:
        window.scene=scene
        bpy.context.view_layer.update()
    if window.scene!=scene:
        raise ValueError('Blender 没有切换场景')
    if ARCHIVED in scene:
        del scene[ARCHIVED]
    from ..project.picking import frames
    frames.invalidate()


def _new(name,activate):
    if not isinstance(name,str) or not name.strip() or len(name)>120:
        raise ValueError("稿件名称需要 1 至 120 个字")
    scene=bpy.data.scenes.new(name.strip())
    old=bpy.context.scene
    try:
        doc=ProjectDocument(name=name.strip())
        live.write(scene,doc,{})
        if activate:
            _active(scene)
        return doc.project_uid
    except Exception:
        if bpy.context.scene==scene:
            _active(old)
        bpy.data.scenes.remove(scene)
        raise


def manage(doc,r):
    action=r.get('action','list')
    if action=='list':
        return summary(doc)
    if bpy.context.mode!='OBJECT':
        raise ValueError('请先回到物体模式')
    states=entries(doc)
    opened={key:sc for key,(sc,_) in states.items() if not sc.get(ARCHIVED) or sc==bpy.context.scene}
    key=r.get('sceneId')
    if action=='open':
        if len(opened)>=LIMIT:
            raise ValueError(f'最多同时打开 {LIMIT} 个场景窗口')
        key=_new(r.get('name') or '未命名场景',strict_bool(r.get('activate',True),'activate'))
    elif action in ('activate','close'):
        if not isinstance(key,str) or key not in states:
            raise ValueError("场景窗口不存在")
        scene=states[key][0]
        if action=='activate':
            if key not in opened and len(opened)>=LIMIT:
                raise ValueError(f'最多同时打开 {LIMIT} 个场景窗口')
            _active(scene)
        else:
            if key not in opened:
                raise ValueError('这份稿件已经收起')
            if scene==bpy.context.scene:
                pos=list(opened).index(key)
                del opened[key]
                if opened:
                    _active(list(opened.values())[min(pos,len(opened)-1)])
                else:
                    _new('未命名场景',True)
            scene[ARCHIVED]=True
    else:
        raise ValueError("未知的多稿操作")
    return dict(summary(),sceneId=key,revision=metadata(bpy.context.scene)["revision"])


def get(doc,obs,r):
    uid=r.get('sceneId',doc.project_uid)
    active=uid==doc.project_uid
    if not active:
        records=entries(doc)
        if uid not in records:raise ValueError("没找到这份稿件")
        sc=records[uid][0]
        doc=live.read(sc)
        obs={}
    project=dict(schema='qianxing/1',name=doc.name,settings={k:v for k,v in doc.settings.items() if k in patch.SETTINGS},design=doc.design)
    if strict_bool(r.get('includeDefinitions',True),'includeDefinitions'):
        project['definitions']=doc.definitions
    parts=doc.active_parts()
    if strict_bool(r.get('includeNodes',True),'includeNodes'):
        project['nodes']=[node(p) for p in parts]
    return dict(sceneId=uid,project=project,revision=doc.revision,nodeCount=len(parts),active=active,
                axis='Z_UP',units='m',angles='XYZ degrees',source='Blender',
                selected=[k for k,o in obs.items() if active and o.select_get()],
                message=f"{doc.name} · 第 {doc.revision} 版 · {len(parts)} 件")


def node(p):
    return dict(id=p.uid,name=p.name,assetId=str(p.prefab_id or p.shape or p.kind),
            position=list(p.location),rotation=[math.degrees(v) for v in p.rotation_euler],scale=list(p.scale),
            visible=p.state=='normal',layer=p.export_group,collision=p.collision,climb=p.climbable,
            modelVisible=p.model_visible,is_static=p.is_static,appearance=p.appearance,locks=p.locks,
            parent=p.parent_uid,params=p.params,role=p.semantic_role,export_enabled=p.export_enabled)


def replacement(doc,r):
    project=r.get('project')
    if not isinstance(project,dict) or project.get('schema') not in ('qianxing/1','nahidagia/1'):
        raise ValueError('需要工坊场景或纳西妲场景')
    nodes=project.get('nodes')
    if not isinstance(nodes,list) or any(not isinstance(n,dict) for n in nodes):
        raise ValueError("nodes 必须是一组物件")
    definitions=project.get('definitions',{})
    if not isinstance(definitions,dict):
        raise ValueError("组合定义必须是对象")
    if 'terrain' in project and project['terrain']:
        raise ValueError('不能通过零件替换丢弃地形，请保留原文件并单独导入地形')
    if project.get('schema')=='nahidagia/1':
        nodes=[_native_axes(n) for n in nodes]
        definitions={k:dict(v,components=[_native_axes(n) for n in v['components']]) for k,v in definitions.items()}
    requested=set()
    def remember(row):
        patch.verify_node(row)
        if 'id' in row:
            if row['id'] in requested:raise ValueError("节点编号不能重复")
            requested.add(row['id'])
        for child in row.get('decorations',[]):remember(child)
    for row in nodes:remember(row)
    before={p.uid:p for p in doc.active_parts()}
    removed=set(before)-requested
    # Patch 会递归移除子件。只把每棵待移除树的根交给它。
    explicit_hosts={row['id'] for row in nodes if 'decorations' in row and row.get('id') in before}
    roots=[k for k,p in before.items() if k in removed and p.parent_uid not in removed|explicit_hosts]
    updates=[]
    for n in nodes:
        if n.get('id') not in before:
            continue
        part=before[n['id']]
        old=node(part)
        # 不要把未修改的隐藏属性、外观和锁又写一遍。仅生成真正不同的字段。
        row={k:v for k,v in n.items() if k=='id' or k not in old or not live.same(old[k],v)}
        if row.keys()-{'id'}:updates.append(row)
    ops=dict(name=project.get('name',doc.name),settings=project.get('settings',{}),
             design=project.get('design'),upsertDefinitions=definitions,
             removeDefinitions=sorted(doc.definitions.keys()-definitions.keys()),removeNodes=roots,
             updateNodes=updates,addNodes=[n for n in nodes if n.get('id') not in before])
    return dict(cmd='scene_patch',ops=ops,revision=r.get('revision'),
                project=r.get('sceneId',doc.project_uid),label='替换稿件内容',
                **{k:r[k] for k in ('op_id','preview_only') if k in r})


def _native_axes(row):
    from ..protocol.math3d import native_to_blender_pos, native_to_blender_scale, native_to_blender_rot_rad
    node=row.copy()
    if 'position' in node:node['position']=list(native_to_blender_pos(node['position']))
    if 'rotation' in node:node['rotation']=[math.degrees(v) for v in native_to_blender_rot_rad(node['rotation'])]
    if 'scale' in node:node['scale']=list(native_to_blender_scale(node['scale']))
    if 'decorations' in node:
        node['decorations']=[_native_axes(x) for x in node['decorations'] or []]
    if node.get('modelVisible') is None:node.pop('modelVisible',None)
    return node


def preflight(r,actor):
    """对另一份工程，单独生成真实网格、编码并从内存读回，绝不在主稿中试放。"""
    from ..commands import factory
    from ..project import transaction,rollback
    from ..preview.render import studio
    from ..io import exchange
    from ..spatial import collisions
    if r.get('selected'):
        raise ValueError('外部工程没有当前选区，请先检查完整工程')
    doc=ProjectDocument()
    plan=patch.ScenePatch(doc,actor)
    plan.compile(replacement(doc,dict(r,revision=doc.revision,sceneId=doc.project_uid)))
    work=plan.work
    transaction.validate(doc,work,live.diff(doc,work),actor=actor)
    original=rollback.ids()
    try:
        with studio() as (scene,owned):
            objects={}
            for part in work.active_parts():
                ob=factory(part)
                scene.collection.objects.link(ob)
                ob['qx_id']=part.uid
                ob['qx_prefab']=str(part.prefab_id or '')
                transaction.place(ob,part,live.TRANSFORMS)
                objects[part.uid]=ob
            bpy.context.view_layer.update()
            live.update_observed(work,objects,list(objects))
            from .contracts import EXTRA
            params={k:r[k] for k in EXTRA['scene_export'] if k in r and k not in ('path','directory','replace')}
            result=exchange.export(work,objects,dict(cmd='preflight',**params))
            result.update(valid=True,nodeCount=len(objects),collisions=collisions.report(work,objects),
                          exportReady=not result['geometry']['unchecked'],source='external',revision=None)
            return result
    finally:
        rollback.remove_new_owned(original)
