"""静态车窗。活稿始终保留全部座舱，导出副本按明确的关窗状态省去三类原装内饰。"""
from __future__ import annotations
from math import sin, pi
import json, uuid
import bpy
from mathutils import Vector
from stage3_car import identity, edit, export
from stage3_car.model import KEY
from stage3_car.geom import finish, connect
from .paths import *

TINT='597883'
TINT_KEY='smoke'
TEMPLATE='stage4.windows.v1'


def car(sc):
    guard(sc.get('s3_project')==PROJECT and sc.get('s4_schema')==TEMPLATE and
          sc.get('s3_variant')=='B' and sc.get('s3_active')=='carB','请选择第四阶段青瓷关窗车的独立副本。')
    return edit.read(sc,'carB')


def mix(seq,t):
    a=(len(seq)-1)*max(0.,min(1.,t))
    i=min(int(a),len(seq)-2)
    return seq[i].lerp(seq[i+1],a-i)


def side_window(sc,items,collection,smoke,code,sign):
    # 贴合实际窗底、顶边和控制线。左右窗都藏进 A/C 柱和上下密封条，不能伸到银边外。
    suffix=code[-1]
    bottom=[Vector(p.co[:3]) for p in items['belt.seat.'+suffix].data.splines[0].points]
    roof=items['roof.line.'+suffix].data.shape_keys
    top=[Vector(p.co[:3]) for p in roof.reference_key.data]
    lower=[Vector(p.co[:3]) for p in roof.key_blocks[KEY].data]
    n,m=17,33
    verts=[];heights=[]
    for i in range(n):
        v=i/(n-1)
        for j in range(m):
            t=j/(m-1)
            u=.013+(.86-.013-.05*v)*t
            a=mix(bottom,u)
            b=mix(top,u)
            a.z-=.006
            b.z+=.009
            p=a.lerp(b,v)
            p.y+=sign*(.021*sin(pi*v)-.010)
            p.x+=.019*(2*u-1)*sin(pi*v)
            verts.append(p)
            heights.append(v*(mix(lower,u).z-mix(top,u).z))
    label=('左' if sign<0 else '右')+'侧窗 · 烟蓝遮光玻璃'
    mesh=bpy.data.meshes.new(label)
    mesh.from_pydata(verts,[],connect(n,m))
    mesh.update()
    if sum(p.normal.y*p.area for p in mesh.polygons)*sign<0:mesh.flip_normals()
    mesh.polygons.foreach_set('use_smooth',[True]*len(mesh.polygons))
    obj=bpy.data.objects.new(label,mesh);collection.objects.link(obj)
    obj.matrix_world=items['roof.skin'].matrix_world.copy()
    mesh.materials.append(smoke)
    mod=obj.modifiers.new('玻璃背面 · 3 毫米','SOLIDIFY')
    mod.thickness=.003;mod.offset=-1.
    for k,val in {'part':code,'owner':'window','instance':'carB','protected':False,'label':label,
                  'source':TEMPLATE,'motion':'post','cm':0.,'finish':TINT_KEY,'uid':uuid.uuid4().hex,
                  'guide':edit.encode(dict(type='grid',shape=[n,m],step=[9,8],wrap=False,thick=.003))}.items():
        obj['s3_'+k]=val
    obj.shape_key_add(name='设计基准',from_mix=False)
    shape=obj.shape_key_add(name=KEY,from_mix=False)
    shape.slider_max=sc['s3_max_cm']/18
    shape.value=0.
    for p,delta in zip(shape.data,heights):p.co.z+=delta
    return obj


def well_screen(items,collection,code,sign):
    # 初测从后轮拱下方能斜看进空舱。两片内侧遮光板接到底盘，原轮井、外翼子板和轮胎一律不动。
    label=('左' if sign<0 else '右')+' · 轮井内侧遮光板'
    size=(3.78,.018,.542)
    x,y,z=[v*.5 for v in size]
    pts=[(-x,-y,-z),(x,-y,-z),(x,y,-z),(-x,y,-z),
         (-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)]
    mesh=bpy.data.meshes.new(label)
    mesh.from_pydata(pts,[],[(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
    mesh.update()
    obj=bpy.data.objects.new(label,mesh);collection.objects.link(obj)
    obj.location=(0.,.546*sign,.553)
    mesh.materials.append(items['arch.rl.well'].active_material)
    for k,val in {'part':code,'owner':'screen','instance':'carB','protected':False,'label':label,
                  'source':TEMPLATE,'finish':'shadow','uid':uuid.uuid4().hex,
                  'guide':edit.encode(dict(type='box',size=size))}.items():
        obj['s3_'+k]=val
    return obj


def calibrate(sc):
    session_guard()
    guard(sha(scoped(bpy.data.filepath,(DRAFT,)))==BASE_HASH,'只允许在核对过的原高工作副本上首次安装。')
    before=identity.snapshot(sc)
    guard(before['digest']==BASE_DIGEST and len(before['parts'])==267 and
          sc['s3_variant']=='B' and before['revision']==1,'原车有新变化，请先核对。')
    items=edit.read(sc,'carB')
    guard(all(edit.height(o)==0 for o in items.values() if o.get('s3_motion')),'原高基准已改变。')
    clear=items[WINDS[0]].active_material
    guard(all(items[k].active_material==clear for k in WINDS),'前后风挡材质不再共用，停止同步。')
    col=bpy.data.collections.new('09   关窗 · 烟蓝玻璃')
    sc.collection.children.link(col)
    smoke=finish('车窗 · 烟蓝镜面',TINT,.43,.158,.52)
    sc['s4_schema']=TEMPLATE
    sc['s4_clear']=clear;sc['s4_smoke']=smoke
    sc['s4_closed']=False
    sc['s4_original']=edit.encode({k:before[k] for k in ('project_id','lineage_id','revision','digest')}|
                                  {'blend_sha256':BASE_HASH,'stage':3})
    for key,sgn in zip(SIDE,(-1,1)):
        items[key]=side_window(sc,items,col,smoke,key,sgn)
    for key,sgn in zip(BAFFLES,(-1,1)):
        items[key]=well_screen(items,col,key,sgn)
    sc['s3_project']=PROJECT;sc['s3_lineage']=uuid.uuid4().hex
    sc['s3_revision']=1
    for o in items.values():
        o['s3_project']=sc['s3_project'];o['s3_lineage']=sc['s3_lineage']
    identity._write_registry(sc,{o['s3_uid']:[identity.key(o),o['s3_owner']] for o in items.values()},
                             {o['s3_uid']:o for o in items.values()})
    keys=json.loads(sc['_s3_build_keys'])
    keys.update({k:export.stock_key(items[k]) for k in (*SIDE,*BAFFLES)})
    sc['_s3_build_keys']=edit.encode(keys)
    for prefix in ('_s3_export_','_s3_request_','_s3_bound_','_s3_join_undo_','_s3_roof_','_s3_joints_'):
        if prefix+'carB' in sc:del sc[prefix+'carB']
    bpy.context.view_layer.update()
    for k in (*SIDE,*BAFFLES):
        items[k].hide_render=True
        items[k].hide_set(True)
    origin=identity.snapshot(sc)
    guard(all(origin['parts'][k]['digest']==v['digest'] for k,v in before['parts'].items()),
          '安装玻璃意外改变原件形体。')
    sc['_s3_origin']=edit.encode(origin)
    sc['s4_links']=edit.encode(dict(template=TEMPLATE,base='carB',side=SIDE,winds=WINDS,baffles=BAFFLES,
        fixed=['belt.seat.l','belt.seat.r'],motion='post',exclude_when_closed=sorted(CABIN)))
    sc['s4_clear_digest']=origin['parts']['carB:'+WINDS[0]]['material']
    sc['s4_smoke_digest']=origin['parts']['carB:'+SIDE[0]]['material']
    switch(sc,True)
    return identity.snapshot(sc)


def state(sc,items=None):
    items=items or car(sc)
    flag=sc.get('s4_closed')
    guard(type(flag) is bool,'关窗状态缺失。')
    for name in WINDS:
        obj=items[name]
        guard(obj.active_material==sc['s4_smoke' if flag else 's4_clear'] and
              obj.get('s3_finish')==(TINT_KEY if flag else 'glass'),name+' 的风挡有独立材质，保留手改。')
    for name in SIDE:
        o=items[name]
        guard(o.active_material==sc['s4_smoke'] and o.hide_render is (not flag),
              name+' 的渲染开关或材质改变，请先核对车窗。')
    for name in BAFFLES:
        guard(items[name].hide_render is (not flag),name+' 的渲染开关改变，请先核对。')
    return flag


def switch(sc,closed):
    guard(type(closed) is bool,'请明确选择关窗或透窗。')
    items=car(sc)
    old=state(sc,items)
    if old==closed:return False
    cabin=[o for o in items.values() if o['s3_owner'] in CABIN]
    affected=[items[k] for k in (*WINDS,*SIDE,*BAFFLES)]+cabin
    edit.writable(affected,True)
    before=identity.snapshot(sc)
    edit.anchor_guard(sc,'carB',items,before)
    for k in (*SIDE,*WINDS):
        ref='s4_smoke_digest' if k in SIDE or old else 's4_clear_digest'
        guard(before['parts']['carB:'+k]['material']==sc[ref],k+' 的材质已被手改，未覆盖。')
    saved=[(o,o.active_material,o['s3_finish'],o.hide_get(),o.hide_render) for o in affected]
    try:
        for k in WINDS:
            o=items[k]
            o.active_material=sc['s4_smoke' if closed else 's4_clear']
            o['s3_finish']=TINT_KEY if closed else 'glass'
        for k in (*SIDE,*BAFFLES):
            items[k].hide_set(not closed)
            items[k].hide_render=not closed
        if closed:
            sc['s4_cabin_visibility']=edit.encode({o['s3_uid']:[o.hide_get(),o.hide_render] for o in cabin})
            for o in cabin:
                o.hide_set(True);o.hide_render=True
        else:
            prior=json.loads(sc['s4_cabin_visibility'])
            for o in cabin:
                visible,render=prior[o['s3_uid']]
                if o.hide_get():o.hide_set(visible)
                if o.hide_render:o.hide_render=render
        sc['s4_closed']=closed
        after=identity.snapshot(sc)
        delta=identity.diff(before,after)
        guard(set(delta['changed'])=={'carB:'+k for k in WINDS} and
              not (set(delta['visibility'])-{identity.key(o) for o in affected}) and not delta['protected_changed'],
              '本次会改到玻璃以外的对象，已撤回。')
        state(sc,items)
        edit._joints(sc,'carB',edit.motion(items,'post'),after)
        sc['s3_revision']+=1
        sc['s4_last_action']='升窗遮光' if closed else '恢复透窗和完整座舱'
        return True
    except Exception:
        for o,m,f,v,r in saved:
            o.active_material=m;o['s3_finish']=f;o.hide_set(v);o.hide_render=r
        sc['s4_closed']=old
        bpy.context.view_layer.update()
        raise


def exclusions(sc):
    items=car(sc)
    closed=state(sc,items)
    snap=identity.snapshot(sc)
    original=json.loads(sc['_s3_origin'])['parts']
    guard(len(items)==271,'部件数已变化，先重新确认改动范围。')
    omitted=[o for k,o in items.items() if (o['s3_owner'] in CABIN if closed else k in (*SIDE,*BAFFLES))]
    for o in omitted:
        key=identity.key(o)
        guard(not o['s3_protected'],key+' 受保护，不自动省去。')
        if closed:guard(snap['parts'][key]['digest']==original[key]['digest'],
                        key+' 有独立手改，不能按原座舱自动移除。')
    edit.anchor_guard(sc,'carB',items,snap)
    if closed:
        # 这些部件一旦被人另改，旧样本的封闭证据就不能套用。
        for k in (*SIDE,*WINDS):
            o=items[k]
            guard(snap['parts']['carB:'+k]['material']==sc['s4_smoke_digest'] and
                  export.rgbhex(export.source_color(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))[0])=='#'+TINT,
                  k+' 不是经核对的不透明烟蓝玻璃。')
        for k in ('belt.seat.l','belt.seat.r','shell.l','shell.r','glass.front.foot','glass.rear.foot',*BAFFLES):
            a,b=snap['parts']['carB:'+k],original['carB:'+k]
            guard(all(a[f]==b[f] for f in ('matrix','geometry','parameters')),k+' 接点已变，先复核密封。')
    return {identity.key(o) for o in omitted}
