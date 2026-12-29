"""只对独立场景的实物烘焙。原版节点显示坐标先反 X，再交换 YZ。"""
import bpy,math
from mathutils import Quaternion,Matrix
from ..config import WORK,checked_path,available
from ..project import transaction,rollback
from ..commands import factory
from . import reedit

def bake(src,data,result):
    path=available(checked_path(WORK/'动作'/(src.stem+' · 播放.blend'),{'.blend'},write=True))
    path.parent.mkdir(parents=True,exist_ok=True)
    parts=reedit.read_parts(reedit.P.import_gia_bytes(data,name=src.stem),'preview')
    nodes={node['guid']:node for node in result['nodes'] if node.get('type')=='object'}
    timeline=result['timeline']
    poses=result.pop('poses')
    before=rollback.ids()
    scene=bpy.data.scenes.new(timeline['name'])
    objects={}
    roots={}
    try:
        scene.frame_start=1
        scene.frame_end=len(poses)
        scene.render.fps=timeline['fps']
        scene['source_sha256']=result['sha256']
        create=reedit.object_factory(factory)
        for part in parts:
            if part.kind not in ('primitive','group','native','proxy'):continue
            guid=part.source_meta['source_guid']
            owner=part.source_meta.get('source_owner')
            if guid not in nodes and owner not in nodes:continue
            if part.kind=='proxy':raise ValueError('缺少动画实物 '+part.name)
            obj=create(part)
            obj['source_guid']=str(guid)
            obj.matrix_world=transaction.transform(part)
            objects[part.uid]=obj
            scene.collection.objects.link(obj)
            if part.kind=='primitive' and obj.data:
                col=bytes.fromhex(part.appearance.get('color','#dddddd')[1:])
                mat=bpy.data.materials.new(part.name)
                mat.diffuse_color=(*[(x/255)**2.2 for x in col[:3]],1.)
                obj.data.materials.append(mat)
            if owner is None:
                roots[guid]=obj
                obj.rotation_mode='QUATERNION'
            else:
                root=roots[owner]
                # 仅继承刚体运动，保持原文件中已经合成过的缩放。
                pivot=root.matrix_world.copy()
                obj.parent=root
                obj.matrix_parent_inverse=pivot.inverted()
        if set(nodes)!=set(roots) or not any(o.type=='MESH' for o in objects.values()):
            raise ValueError('没有完整的可播放物件')
        for guid,obj in roots.items():
            prev=None
            for frame,row in enumerate(poses,1):
                pose=row['world'][nodes[guid]['id']]
                x,y,z=pose['pos']
                a,b,c,w=pose['rot']
                if not all(math.isfinite(i) for i in (x,y,z,a,b,c,w)):raise ValueError('无效动画姿态')
                rot=Quaternion((w,-a,c,b))
                if prev and prev.dot(rot)<0:rot.negate()
                prev=rot
                obj.location=(-x,z,y)
                obj.rotation_quaternion=rot
                for field in ('location','rotation_quaternion'):
                    if not obj.keyframe_insert(data_path=field,frame=frame):raise ValueError('关键帧写入失败')
        scene.frame_set(1)
        bpy.data.libraries.write(str(path),{scene},fake_user=True,compress=True)
        with bpy.data.libraries.load(str(path)) as (source,_):
            if len(source.objects)!=len(objects) or not source.actions:raise ValueError('播放副本缺件或缺动画')
        return dict(path=str(path),frames=len(poses),animated=len(roots),message='已另存播放稿 '+str(path))
    finally:
        bpy.data.scenes.remove(scene)
        for ob in objects.values():
            if ob.as_pointer() not in before and not ob.users_scene:bpy.data.objects.remove(ob,do_unlink=True)
        rollback.remove_new_owned(before)
