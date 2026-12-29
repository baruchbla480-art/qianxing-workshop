"""在独立子进程运行 Pascal 原版变体算法，备选方案留在同一可恢复工程。"""
from copy import deepcopy
import math
import secrets
from . import alternate,batches,live,proposals,transaction as tx
from .schema import new_uid
from ..modeling import variant_geometry as geometry
from ..protocol.appearance import strict_bool

TITLES={'generate_variants':'生成变体','place_variant':'搭建一版','variant_resources':'查备用方案的资源',
        'list_variants':'查变体','store_variant':'保留方案','make_fence':'搭围栏'}


def _graph(doc,obs,r):
    from .linked import selected
    if 'graph' in r:return deepcopy(r['graph']),r.get('fresh',False)
    if r.get('baseSceneId') is not None:
        uid=r['baseSceneId']
        alternate.ensure(doc,uid)
        return deepcopy(doc.variants[uid]['graph']),False
    items=selected(doc,obs,r)
    level=dict(id='level_plan',type='level',object='node',visible=True,metadata={},parentId=None,children=[])
    nodes={level['id']:level}
    for k in items:
        p=doc.parts[k]
        role=r.get('as_role') or p.semantic_role
        if role not in ('wall','fence','door','zone'):
            raise ValueError('先标明所选件在平面图里是墙、门、房间还是栏杆')
        if any(abs(v)>1.e-5 for v in p.rotation_euler[:2]):raise ValueError(p.name+' 已经倾斜，请选竖直构件')
        n=dict(object='node',id=role+'_'+p.uid,type=role,parentId=level['id'],name=p.name,metadata={'source':p.uid},
               visible=True,children=[],color=p.appearance.get('color'),**{'baseElevation':p.location[2]-p.size[2]/2})
        if role in ('wall','fence'):
            dx=math.cos(p.rotation_euler[2])*p.size[0]/2
            dy=math.sin(p.rotation_euler[2])*p.size[0]/2
            n.update(start=[p.location[0]-dx,-p.location[1]+dy],end=[p.location[0]+dx,-p.location[1]-dy],
                     thickness=p.size[1],height=p.size[2])
            if role=='fence':
                n.update(style=p.params.get('style','rail'))
                n.pop('color')
        elif role=='door':
            wall_id='wall_'+str(p.params.get('wall_id',p.parent_uid))
            n.update(parentId=wall_id,wallId=wall_id,width=p.size[0],height=p.size[2],
                     position=[p.params.get('offset',0),p.size[2]/2,0],wallT=p.params.get('wallT',.5))
        else:n.update(polygon=p.params.get('polygon',[]))
        nodes[n['id']]=n
    for n in nodes.values():
        if n.get('parentId'):
            if n['parentId'] not in nodes:raise ValueError('请连同门所在的墙一起选中')
            nodes[n['parentId']]['children'].append(n['id'])
    return dict(nodes=nodes,rootNodeIds=[level['id']]),True


def validate(graph):
    if not isinstance(graph,dict) or not isinstance(graph.get('nodes'),dict) or not isinstance(graph.get('rootNodeIds'),list):
        raise ValueError('需要带节点和根编号的平面图')
    nodes=graph['nodes']
    if not nodes or len(nodes)>16000:raise ValueError('底稿节点数应为 1 到 16000')
    for k in graph['rootNodeIds']:
        if k not in nodes:raise ValueError('根部位不存在')
    for key,node in nodes.items():
        if not isinstance(node,dict) or node.get('id')!=key or not isinstance(node.get('type'),str):
            raise ValueError('部位编号或类型不符 '+str(key))
        parent=node.get('parentId')
        if parent and parent not in nodes:raise ValueError('找不到父部位 '+str(parent))
        if node['type'] in ('fence','wall'):
            geometry.frame(node)
            for field in ('height','thickness'):
                if geometry.number(node.get(field,1),field)<=0:raise ValueError('墙和围栏的厚度及高度要大于零')
    return graph


def _store(work,v,name,cache):
    uid=new_uid('variant')
    if not isinstance(name,str) or not name.strip():raise ValueError('请填写变体名称')
    refs=alternate.scan(v['graph'],cache=cache)
    if any(row.get('error') for row in refs):
        bad=next(row for row in refs if row.get('error'))
        raise ValueError('无法保留缺失的资源 '+bad['path'])
    work.variants[uid]=dict(name=name,graph=deepcopy(v['graph']),resources=refs,seed=v.get('seed'),
                            description=v.get('description',''))
    v.update(sceneId=uid,name=name)


def generate(doc,obs,r):
    graph,fresh=_graph(doc,obs,r)
    validate(graph)
    count=r.get('count',3)
    seed=r.get('seed',secrets.randbits(32))
    vary=r.get('vary',['wall-thickness','wall-height'])
    if type(seed)!=int or abs(seed)>2**53-12:raise ValueError('请用可重放的整数种子')
    if type(count)!=int or not 1<=count<=10:raise ValueError('一次最多生成 10 版，可以分批生成')
    if not isinstance(vary,list) or not vary or any(k not in geometry.KIND for k in vary):raise ValueError('请选择允许调整的部位')
    result=geometry.RUNNER.call(dict(graph=graph,fresh=strict_bool(fresh,'新底稿'),count=count,vary=vary,seed=seed))
    if len(result)!=count:raise ValueError(f'本轮只找到 {len(result)} 个与原稿不同且不重复的方案，未保存。请减少数量、换种子或增加可变项')
    for v in result:
        validate(v['graph'])
        old,new=graph['nodes'],v['graph']['nodes']
        v['changed']=[k for k in old if old[k]!=new.get(k)]
        v['vary']=vary
    return result


def construct(work,r,actor,graph):
    origin=tx.vec3(r.get('position',[0,0,0]),'支点')
    label=r.get('name') or '空间变体'
    group=r.get('id') or new_uid('plan')
    operations=[dict(cmd='create',id=group,kind='empty_host',name=label,position=origin,
               model_visible=False,collision=False,group=label,params=dict(qx_tree='ASSEMBLY',qx_root_kind='EMPTY',
               variant_source=r.get('variant')))]
    by_node={}
    for op in geometry.members(graph):
        row=dict(op,id=new_uid(),parent=group,group=label)
        row['position']=[a+b for a,b in zip(row['position'],origin)]
        row.setdefault('collision',True)
        by_node.setdefault(row['params']['variant_node'],[]).append(row['id'])
        operations.append(row)
        if len(operations)>16000:raise ValueError('展开后超过 16,000 件，请分开放置')
    if len(operations)==1:raise ValueError('这一版只有平面信息，未找到可建的墙或围栏')
    batches.run(work,dict(cmd='batch',operations=operations),actor)
    return dict(root=group,parts=by_node,part_count=len(operations)-1)


def dispatch(doc,obs,r,actor='user',*,preview_only=False):
    prior=proposals.replay(doc,r)
    if prior:return prior
    cmd=r['cmd']
    if cmd=='variant_resources':return alternate.report(doc,r.get('variant'))
    if cmd=='list_variants':
        return dict(active=doc.active_variant,variants=[dict(id=k,**{f:v.get(f) for f in ('name','seed','description')})
                     for k,v in doc.variants.items()])
    result={}
    work=deepcopy(doc)
    if cmd=='generate_variants':
        plans=generate(doc,obs,r)
        if not strict_bool(r.get('save',True),'保存方案'):
            return dict(variants=plans,revision=doc.revision,project=doc.project_uid)
        cache={}
        for v in plans:
            _store(work,v,(r.get('name') or '空间方案')+f" {v['index']+1}",cache)
        result['variants']=plans
    elif cmd=='store_variant':
        entry=dict(graph=validate(r.get('graph')))
        _store(work,entry,r.get('name'),{})
        result['variant']=entry['sceneId']
    elif cmd=='place_variant':
        key=r.get('variant')
        if key not in doc.variants:raise ValueError('请选择已保存的一版')
        alternate.ensure(doc,key)
        graph=doc.variants[key]['graph']
        result=construct(work,dict(r,name=r.get('name') or doc.variants[key]['name']),actor,graph)
        work.active_variant=key
    elif cmd=='make_fence':
        n=dict(r.get('fence',{}),id=new_uid('fence'),type='fence')
        graph=dict(nodes={n['id']:n},rootNodeIds=[n['id']])
        result=construct(work,dict(r,name=r.get('name') or '围栏'),actor,validate(graph))
    answer=proposals.commit_plan(doc,work,obs,r,actor,TITLES[cmd],preview_only=preview_only)
    answer.update(result)
    return answer


def draw(layout,context,button):
    header,body=layout.panel('QX_SPACE_VARIANTS',default_closed=True)
    header.label(text='墙和栏杆变体',icon='MOD_ARRAY')
    if body is None:return
    p=context.scene.qx
    body.prop(p,'variant_source',expand=True)
    body.prop(p,'variant_seed')
    body.prop(p,'variant_count')
    ids=[ob.get('qx_id') for ob in context.selected_objects if ob.get('qx_id')]
    target=p.variant_source
    if target=='fence':
        body.prop(p,'fence_style')
        length=max(.1,p.size[0])
        button(body,'沿 X 轴搭围栏',dict(cmd='make_fence',fence=dict(start=[0,0],end=[length,0],height=p.size[2],
               style=p.fence_style),position=list(context.scene.cursor.location)))
    body.prop(p,'variant_mode')
    request=dict(cmd='generate_variants',ids=ids,seed=p.variant_seed,count=p.variant_count,vary=[p.variant_mode])
    if target!='scene':request['as_role']=target
    button(body,'按选中部件生成备选',request,'ADD')
    doc=live.read(context.scene)
    if doc.variants:button(body,'核对每一版的资源','variant_resources','FILE_REFRESH')
    for k,v in doc.variants.items():
        if not v.get('graph'):continue
        button(body,'放入 '+v['name']+' · '+str(v.get('seed') or 0),dict(
            cmd='place_variant',variant=k,position=list(context.scene.cursor.location)),'PIVOT_CURSOR')
