"""从当前回执生成可独立保存的拼装稿。原稿的对象、历史与视图不共用。"""
import bpy
from ..bridge import workspace
from ..project import live
from . import exchange,reedit

def branch(doc,obs,r,actor):
    from ..commands import factory
    original=bpy.context.scene
    if actor!='user' and original.get('qx_edit_limit'):
        raise ValueError('作者限定了编辑范围，不能跨稿新建可编辑拼装')
    meta=exchange.require_current(doc,r)
    if not meta.get('origins'):raise ValueError('请先在当前稿导出含零件的 GIA')
    path=meta['path']
    if not exchange.verify(doc,obs,dict(path=path)).get('checked'):
        raise ValueError('文件尚未通过实物回读')
    from . import rebase
    merge=None
    if r.get('previous'):
        if actor!='user' and not r.get('inspect'):
            raise ValueError('冲突取舍只能由作者在原稿另存')
        merge=rebase.compare(doc,meta,r)
        if r.get('inspect'):return merge
    elif r.get('inspect') or 'choices' in r or r.get('merge_token'):
        raise ValueError('请指定旧拼装稿 previous')
    name=r.get('name') or doc.name+' · 可编辑拼装'
    opened=workspace.manage(doc,dict(action='open',activate=True,name=name))
    scene=bpy.context.scene
    try:
        new=live.read(scene)
        result=reedit.load(new,{},dict(path=path,_actor=actor),factory)
        new,objects,_=live.sync()
        origin=dict(project=doc.project_uid,revision=doc.revision,path=path,sha256=meta['sha256'])
        parts={}
        for part in new.active_parts():
            guid=str(part.source_meta.get('source_guid'))
            if guid not in meta['origins']:continue
            if guid in parts:raise ValueError('拼装编号重复')
            parts[guid]=part.uid
            piece=meta['origins'][guid]
            parents=[doc.parts[k] for k in piece.get('parts',[piece['part']])]
            guard=any(p.manual_override_fields or any(p.locks.values()) or p.source_meta.get('manual_origins')
                      or p.anchors or p.link or p.gameplay_mounts or p.params.get('qx_keep') for p in parents)
            part.source_meta['assembly_origin']=dict(origin,piece=piece,protected=bool(guard))
        if set(parts)!=set(meta['origins']):raise ValueError('回读件与原件映射不完整')
        if result['documents'][0]['sha256']!=meta['sha256']:raise ValueError('回读期间文件发生变化')
        new.settings['qx_branch']=dict(origin)
        rebase.stamp(new,meta)
        if merge:
            result['merge']=rebase.transfer(new,objects,parts,merge)
            for guid in merge[3]:parts.pop(guid)
            result['revision']=new.revision
        new.name=name
        live.write(scene,new,objects)
        scene.qx.mode='static_entities'
        return dict(result,origin=origin,pieces=parts,message=f'已另建可编辑拼装稿 · {len(new.exportable_parts())} 件，保存 .blend 保留两份稿')
    except Exception:
        workspace._active(original)
        if scene!=original and scene.name in bpy.data.scenes:bpy.data.scenes.remove(scene)
        raise
