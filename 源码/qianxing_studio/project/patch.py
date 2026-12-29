"""一次处理物件、装饰、组合定义与工程设置。输入来自纳西妲 backend/core/scene.py:666。
内部变换一律 Blender 世界坐标。组合子件和装饰为相对坐标，旋转均以度为单位。
"""
from __future__ import annotations
from collections import defaultdict
from copy import deepcopy
import math
import bpy
import numpy as np
from mathutils import Vector,Matrix,Euler
from . import batches,live,transaction as tx,proposals
from .schema import PartRecord,new_uid
from .fingerprint import _digest
from ..assets import native
from .. import protocol as P
from ..protocol.appearance import strict_bool
from ..protocol.appearance_fields import APPEARANCE_KEYS

SETTINGS={'snap','rotateSnap','groundHeight','atmosphere','lampGlow','grid'}
APPEARANCE={'colorOverrideDecorations':'override_decor_color','colorMode':'blend_mode','opacity':'color_strength',
            'customMaterialEnabled':'custom_material_enabled','materialOverrideDecorations':'override_decor_material',
            'fillMaterial':'fill_material','customFinishEnabled':'custom_finish_enabled',
            'finishOverrideDecorations':'override_decor_finish','finishMode':'finish_mode','tint':'color'}
NODE_FIELDS={'id','assetId','name','locked','visible','layer','collision','climb','modelVisible','position','rotation',
             'scale','decorations','alignToGround','groundY','size','group','kind','parent','locks','params','role',
             'appearance','is_static','color_strength','align_to_ground','ground_z','template_id','export_enabled',
             'anchors','material_slot','climbable','model_visible','out_of_range_display_mode','enable_out_of_range_run',
             *APPEARANCE_KEYS,*APPEARANCE.values()}


def number(x,label,lo=-1.e6,hi=1.e6):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi:
        raise ValueError(f'{label} 要在 {lo:g} 至 {hi:g} 之间')
    return x


def update_project(work,item):
    attrs={'name':str,'design':(dict,type(None)),'settings':dict,'upsertDefinitions':dict,'removeDefinitions':list}
    for k,t in attrs.items():
        if k in item and not isinstance(item[k],t):raise ValueError(f'工程设置 {k} 的类型不正确')
    if 'name' in item and not item['name'].strip():raise ValueError('工程名称不能为空')
    settings=deepcopy(work.settings)
    incoming=item.get('settings',{})
    if incoming.keys()-SETTINGS:raise ValueError(f'未知的工程设置 {sorted(incoming.keys()-SETTINGS)}')
    settings.update(incoming)
    if incoming:
        for k,d,a,b in [('snap',1,0,100),('rotateSnap',15,1,180),('groundHeight',0,-1.e6,1.e6)]:
            settings[k]=number(settings.get(k,d),k,a,b)
        if settings.setdefault('atmosphere','studio') not in ('studio','daylight','sunset','night'):
            raise ValueError('未知的场景光照预设')
        for k in ('grid','lampGlow'):strict_bool(settings.setdefault(k,True),k)
    defs=deepcopy(work.definitions)
    defs.update(deepcopy(item.get('upsertDefinitions',{})))
    for k in item.get('removeDefinitions',[]):
        if k not in defs:raise ValueError('组合定义不存在 '+str(k))
        del defs[k]
    if set(item)&{'upsertDefinitions','removeDefinitions'}:validate_definitions(defs)
    work.definitions=defs
    work.settings=settings
    if 'name' in item:work.name=item['name']
    if 'design' in item:work.design=deepcopy(item['design'])


def node_id(row,default=None):
    return batches.uid(row.get('id',default) or new_uid())


def asset_id(row):
    raw=row.get('assetId',row.get('template_id',row.get('kind')))
    if raw is None or type(raw) not in (str,int) or not str(raw).strip():raise ValueError('请指定素材编号或白模种类')
    return str(raw)


def asset(key):
    if key in ('empty_host',str(P.HOST_PREFAB_ID)):return 'empty_host',P.HOST_PREFAB_ID,'空宿主'
    if key in ('triangle_patch',str(P.TRIANGLE_PATCH_PREFAB_ID)):return 'triangle_patch',P.TRIANGLE_PATCH_PREFAB_ID,'直角三角片'
    if key in P.PRIMITIVE_SPECS:
        spec=P.get_primitive_spec(key)
        return key,spec['prefab_id'],spec['zh']
    if key.isdecimal() and int(key) in P.PREFAB_ID_TO_PRIMITIVE:
        return asset(P.PREFAB_ID_TO_PRIMITIVE[int(key)])
    row=native.entry(key)
    template=int(key) if key.isdecimal() and key!=str(row['id']) else row.get('templateId')
    if not template:raise ValueError(f"{row['name']} 尚未关联千星编号，无法放入")
    return row.get('primitive'),template,row['name']


def validate_definitions(defs):
    heights={}
    captured={token for d in defs.values() if isinstance(d,dict) for token in d.get('captured',{})}
    def visit(key,stack):
        if key in stack:raise ValueError('组合定义互相引用 '+' → '.join(stack+[key]))
        if key not in defs:
            if key in captured and key.startswith('qxmesh:'):return 0
            asset(key)
            return 0
        if key in heights:return heights[key]
        if len(stack)>=8:raise ValueError('组合层数不能超过 8')
        d=defs[key]
        if isinstance(d,dict) and d.get('qx_recipe'):
            from ..modeling import recipes
            recipes.validate_definition(d)
            heights[key]=1
            return 1
        if not isinstance(d,dict) or not isinstance(d.get('components'),list) or not d['components']:
            raise ValueError(f'组合 {key} 缺少组件')
        ids=set()
        height=0
        for i,n in enumerate(d['components']):
            if not isinstance(n,dict):raise ValueError(f'组合 {key} 的第 {i+1} 项不正确')
            verify_node(n)
            uid=node_id(n,f'component_{i}')
            if uid in ids:raise ValueError('组合内重复的部件编号 '+uid)
            ids.add(uid)
            height=max(height,1+visit(asset_id(n),stack+[key]))
        if height>8:raise ValueError('组合层数不能超过 8')
        heights[key]=height
        return height
    for k in defs:
        if not isinstance(k,str) or not k.strip():raise ValueError('组合编号必须是非空的字符串')
        visit(k,[])


def verify_node(row):
    if not isinstance(row,dict):raise ValueError('请用字典描述物件')
    bad=row.keys()-NODE_FIELDS
    if bad:raise ValueError(f'不认识这些物件属性 {sorted(bad)}')
    for k in ('name','id','layer','role','group'):
        if k in row and (not isinstance(row[k],str) or not row[k].strip()):raise ValueError(f'{k} 必须是非空名字')
    for k in ('visible','locked','climb','collision','alignToGround','align_to_ground','modelVisible'):
        if k in row:strict_bool(row[k],k)
    for k in ('scale','rotation','position','size'):
        if k in row:
            val=tx.vec3(row[k],k)
            if k=='scale' and min(map(abs,val))<1.e-7:raise ValueError('不能使用零缩放')
    if 'decorations' in row and not isinstance(row['decorations'],list):raise ValueError('子装饰需要列表')
    if 'groundY' in row:number(row['groundY'],'地面高度')


def native_part(request):
    if asset_id(request).startswith('qxmesh:'):
        from ..modeling.collection import member
        return member(asset_id(request),request)
    shape,tid,name=asset(asset_id(request))
    if shape:
        return tx.new_part(dict(request,kind=shape))
    key=asset_id(request)
    row=native.entry(key)
    vertices,_=native.actual(key)
    base=np.ptp(vertices,axis=0)
    p=PartRecord(batches.uid(request.get('id') or new_uid()),request.get('name') or name,'native',
                 prefab_id=tid,size=base.tolist(),appearance=P.normalize_appearance({}).to_dict(),
                 source_meta=dict(asset_key=key,asset_identity=row['identity'],model_sha256=row.get('sha256')))
    tx.edit(p,request)
    return p


def change_template(part,key):
    """仅替换模板与相应的单位尺寸。稳定身份、变换、挂接点和外观保持不动。"""
    if part.kind not in ('primitive','native'):raise ValueError('只能直接换原件或白模')
    if part.mesh_digest and part.mesh_digest!=part.source_meta.get('canonical_mesh'):
        raise ValueError(f'{part.name} 的网格有手改，请先保留手改件再另放新件')
    if {'modifiers','materials'}&set(part.manual_override_fields):
        raise ValueError(f'{part.name} 有手改的修改器或材质，保留原件，请另放新件')
    key=str(key)
    shape,tid,_=asset(key)
    if shape=='empty_host':raise ValueError('替换为空根请用组装的换根命令')
    part.kind='primitive' if shape else 'native'
    part.prefab_id=tid
    part.shape=shape
    unit=P.get_primitive_spec(shape,include_extra=True)['unit_size_blender'] if shape else np.ptp(native.actual(key)[0],axis=0)
    part.size=[abs(float(x)*s) for x,s in zip(unit,part.scale)]
    part.params['source_asset']=key
    part.source_meta.pop('model_sha256',None)
    part.source_meta.pop('asset_key',None)
    part.source_meta.pop('asset_identity',None)
    if not shape:
        row=native.entry(key)
        part.source_meta.update(asset_key=key,asset_identity=row['identity'],model_sha256=row.get('sha256'))


def apply_template(ob,p,prior,factory):
    if any((ob.type!='MESH',bool(ob.modifiers),ob.data.shape_keys is not None,
            bool(ob.data.library),bool(ob.data.animation_data))):
        raise ValueError(f'{ob.name} 已经绑定手动造型数据，请新建替换件再决定是否保留原稿')
    if not factory:
        from ..commands import factory
    fresh=factory(p)
    try:
        if fresh.type!='MESH':raise ValueError('只能用实物模板替换实物')
        ob.data=fresh.data
        for sl in ob.material_slots:
            if sl.link=='OBJECT':
                sl.material=None
                sl.link='DATA'
        if p.kind=='native' and p.appearance.get('custom_color_enabled'):
            from .colors import rgba
            ob.color=rgba(p.appearance['color'])
    finally:bpy.data.objects.remove(fresh)


def points(p):
    if p.uid in bpy.context.scene.get(live.LINKS,{}):
        ob=bpy.context.scene[live.LINKS][p.uid]
        if ob and ob.type in ('MESH','CURVE','FONT','SURFACE') and str(p.prefab_id or '')==ob.get('qx_prefab',''):
            ev=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
            m=ev.to_mesh()
            try:
                flat=np.empty(len(m.vertices)*3,dtype=np.float32)
                m.vertices.foreach_get('co',flat)
                return flat.reshape((-1,3)).astype(float)
            finally:ev.to_mesh_clear()
    if p.source_meta.get('collection_sample'):
        from ..modeling.collection import points as captured_points
        return captured_points(p.source_meta['collection_sample'])
    if p.kind=='native':
        return native.actual(p.prefab_id)[0]
    if p.kind=='primitive':
        from ..modeling.primitives import canonical
        return np.asarray(canonical(P.get_primitive_spec(p.shape,include_extra=True))[0])
    raise ValueError(p.name+' 找不到可用的支撑面')


def low_point(p):
    raw=points(p)
    if not len(raw):raise ValueError('没有可用的支撑面 '+p.name)
    m=np.asarray(tx.transform(p))
    return float((raw@m[2,:3]).min()+m[2,3])


def place_on_floor(work,part,item):
    floor=number(item.get('ground_z',item.get('groundY',work.settings.get('groundHeight',0.))),'贴地高')
    part.location[2]+=floor-low_point(part)


def local_matrix(row):
    p=tx.vec3(row.get('position',[0,0,0]))
    r=tx.vec3(row.get('rotation',[0,0,0]))
    scale=tx.vec3(row.get('scale',[1,1,1]))
    return Matrix.LocRotScale(Vector(p),Euler(tuple(map(math.radians,r)),'XYZ'),Vector(scale))


def decompose(matrix,preferred):
    p,q,s=live.signed_trs(matrix,preferred)
    if not np.allclose(matrix,Matrix.LocRotScale(p,q,s),rtol=1.e-6,atol=2.e-6):raise ValueError('这组旋转和非等比缩放合起来会斜切')
    return dict(position=list(p),rotation=list(map(math.degrees,q.to_euler('XYZ'))),scale=list(s))


def fields(row):
    verify_node(row)
    omit={'assetId','kind','template_id','visible','locked','decorations'}
    aliases=dict(layer='group',climb='climbable',modelVisible='model_visible',**APPEARANCE)
    r={aliases.get(k,k):deepcopy(v) for k,v in row.items() if k not in omit}
    if 'visible' in row:r['state']='normal' if row['visible'] else 'temp_hidden'
    if 'locked' in row:r['locks']=dict(r.get('locks',{}),all=row['locked'])
    return r


class ScenePatch:
    """先在工作副本按稳定身份把混合操作解开。最后统一校验，整批只有一条历史。"""
    def __init__(self,doc,actor):
        self.doc=doc
        self.actor=actor
        self.work=deepcopy(doc)
        self.actions=[]
        self.added=[]
        self.updated=[]
        self.removed=[]
        self.indices=defaultdict(set)
        for p in self.work.active_parts():self.indices[p.parent_uid].add(p.uid)

    def send(self,op):
        key=batches.apply_one(self.work,op,self.actor)
        self.actions.append(op)
        if key!='@project':
            p=self.work.parts[key]
            if op['cmd'] in ('native','create','copy'):
                self.indices[p.parent_uid].add(key)
                self.added.append(key)
            elif op['cmd']=='delete':
                self.indices[p.parent_uid].discard(key)
                self.removed.append(key)
            else:self.updated.append(key)
        from .limits import MAX_PARTS,capacity
        if len(self.added)-len(self.removed)>MAX_PARTS:
            current=len(self.work.active_parts())
            capacity(current,max(0,current-len(self.added)),title='展开组合后本稿')
        return key

    def remove(self,k):
        tx.by_id(self.work,k)
        for child in sorted(self.indices[k]):self.remove(child)
        self.send(dict(cmd='delete',id=k))

    def children(self,uid):
        for child in sorted(self.indices[uid]):
            yield self.work.parts[child]
            yield from self.children(child)

    def ground(self,k,row):
        if not row.get('alignToGround',row.get('align_to_ground',False)):return
        p=self.work.parts[k]
        z=number(row.get('ground_z',row.get('groundY',self.work.settings.get('groundHeight',0.))),'贴地高')
        members=[p,*self.children(k)]
        heights=[low_point(x) for x in members if x.kind!='group']
        if not heights:raise ValueError('组合没有可贴地的物件')
        dz=z-min(heights)
        for i in members:self.send(dict(cmd='edit',id=i.uid,translate=[0,0,dz]))

    def add(self,row,parent=None,component=False,path=''):
        r=fields(row)
        key=asset_id(row)
        ref=node_id(row)
        idx='member_'+_digest([parent,ref])[:22] if component else ref
        r['id']=idx
        d=self.work.definitions.get(key)
        if parent:
            host=tx.by_id(self.work,parent)
            r['parent']=parent
            r.setdefault('group',host.export_group)
            if 'size' in row:
                raise ValueError('相对父件的子件请使用倍率，避免把世界尺寸误作相对尺寸')
            r.update(decompose(tx.transform(host)@local_matrix(row),row.get('scale',[1.,1.,1.])))
        r.pop('alignToGround',None)
        r.pop('align_to_ground',None)
        r.setdefault('params',{})
        r['params'].update(source_asset=key)
        if component:
            r['params'].update(component_ref=ref,definition_path=path)
        if d is not None:
            if row.get('decorations'):raise ValueError('组合本身不能再挂装饰，请选它的实物子件')
            r['params'].update(qx_tree='ASSEMBLY',qx_root_kind='EMPTY',qx_root_size=[.1]*3,definition=key)
            r.setdefault('name',d.get('name') or key)
            self.send(dict(r,cmd='create',kind='empty_host',model_visible=False,collision=False))
            for i,child in enumerate(d['components']):
                self.add(dict(child,id=node_id(child,f'component_{i}')),idx,True,path+'/'+key)
        else:
            if key.startswith('qxmesh:'):
                from ..modeling.collection import data
                name=data(key).name
            else:shape,tid,name=asset(key)
            r.setdefault('name',name)
            r.setdefault('collision',True)
            self.send(dict(r,cmd='native',assetId=key))
            for i,child in enumerate(row.get('decorations',[])):
                child=dict(child,params=dict(child.get('params',{}),child_order=i))
                self.add(child,idx,component,path)
        self.ground(idx,row)
        return idx

    def update(self,row,host=None):
        r=fields(row)
        k=row.get('id')
        if not k:raise ValueError('更新需要稳定的零件编号')
        p=tx.by_id(self.work,k)
        if host and p.parent_uid!=host:raise ValueError('此装饰不属于指定物件')
        r.pop('alignToGround',None)
        r.pop('align_to_ground',None)
        if host and {'position','rotation','scale'}&r.keys():
            m=tx.transform(tx.by_id(self.work,host))
            local=decompose(m.inverted()@tx.transform(p),p.scale)
            local.update({t:r[t] for t in ('position','rotation','scale') if t in r})
            r.update(decompose(m@local_matrix(local),p.scale))
        if {'assetId','template_id','kind'}&row.keys():
            key=asset_id(row)
            if key!=p.params.get('source_asset') and key!=str(p.prefab_id):
                if key in self.work.definitions or p.kind=='group':
                    raise ValueError('替换整个组合请先保留原组，再添加新定义')
                r['replacement']=key
        before=tx.transform(p)
        self.send(dict(r,cmd='edit'))
        after=tx.transform(self.work.parts[k])
        if not np.allclose(before,after,rtol=1.e-7,atol=1.e-7):
            delta=after @ before.inverted()
            for child in list(self.children(k)):
                next_pose=decompose(delta @ tx.transform(child),child.scale)
                self.send(dict(cmd='edit',id=child.uid,**next_pose))
        if 'decorations' in row:
            pending=set(self.indices[k])
            for child in row['decorations']:
                if child.get('id') in pending:
                    self.update(child,k)
                    pending.remove(child['id'])
                else:self.add(child,k)
            for stale in sorted(pending):self.remove(stale)
        self.ground(k,row)

    def decorations(self,row):
        if not isinstance(row,dict) or not row.get('nodeId'):raise ValueError('挂子件时请先指定父件')
        host=row['nodeId']
        p=tx.by_id(self.work,host)
        if p.kind=='group':raise ValueError('请选组合中的一个实物作为父件')
        if row.keys()-{'nodeId','remove','add','update'}:raise ValueError('无效的子装饰操作')
        for k in row.get('remove',[]):
            if k not in self.indices[host]:raise ValueError(f'找不到该父件下的装饰 {k}')
            self.remove(k)
        for item in row.get('add',[]):self.add(item,host)
        for item in row.get('update',[]):self.update(item,host)

    def compile(self,r):
        ops=r.get('ops')
        types=dict(name=str,settings=dict,upsertDefinitions=dict,removeDefinitions=list,
                   removeNodes=list,addNodes=list,updateNodes=list,patchDecorations=list,design=(dict,type(None)))
        if not isinstance(ops,dict) or not ops:raise ValueError('ops 必须包含至少一项修改')
        for key,value in ops.items():
            if key not in types or not isinstance(value,types[key]):raise ValueError('无效的补丁字段 '+key)
        scene={k:ops[k] for k in ('name','settings','upsertDefinitions','removeDefinitions','design') if k in ops}
        if scene:self.send(dict(cmd='settings',**scene))
        for key in ops.get('removeNodes',[]):self.remove(key)
        for item in ops.get('addNodes',[]):self.add(item)
        for item in ops.get('updateNodes',[]):self.update(item)
        for item in ops.get('patchDecorations',[]):self.decorations(item)
        for p in self.work.active_parts():
            if p.params.get('definition') and p.params['definition'] not in self.work.definitions:
                raise ValueError(f'{p.name} 仍在使用被删除的定义')
        if not self.actions:raise ValueError('补丁没有指定要改的节点')
        return proposals.wrap(r,dict(cmd='batch',label=r.get('label') or '修改场景',operations=self.actions,
                                revision=r.get('revision',self.doc.revision),project=r.get('project',self.doc.project_uid)))


def run(doc,obs,r,actor,*,preview_only=False):
    from .. import command
    if type(r.get('revision'))!=int:raise ValueError('请带上当前稿件的整数版本号')
    previous=proposals.replay(doc,r)
    if previous:return previous
    if r['revision']!=doc.revision or r.get('project',r.get('sceneId',doc.project_uid))!=doc.project_uid:
        raise ValueError('稿件已改变，请重新读入再合并修改')
    plan=ScenePatch(doc,actor)
    translated=plan.compile(r)
    if preview_only:
        report=proposals.preview(doc,obs,translated,actor)
    else:
        report=command(translated,actor=actor)
    report.update(addedIds=plan.added,updatedIds=list(dict.fromkeys(k for k in plan.updated if k not in plan.added)),
                  removedIds=plan.removed,definitionCount=len(plan.work.definitions),nodeCount=len(plan.work.active_parts()),
                  name=plan.work.name)
    return report
