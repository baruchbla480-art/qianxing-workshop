"""Blender 5.3 隔离进程。每次只改差异部件，工作稿保存为新文件。"""
import sys,json,base64,os
from pathlib import Path
from uuid import uuid4
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bpy
from mathutils import Matrix,Vector
from harbor.model import *

from stage4.live import row_snapshot
d=safe(Path(sys.argv[-1]));args=json.loads((d/'job.json').read_bytes())
sc=bpy.context.scene
prefs=bpy.context.preferences
prefs.filepaths.use_auto_save_temporary_files=False
prefs.filepaths.save_version=0

if args.get('before') and digest(safe(Path(bpy.data.filepath),file=True).read_bytes())!=args['before']:raise ValueError('工程摘要已变化')
def get(key):return json.loads(sc[key])
def put(key,v):sc[key]=serialize(v).decode()
def previous_length():
    n=get('state')['n']
    for change in reversed(get('history')):
        before=change['previous']['n']
        if before!=n:return before
    if 'branch_length' in sc and get('branch_length')!=n:return get('branch_length')
def live():
    obj={}
    for o in sc.objects:
        if o.type in ('LIGHT','CAMERA'):continue
        i=o.get('harbor')
        if not i or i in obj:raise ValueError('未知对象或重复身份，请将新对象单独留稿 '+o.name)
        obj[i]=o
    return obj
def snap():
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get();cache={}
    return {i:row_snapshot(o,graph,bpy.context.view_layer,cache) for i,o in live().items()}
def surface(r):
    key=str(r.get('a',r['c']))
    if key in mats:return mats[key]
    m=bpy.data.materials.new('渡口 · '+key)
    m.use_nodes=True
    node=m.node_tree.nodes.get('Principled BSDF')
    if r.get('a'):
        a=asset(r['a'])
        f=d/(key+'.png')
        if not f.exists():write(f,base64.b64decode(a['texture'].split(',')[1]))
        im=bpy.data.images.load(str(f));im.pack();im.filepath='//内嵌/'+key+'.png'
        tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=im;tex.location=(-460,210)
        for src,dst in [('Color','Base Color'),('Alpha','Alpha')]:m.node_tree.links.new(tex.outputs[src],node.inputs[dst])
    else:
        rgb=[int(r['c'][j:j+2],16)/255 for j in (0,2,4)]
        c=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]+[1]
        m.diffuse_color=c;node.inputs['Base Color'].default_value=c
        node.inputs['Roughness'].default_value=.22 if r.get('water') else .55
        if r['c']==GOLD:node.inputs['Metallic'].default_value=.63
    mats[key]=m
    return m
mats={}
def make(i,r,uid=None):
    group=r['o']
    col=sc.collection.children.get(group)
    if not col:col=bpy.data.collections.new(group);sc.collection.children.link(col)
    v,faces=geometry(r,{str(r['a']):asset(r['a'])} if r.get('a') else {})
    me=bpy.data.meshes.new(i);me.from_pydata(list(v),[],list(faces));me.update()
    ob=bpy.data.objects.new(r['l']+' · '+i,me);col.objects.link(ob)
    ob.matrix_world=Matrix(world(r).tolist())
    me.materials.append(surface(r))
    if r.get('a'):
        uv=me.uv_layers.new();coords=asset(r['a'])['uv']
        for l in me.loops:
            j=l.vertex_index*2;uv.data[l.index].uv=(coords[j],1-coords[j+1])
    fields=dict(harbor=i,s4_uid=uid or uuid4().hex,s4_owner=group,s4_group=r['g'],s4_solid=r['solid'],
                s4_shape=r['k'],s4_lock=','.join(r.get('lock',[])),support=r.get('host',''))
    if r.get('a'):fields['s4_asset']=r['a']
    for k,v in fields.items():ob[k]=v
    return ob

def lights(rows):
    for o in list(sc.objects):
        if o.type=='LIGHT' and o.get('lamp') and o['lamp'] not in rows:bpy.data.objects.remove(o,do_unlink=True)
    for i,r in rows.items():
        if r.get('a') not in LAMPS:continue
        ob=next((x for x in sc.objects if x.get('lamp')==i),None)
        if not ob:
            light=bpy.data.lights.new(i,'POINT');light.energy=66;light.color=(1,.51,.16);light.shadow_soft_size=.3
            ob=bpy.data.objects.new('暖光 · '+i,light);sc.collection.objects.link(ob);ob['lamp']=i
        ob.location=world(r)[:3,3]+[0,0,.22]

def setup(st):
    for o in list(sc.objects):bpy.data.objects.remove(o,do_unlink=True)
    sc.unit_settings.system='METRIC';sc.render.resolution_x=1440;sc.render.resolution_y=900;sc.render.resolution_percentage=100
    sc.view_settings.view_transform='Standard'
    sun=bpy.data.lights.new('日光','SUN');sun.energy=2.5;sun.angle=.13
    ob=bpy.data.objects.new('日光',sun);sc.collection.objects.link(ob);ob.rotation_euler=(.63,.43,.14)
    cam=bpy.data.cameras.new('全景');cam.lens=41
    ob=bpy.data.objects.new('全景',cam);sc.collection.objects.link(ob);sc.camera=ob
    ob.location=(10,-19,8.5) if st['style']!='rack' else (2.8,-4.4,2.3)
    target=Vector((0,-1,1.5) if st['style']!='rack' else (0,0,1.1))
    ob.rotation_euler=(target-ob.location).to_track_quat('-Z','Y').to_euler()
    for area in bpy.context.screen.areas:
        if area.type!='VIEW_3D':continue
        space=area.spaces.active;rv=space.region_3d;rv.view_location=target;rv.view_distance=(target-ob.location).length*.82
        rv.view_rotation=ob.rotation_euler.to_quaternion();space.overlay.show_overlays=False
        space.shading.type='SOLID';space.shading.color_type='TEXTURE';space.shading.show_cavity=True;space.shading.show_shadows=True
        space.show_region_ui=True
    rows=build(st)
    for i,r in rows.items():make(i,r)
    lights(rows)
    put('state',st);put('identity',args['ident']);put('basis',snap());put('history',[])
    sc['recipe']=digest(serialize(rows))
def diff(a,b):
    return sorted(k for k in a if k not in ('hidden','name') and a[k]!=b.get(k))
def audit():
    st=get('state');rows=build(st);original=get('basis');now=snap()
    if sc['recipe']!=digest(serialize(rows)) or set(now)!=set(original):raise ValueError('配方或对象集合已改变，保留现稿')
    manual={i:diff(a,now[i]) for i,a in original.items() if diff(a,now[i])}
    return st,rows,now,manual
def change(st):
    old,rows,now,manual=audit()
    nxt=build(st);guard(rows,nxt)
    objects=live();changed={i for i in set(rows)|set(nxt) if rows.get(i)!=nxt.get(i)}
    for i in changed:
        if i in manual:raise ValueError('保留手改部位 '+i)
        if i in nxt and nxt[i].get('host') in manual:raise ValueError('挂点承托有手改 '+i)
    hidden={i for i,o in objects.items() if o.hide_get()}
    base=get('basis')
    for i in sorted(changed):
        ob=objects.get(i);uid=None;name=None
        if ob:
            uid=ob['s4_uid'];name=ob.name;bpy.data.objects.remove(ob,do_unlink=True)
        if i in nxt:
            x=make(i,nxt[i],uid)
            if name:x.name=name
        else:base.pop(i)
    lights(nxt);bpy.context.view_layer.update()
    for i,o in live().items():
        if i in hidden:o.hide_set(True)
    after=snap()
    for i in changed:
        if i in nxt:base[i]=after[i]
    put('basis',base);put('state',st);sc['recipe']=digest(serialize(nxt))
    if 'view' in sc and not args.get('view'):
        v=get('view')
        v.update(picked=None,pen=[],sel=[i for i in v.get('sel',[]) if i in nxt])
        put('view',v)
    ident=get('identity');ident['revision']+=1;put('identity',ident)
    put('history',get('history')+[dict(previous=old,revision=ident['revision'],changed=sorted(changed),preserved=manual)])
    return len(changed)
def capture(export=False):
    st,rows,now,manual=audit()
    for i,r in rows.items():
        data=now[i];r['uid']=data['uid']
        if not np.allclose(data['m'],r['m'],atol=3e-6,rtol=1e-6) and i not in manual:raise ValueError('初值与实际变换不符 '+i)
        if i in manual:
            if export and set(manual[i])-{'m','basis','collections','lock'}:raise ValueError('需先处理手改网格或材质 '+i)
            r['m']=data['m'];r['manual']=True
        if r.get('manual') or data['lock']:r['lock']=data['lock'] or ['all']
    return dict(ident=get('identity'),state=st,rows=rows,manual=manual,history=get('history'),
                previousN=previous_length(),view=get('view') if 'view' in sc else None)
def save(dest):
    dest=safe(dest,new=True)
    if args.get('view') and 'view' not in sc:put('view',args['view'])
    bpy.ops.wm.save_as_mainfile(filepath=str(dest),check_existing=True,compress=True,relative_remap=False)
    if not dest.is_file():raise ValueError('保存未完成')
def main():
    op=args['action']
    if op in ('form_create','form_check'):
        from harbor.forms.worker import process
        process(args,sc,make,snap,get,put,save,d)
        return
    if op=='create':setup(args['state'])
    if op=='fork':
        audit()
        # 新分支使用独立身份，只继承局部撤销所需的前一个棚长。
        put('branch_length',previous_length())
        put('identity',args['ident']);put('history',[])
        for o in live().values():o['s4_uid']=uuid4().hex
        base=get('basis')
        for i,o in live().items():base[i]['uid']=o['s4_uid']
        put('basis',base)
    if op=='apply':change(args['state'])
    if op in ('open','window'):
        from harbor.panel import register
        register(globals(),op=='window');return
    if op=='probe':
        o=live();o['seat'].location.x+=.13;o['cargo'].name='手摆桶'
        o['banner'].data.vertices[0].co.z+=.18
        o['case'].hide_set(True)
        col=bpy.data.collections.new('手工');sc.collection.children.link(col);col.objects.link(o['cargo'])
        change(dict(get('state'),n=4))
    if args.get('view'):put('view',args['view'])
    if 'dest' in args:save(Path(args['dest']))
    write(d/'result.json',capture(op=='export'))
main()

