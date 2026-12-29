"""受限中文指令与拖动共用改稿检查。旧部位不会因改整墙而被删除重造。"""
from __future__ import annotations

from copy import deepcopy
import json
import re
from uuid import uuid4
import math

import bpy
import numpy as np
from mathutils import Matrix
from . import live,studio
from .kit import tx,world
from .scene import parameters,model,max_width,THEMES,MIN_WIDTH

TITLES={'door':'拓门','awning':'伸缩雨棚','wall':'墙色','roof':'屋面颜色','extra_tree':'添树',
        'lamp_L':'左棚灯','lamp_R':'右棚灯','shore_shift':'岸线','region_seed':'窄柜排货'}
TARGETS={'door':'gate.jamb.L','awning':'awn.outer','wall':'wall.front.pier.L','roof':'roof.tile.front.0',
         'extra_tree':'land.sapling','lamp_L':'awn.lamp.L','lamp_R':'awn.lamp.R','shore_shift':'entry.step.1',
         'region_seed':'store.0.body'}
NUMBER=r'([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(米|厘米|公分|cm|m)?'


def parse(text,p,undo=False):
    if isinstance(text,dict):
        if len(text)!=1:raise ValueError('每次绑定一项结构变化，联动部位会一同处理')
        key,value=next(iter(text.items()))
    elif isinstance(text,str):
        text=re.sub(r'\s+','',text).rstrip('。').removeprefix('把')
        if undo:
            key=next((k for k,v in TITLES.items() if text in (v,k,'撤销'+v)),None)
            value=None
        elif (m:=re.fullmatch(r'(?:正门|门洞|店门|门)(?:净宽|宽|改|拉宽|加宽|拓宽|调宽|收窄|开|设)?(?:为|到|成)?'+NUMBER,text)):
            key='door';value=float(m[1])*(.01 if m[2] in ('厘米','公分','cm') else 1.)
        elif (m:=re.fullmatch(r'(?:雨棚|棚)(?:向外|再)?(伸出|改到|拉到|延长|加长|拉长|缩短)'+NUMBER,text)):
            key='awning';delta=float(m[2])*(.01 if m[3] in ('厘米','公分','cm') else 1.)
            value=delta if m[1] in ('伸出','改到','拉到') else p[key]+(-delta if m[1]=='缩短' else delta)
        elif (m:=re.fullmatch(r'(?:只)?(?:换|替换)?(左|右)(?:侧|边)?(?:的)?(?:棚|雨棚|檐下|挂)?灯(?:换成|换为|改为|改成|换回|用)?(宫灯|提灯|灯笼|[0-9]{8})',text)):
            key='lamp_'+('L' if m[1]=='左' else 'R')
            value=int({'宫灯':20002641,'提灯':20002525,'灯笼':20001093}.get(m[2],m[2]))
        elif (m:=re.fullmatch(r'(墙|屋顶|瓦)(?:面|色)?(?:换成|改成|改为|刷成)?#?([0-9a-fA-F]{6})',text)):
            key='wall' if m[1]=='墙' else 'roof';value=m[2]
        elif (m:=re.fullmatch(r'(?:仅|只)?(?:重排|排布)窄柜(?:货物|茶罐)?(?:种子)?([0-9]+)',text)):
            key='region_seed';value=int(m[1])
        elif text in ('新栽一棵树','添树','靠岸添一棵树'):
            key='extra_tree';value=[-THEMES[p['code']]['width']*.5-1.987,4.699,-.0185]
        elif (m:=re.fullmatch(r'岸线(?:移到|偏移)'+NUMBER,text)):
            key='shore_shift';value=float(m[1])*(.01 if m[2] in ('厘米','公分','cm') else 1.)
        else:raise ValueError('请选择确切部位和尺寸。例如“把门拓宽到2.44米”“左棚灯换成20002525”')
    else:raise ValueError('无法识别修改内容')
    if key not in TITLES:raise ValueError('这项变化没有可核对的联动范围')
    if undo:return key,None
    if key in ('door','awning','shore_shift'):
        if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('尺寸应是有限米数')
        value=round(value,5)
    if key in ('wall','roof'):
        if not isinstance(value,str) or not re.fullmatch(r'[0-9a-fA-F]{6}',value):raise ValueError('颜色应为六位 RGB')
        value=value.upper()
    if key=='region_seed' and (type(value)!=int or not 0<=value<=2**31-1):raise ValueError('重排种子超出范围')
    if key.startswith('lamp_') and type(value)!=int:raise ValueError('请给出确切原生灯编号')
    if key=='extra_tree':
        x=THEMES[p['code']]['width']*.5
        if not (isinstance(value,list) and len(value)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in value)
                and -x-2.38<=value[0]<=-x-1.78 and 4.42<=value[1]<=5.35 and abs(value[2]+.0185)<1e-5):
            raise ValueError('添树须在靠岸可支撑的空地上')
    return key,value


def diff_rows(a,b):
    out={}
    for k in sorted(a.keys()|b.keys()):
        if k not in a:out[k]=['add'];continue
        if k not in b:out[k]=['remove'];continue
        fs=sorted(f for f in a[k].keys()|b[k].keys() if a[k].get(f)!=b[k].get(f))
        if fs:out[k]=fs
    return out


def _check_reference(key,ob):
    i=ob['s4_id']
    if ((key=='door' and ob['s4_owner']=='front.gate') or
        (key=='awning' and i.startswith('awn.')) or (key=='wall' and ob['s4_group'] in ('front','body')) or
        (key=='roof' and ob['s4_group']=='roof') or (key=='shore_shift' and ob['s4_group'] in ('rail','walk')) or
        (key=='region_seed' and i.startswith('store.')) or TARGETS[key]==i):return
    raise ValueError(f'所指的 {i} 与{TITLES[key]}不对应，未扩大修改范围')


def protected_issue(sc,st,snap,obs,old,new,changes,key,*,slide=False):
    problems=[]
    def issue(k,txt):problems.append(f'{k} {txt}')
    manual=live.difference(st['stock'],snap['parts'],live.RELATIVE)
    for k,fields in changes.items():
        if fields==['add']:
            if k!='land.sapling' or k in obs:issue(k,'不能凭空覆盖手改')
            continue
        if fields==['remove']:
            issue(k,'已登记的独立手摆件须单独处理')
            continue
        if set(fields)-{'m','c','a'}:
            issue(k,'拓扑变化未经单独确认')
            continue
        o=obs[k]
        current=snap['parts'][k];locks=set(current['lock'])
        if 'all' in locks or 'owner' in locks and current['owner']!=new[k]['o']:issue(k,'已完整锁定')
        mods=set(manual.get(k,[]))
        if 'm' in fields:
            a,b=world(old[k]),world(new[k])
            resize=not np.allclose(a[:3,:3].T@a[:3,:3],b[:3,:3].T@b[:3,:3],atol=1.e-9,rtol=1.e-8)
            if 'position' in locks or 'shape' in locks and resize:issue(k,'位置或尺寸锁定')
            if (any(o.lock_location) or (resize and any(o.lock_scale)) or o.constraints or
                o.parent or o.animation_data or o.rigid_body or any(o.lock_rotation)):
                issue(k,'受父级、动画、约束或 Blender 锁定控制，保留原关系')
            if mods & {'m','basis','parent','mesh'}:issue(k,'已手改位置、尺寸或网格，不覆盖')
        if 'c' in fields or 'a' in fields:
            if 'color' in locks or 'a' in fields and 'shape' in locks:issue(k,'颜色或换件已锁定')
            if 'mat' in mods or ('a' in fields and 'mesh' in mods):issue(k,'保留手改外观或实物网格')
            if o.modifiers or o.data.shape_keys or o.active_material_index!=0:issue(k,'存在额外修改器、形态键或材质槽')
    anchors={'door':['wall.front.beam','floor.main','facade.post.L','facade.post.R'],
             'lamp_L':['awn.outer'],'lamp_R':['awn.outer'],'region_seed':['side.worktop'],
             'awning':['awn.anchor','floor.main'],'shore_shift':['floor.main']}
    for k in anchors.get(key,[]):
        if set(manual.get(k,[])) & {'m','mesh','basis','parent'}:issue(k,'承托或连接面已改变，需重新定位')
    obstacles={}
    if key in {'door','awning','lamp_L','lamp_R','region_seed','shore_shift','extra_tree'}:
        # 手工件与所有联动后的实体相交均暂缓。边界基于真实网格，斜面空角也先保守报告。
        deps=bpy.context.evaluated_depsgraph_get()
        future={}
        for k,mods in {**manual,**{k:['added'] for k in st['manual']}}.items():
            if k in changes or not set(mods)&{'m','mesh','basis','parent','added'}:continue
            ob=obs[k].evaluated_get(deps)
            v,_=live.mesh_arrays(ob.data);pts=tx(v,np.asarray(ob.matrix_world))
            a,b=pts.min(0),pts.max(0)
            if key=='door':
                obstacles[k]=(a,b)
                if slide:continue
            if not future:
                from .web import assets
                from .kit import geometry
                library=assets({new[q]['a'] for q in changes if new[q]['k']=='native'})
                for q in changes:
                    r=new[q];pp=tx(geometry(r,library)[0],world(r))
                    future[q]=(pp.min(0),pp.max(0))
            hit=next((q for q,(lo,hi) in future.items() if np.all(np.minimum(hi,b)-np.maximum(lo,a)>.000002)),None)
            if hit:issue(k,'可能占用 '+hit+' 的新位置，先保留现场并预演移位')
            elif key=='door' and b[1]>-.246 and a[1]<.246 and b[2]>.00001 and a[2]<2.612:
                half=abs(new['gate.jamb.R']['m'][3])-.09
                if a[0]<half+.215 and b[0]>-half-.215:
                    issue(k,'当前手摆物占用门框或通道，先保留现场并预演移位')
    if problems:raise ValueError('联动冲突，整批未动。'+'，'.join(problems[:7]))
    return obstacles


def adopt(sc,ob):
    """只登记所选独立手工网格或实物副本。不为来源不明的物件恢复旧身份。"""
    st=live.state(sc)
    if not ob or ob.type!='MESH' or ob.mode!='OBJECT' or ob.instance_type!='NONE' or ob.hide_get():
        raise ValueError('请选择一件可见且已经实体化的手工网格')
    if ob.library or ob.data.library or len(ob.users_scene)!=1 or ob.constraints or ob.animation_data:
        raise ValueError('手工件需为此场景内的本地独立物件')
    bindings={uid:o for uid,o in sc['s4_bindings'].items()}
    if ob in bindings.values():raise ValueError('这件已经登记，原身份保留')
    old_id=ob.get('s4_id')
    parent=bindings.get(ob.get('s4_uid',''))
    if old_id:
        if (not parent or parent not in list(sc.objects) or parent.get('s4_id')!=old_id or
            ob.get('s4_instance')!=st['instance_id'] or parent.get('s4_asset')!=ob.get('s4_asset')):
            raise ValueError('原件缺失或编号有冲突，不用这个副本顶替')
    elif any(f in ob for f in ('s4_uid','s4_asset','official_prefab_id')):
        raise ValueError('原生编号或部位标记不完整，保留现场')
    props=dict(ob.items())
    registry=live.serialize(st).decode('utf8')
    before_bindings=dict(bindings)
    key='hand.'+uuid4().hex[:16]
    try:
        asset=ob.get('s4_asset')
        base=dict(i=key,o=key,g='manual',k='native' if asset else 'mesh',l=ob.name,solid=bool(ob.get('s4_solid',True)),
                  c='FFFFFF',m=live.matrix_list(ob.matrix_world),lock=['all'])
        if asset:
            if not old_id or not st['stock'][old_id].get('asset'):raise ValueError('没有同版原生件可以交叉核对')
            base['a']=asset
        elif len(ob.material_slots)!=1 or not ob.active_material:raise ValueError('先给这件指定单一底色材质')
        else:base['c']=studio.hexcolor(studio.base_color(ob.active_material))
        for field in ('s4_anchor','s4_master'):
            if field in ob:del ob[field]
        ob['s4_id']=ob['s4_owner']=key
        ob['s4_group']='manual';ob['s4_shape']=base['k']
        ob['s4_label']=ob.name;ob['s4_solid']=base['solid'];ob['s4_lock']='all'
        live.register(ob,st,key,bindings)
        sc['s4_bindings']=bindings
        st['manual'][key]=base
        snap=live.snapshot(sc,st,live.objects(sc,st))
        row=snap['parts'][key]
        if asset and any(st['stock'][old_id][f]!=row[f] for f in ('mesh','asset','mat')):
            raise ValueError('实物网格或贴图与原生编号不再对应')
        st['stock'][key]={f:row[f] for f in live.RELATIVE}
        st['selected']=key;st['revision']+=1;st['last']='登记手工物件'
        st['history'].append(dict(id=uuid4().hex,revision=st['revision'],key='manual',title=st['last'],
                             before=old_id,after=key,selection=key,parts=[key]))
        live.store(sc,st)
        return key
    except BaseException:
        sc['s4_state']=registry
        sc['s4_bindings']=before_bindings
        for f in list(ob.keys()):
            if f not in props:del ob[f]
        for f,val in props.items():
            if ob.get(f)!=val:ob[f]=val
        raise


def prepare(sc,command,*,expected=None,ref=None,undo=False,token=None,slide=False):
    st=live.state(sc);p=st['p']
    obs=live.objects(sc,st)
    snap=live.snapshot(sc,st,obs)
    if expected is not None and expected!=snap['version']:raise ValueError('预演后活稿已变，未覆盖较新的修改')
    key,value=parse(command,p,undo)
    if slide and (key!='door' or undo or token):raise ValueError('连续预演只接收门宽')
    if ref is not None:_check_reference(key,live.resolve(sc,ref,snap))
    fingerprint=live.checksum([command,undo])
    if token is not None:
        if not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}',token):raise ValueError('操作标识不合法')
        if token in st['commands']:
            found=st['commands'][token]
            if found['hash']!=fingerprint:raise ValueError('同一操作标识被用于不同请求')
            return dict(replay=True,report=dict(replayed=True,revision=found['revision'],changed={},applied=False))
    previous=None
    if undo:
        done={r.get('undoes') for r in st['history']}
        previous=next((r for r in reversed(st['history']) if r['key']==key and r['id'] not in done and
                     'undoes' not in r),None)
        if not previous:raise ValueError('没有仍可单独撤销的'+TITLES[key])
        if p[key]!=previous['after']:raise ValueError('同项还有更晚的修改，保留现场')
        value=previous['before']
    p2=parameters(**dict(p,**{key:value}))
    old=model(p);new=model(p2)
    if live.checksum(old)!=st['base_recipe']:
        raise ValueError('模型生成规则与此活稿不同，先恢复对应代码或在副本中明确迁移')
    changes=diff_rows(old,new)
    if not changes:
        return dict(replay=True,report=dict(replayed=True,revision=st['revision'],changed={},applied=False))
    obstacles=protected_issue(sc,st,snap,obs,old,new,changes,key,slide=slide)
    lights=({'awning':['光源.檐灯0','光源.檐灯1'],'shore_shift':['光源.岸灯']}).get(key,[])
    for light in lights:
        row=snap['scene']['rig'].get(light)
        if (not row or row!=st['rig_stock'].get(light) or row['shared']!=1 or row['parent']
                or row['animated'] or row['constraints'] or any(row['locked'])):
            raise ValueError('关联照明已手动调整，保留原位。'+light)
    report=dict(key=key,title=('只撤销' if undo else '')+TITLES[key],before=p[key],after=value,
                changed=changes,untouched=len(obs)-sum(k in obs for k in changes),
                version=snap['version'],revision=st['revision'],applied=False,
                door_limits=[MIN_WIDTH,max_width(p['code'])],part_delta=len(new)-len(old),
                lights=lights,selection=ref['part_id'] if ref else TARGETS[key])
    if obstacles and key=='door':
        from .door import usable
        limits,why=usable(p['code'],p['door'],value,old,new,changes,obstacles)
        report.update(door_limits=limits,door_obstacles=why)
        if slide and limits[1]-limits[0]<1.e-7:
            raise ValueError('当前位置受手摆件限制，保留现场。可另用数字预演试门宽。'+str(why[:3]))
    if previous:report['undoes']=previous['id']
    return dict(report=report,st=st,p2=p2,obs=obs,snap=snap,old=old,new=new,token=token,fingerprint=fingerprint)


def _set_data(ob,src):
    ob.data=src.data
    for key in ('s4_asset','official_prefab_id','miliastra_asset_revision','native_mesh_count',
                'native_quality','native_catalog_revision'):
        ob[key]=src[key]


def execute(sc,command,*,expected=None,ref=None,preview=False,undo=False,token=None,level=None,budget=None):
    plan=prepare(sc,command,expected=expected,ref=ref,undo=undo,token=token)
    report=plan['report']
    if plan.get('replay'):return report
    if preview:
        from .forecast import preview_count
        manual=live.difference(plan['st']['stock'],plan['snap']['parts'],live.RELATIVE)
        report['cost']=preview_count(plan,manual,level or getattr(sc,'s4_level','near'),
                                      getattr(sc,'s4_budget',0) if budget is None else budget)
        return report
    st,obs,old,new,before=(plan[k] for k in ('st','obs','old','new','snap'))
    changes=report['changed']
    original=sc['s4_state']
    bindings={uid:o for uid,o in sc['s4_bindings'].items()}
    oldbindings=bindings.copy()
    backups={};added=[];lights={};temps=[]
    prior_selection=bpy.context.view_layer.objects.active
    try:
        for k,fields in changes.items():
            r=new[k]
            if fields==['add']:
                ob=studio.make_obj(r,fresh=True)
                studio.collection(sc,r['g']).objects.link(ob)
                added.append(ob)
                live.register(ob,st,k,bindings);obs[k]=ob
                continue
            ob=obs[k]
            # Blender 重新分解矩阵可能让原封未动的斜面发生极小的浮点漂移。
            # 保存原生分量，回退时只恢复确实触碰过的字段。
            kind={'QUATERNION':'rotation_quaternion','AXIS_ANGLE':'rotation_axis_angle'}.get(ob.rotation_mode,'rotation_euler')
            components=(ob.location[:],ob.scale[:],kind,getattr(ob,kind)[:]) if 'm' in fields else None
            backups[k]=(components,ob.data,{s:sval for s,sval in ob.items()})
            if 'a' in fields:
                src=studio.make_obj(r,fresh=True);temps.append(src)
                _set_data(ob,src)
                st['registry'][k].update(asset=r['a'],asset_revision=ob['miliastra_asset_revision'])
            if 'c' in fields:
                # 单独复制数据，不改其他物件及其材质引用。
                mesh=ob.data.copy()
                mesh.materials[0]=studio.new_mat(r,shared=False)
                ob.data=mesh
            if 'm' in fields:ob.matrix_world=Matrix(world(r).tolist())
        for key in report['lights']:
            light=sc['s4_rig'][key]
            lights[light]=light.location.y
            light.location.y=(-plan['p2']['awning']-.124 if report['key']=='awning'
                              else -5.747+plan['p2']['shore_shift'])
        sc['s4_bindings']=bindings
        st['revision']+=1
        st['p']=plan['p2'];st['base_recipe']=live.checksum(new)
        event=dict(id=uuid4().hex,revision=st['revision'],
                   **{k:report[k] for k in ('key','title','before','after','selection')},
                   parts=list(changes))
        if undo:event['undoes']=report['undoes']
        st['history'].append(event)
        st['last']=event['title'];st['selected']=event['selection']
        if st['selected'] not in obs:st['selected']=next(iter(changes))
        if token:st['commands'][token]=dict(hash=plan['fingerprint'],revision=st['revision'])
        after=live.snapshot(sc,st,live.objects(sc,st))
        af=after['scene']['rig'];bf=before['scene']['rig']
        if {k for k in af if af[k]!=bf.get(k)}!=set(report['lights']):
            raise ValueError('机位或光源实际变化和预演不符')
        for k in report['lights']:st['rig_stock'][k]=af[k]
        delta=live.difference(before['parts'],after['parts'])
        if delta.keys()!=changes.keys():raise ValueError('修改范围与预演不一致。'+str(sorted(delta.keys()^changes.keys())[:5]))
        for k,fields in changes.items():
            fresh=after['parts'][k]
            allowed=set()
            if 'm' in fields or 'add' in fields:
                if not np.allclose(fresh['m'],new[k]['m'],atol=2.e-6,rtol=2.e-6):raise ValueError(k+' 变换不符')
                allowed.update(['m','basis'])
            if 'c' in fields:
                if studio.hexcolor(studio.base_color(obs[k].active_material))!=new[k]['c']:raise ValueError('颜色落点不符 '+k)
                allowed.add('mat')
            if 'a' in fields:allowed.update(['mat','mesh','asset'])
            if 'add' in fields:
                st['stock'][k]={f:fresh[f] for f in live.RELATIVE}
            else:
                if set(delta[k])-allowed:raise ValueError(k+' 发生预演外的变化 '+str(delta[k]))
                for f in allowed:st['stock'][k][f]=fresh[f]
        live.store(sc,st)
        chosen=obs[st['selected']]
        if not chosen.hide_get():
            for o in bpy.context.selected_objects:o.select_set(False)
            chosen.select_set(True)
            bpy.context.view_layer.objects.active=chosen
        report.update(applied=True,verified=delta,after_version=after['version'],revision=st['revision'])
        return report
    except BaseException:
        sc['s4_state']=original
        sc['s4_bindings']=oldbindings
        for ob in added:
            for c in list(ob.users_collection):c.objects.unlink(ob)
        for k,(components,mesh,props) in backups.items():
            ob=obs[k]
            if components:
                pos,scale,kind,rotation=components
                ob.location=pos;ob.scale=scale
                setattr(ob,kind,rotation)
            if ob.data!=mesh:ob.data=mesh
            for f,val in props.items():
                if ob.get(f)!=val:ob[f]=val
        for o,y in lights.items():o.location.y=y
        bpy.context.view_layer.objects.active=prior_selection
        bpy.context.view_layer.update()
        raise
    finally:
        for ob in temps:
            if ob.users==0:bpy.data.objects.remove(ob)


def cut_roof(sc):
    st=live.state(sc);obs=live.objects(sc,st)
    if not st['roof_hidden']:
        st['roof_hidden']={k:o.hide_get() for k,o in obs.items() if o['s4_group']=='roof'}
        for k in st['roof_hidden']:obs[k].hide_set(True)
    else:
        for k,hidden in st['roof_hidden'].items():obs[k].hide_set(hidden)
        st['roof_hidden']={}
    live.store(sc,st)
    bpy.context.view_layer.update()
    return bool(st['roof_hidden'])
