"""对当前活稿做局部编辑。任何一步失败只复原本次即将改动的值。"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
from math import isfinite
import re

import bpy
from mathutils import Vector

from . import identity
from .geom import linear
from .model import KEY


class EditError(ValueError):
    pass


def read(scene,instance=None):
    instance=instance or scene['s3_active']
    data={o['s3_part']:o for o in identity.index(scene).values() if o['s3_instance']==instance}
    if 'roof.skin' not in data:
        raise EditError('找不到所选车辆的车顶，未改动。')
    return data


def current(context):
    obj=context.active_object
    if obj and obj.get('s3_instance'):
        return obj['s3_instance']
    return context.scene['s3_active']


def number(n,lower,upper):
    if isinstance(n,bool) or not isinstance(n,(float,int)) or not isfinite(n) or not lower<=n<=upper:
        raise EditError(f'只接受 {lower:g} 到 {upper:g} 厘米。')
    return float(n)


def shape(o):
    keys=getattr(o.data,'shape_keys',None)
    if not keys or KEY not in keys.key_blocks or keys.key_blocks[KEY].mute:
        raise EditError(f"{o.name} 的控制线缺失或被关闭。请先保留手改，再检查连接。")
    if (not keys.use_relative or keys.animation_data or o.show_only_shape_key or
            keys.key_blocks[KEY].relative_key!=keys.reference_key or keys.key_blocks[KEY].vertex_group):
        raise EditError(f"{o.name} 的控制方式有变化，已保留手改。请先核对形态键。")
    return keys.key_blocks[KEY]


def height(o):
    return round(shape(o).value*18,4)


def motion(data,group):
    os=[o for o in data.values() if o.get('s3_motion')==group]
    if not os: raise EditError('没有找到关联的'+group+'部件。')
    return os


def writable(os,geometry=False):
    for o in os:
        if o.get('s3_protected'):
            raise EditError(o.name+' 已保护，本次操作没有生效。')
        if o.library or o.data.library or len(o.users_scene)!=1 or o.mode!='OBJECT':
            raise EditError(o.name+' 正在编辑或来自共用场景，已保留原物。')
        if geometry and o.data.users>1 and any(x!=o and x.data==o.data for x in bpy.data.objects):
            raise EditError(o.name+' 与其他物体共用形体，不能单改。')


def encode(x):
    return json.dumps(x,separators=(',',':'),ensure_ascii=False,allow_nan=False)


def protect_state(sc,instance):
    return bool(sc.get('_s3_lock_paint_'+instance,False))


def protect(sc,instance,kind,flag,selected=None):
    data=read(sc,instance)
    if kind=='paint':
        sc['_s3_lock_paint_'+instance]=bool(flag)
    elif kind=='part' and selected and data.get(selected.get('s3_part'))==selected:
        selected['s3_protected']=bool(flag)
    elif kind=='hatch':
        for o in data.values():
            if o['s3_owner']=='hatch':o['s3_protected']=bool(flag)
    else: raise EditError('需要选择本车的一个登记零件。')
    sc['s3_revision']+=1


def _commit(sc,before,objects,title):
    bpy.context.view_layer.update()
    after=identity.snapshot(sc)
    diff=identity.assert_scope(before,after,[identity.key(o) for o in objects])
    if diff['changed']:
        sc['s3_revision']+=1
        sc['_s3_last_edit']=encode({'action':title,'revision':sc['s3_revision'],'parts':diff['changed']})
    return after,diff


def _state(o):
    return (shape(o).value,o.get('s3_cm',0.))


def _restore(states):
    for obj,(v,cm) in states.items():
        shape(obj).value=v
        obj['s3_cm']=cm
    bpy.context.view_layer.update()


def _set(os,cm):
    for obj in os:
        sk=shape(obj)
        sk.value=cm/18.
        if abs(sk.value*18.-cm)>1.e-4:
            raise EditError(obj.name+' 的形态键范围不足。')
        obj['s3_cm']=cm


def _check_linked(os,expected=None):
    for o in os:
        if abs(height(o)-o.get('s3_cm',0.))>.0002:
            raise EditError(o.name+' 的控制点已手改，未覆盖。请先核对该件。')
        if expected is not None and abs(height(o)-expected)>.0002:
            raise EditError(o.name+' 与主顶不一致，未覆盖手改。')


def roof_guard(sc,instance,os,before):
    expected=json.loads(sc.get('_s3_roof_'+instance,'{}'))
    origin=json.loads(sc['_s3_origin'])['parts']
    for o in os:
        row=before['parts'][identity.key(o)]
        key=o['s3_part']
        ref=expected.get(key) or origin.get('car'+sc['s3_variant']+':'+key)
        if not ref or any(row[k]!=ref[k] for k in ('geometry','parameters')):
            raise EditError(o.name+' 的形体或控制线有独立修改，已保留。请先核对接点。')


class RoofGesture:
    """拖动开始和落笔时读全车，拖动中只变五个车顶部件。"""
    def __init__(self,sc,instance):
        self.scene,self.instance=sc,instance
        data=read(sc,instance)
        self.os=motion(data,'roof')
        self.master=data['roof.skin']
        writable(self.os,True)
        self.initial=height(self.master)
        _check_linked(self.os,self.initial)
        self.original={o:_state(o) for o in self.os}
        self.before=identity.snapshot(sc)
        roof_guard(sc,instance,self.os,self.before)
        self.closed=False

    def preview(self,cm):
        if self.closed:raise EditError('本次拖动已结束。')
        cm=number(cm,0,self.scene['s3_max_cm'])
        _set(self.os,cm)

    def cancel(self):
        if not self.closed:
            _restore(self.original)
            self.closed=True

    def commit(self):
        try:
            writable(self.os,True)
            after,delta=_commit(self.scene,self.before,self.os,'手动压低车顶后沿')
            self.scene['_s3_roof_'+self.instance]=encode({o['s3_part']:{
                k:after['parts'][identity.key(o)][k] for k in ('geometry','parameters')} for o in self.os})
            self.closed=True
            return delta
        except Exception:
            self.cancel()
            raise


def lower(sc,instance,cm):
    g=RoofGesture(sc,instance)
    try:
        g.preview(cm)
        return g.commit()
    except Exception:
        g.cancel()
        raise


def check_alignment(items):
    """只有已校准的连接关系才能自动接柱。未知的局部挪动留给人工。"""
    root=items['roof.skin']
    # 默认车及用整车复制产生的偏移均可用。局部移动某根柱或风挡时不冒认接点。
    ref=root.matrix_world
    for o in [*motion(items,'post'),*motion(items,'roof')]:
        if any(abs(ref[i][j]-o.matrix_world[i][j])>1.e-5 for i in range(4) for j in range(4)):
            raise EditError(o.name+' 与车顶有独立位移，先保住手改，不自动接柱。')
    if (root.matrix_world.translation-items['shell.l'].matrix_world.translation).length>.0001:
        raise EditError('车顶已单独移动。请先核对车顶和腰线的相对位置。')


def anchor_guard(sc,instance,items,before):
    check_alignment(items)
    ref=items['roof.skin'].matrix_world
    if any(abs(ref[i][j]-(1 if i==j else 0))>1.e-5 for i in range(3) for j in range(3)):
        raise EditError('车身方向或比例已变，请先重新校准接点。')
    expected=json.loads(sc.get('_s3_joints_'+instance,'{}'))
    origin=json.loads(sc['_s3_origin'])['parts']
    roof_guard(sc,instance,motion(items,'roof'),before)
    for o in motion(items,'post'):
        row=before['parts'][identity.key(o)]
        old=expected.get(o['s3_part']) or origin.get('car'+sc['s3_variant']+':'+o['s3_part'])
        if not old or any(row[k]!=old[k] for k in ('geometry','parameters')):
            raise EditError(o.name+' 的形体或连接已被独立修改，未覆盖。')


def _joints(sc,instance,os,snap):
    sc['_s3_joints_'+instance]=encode({o['s3_part']:{k:snap['parts'][identity.key(o)][k]
            for k in ('geometry','parameters')} for o in os})


def join(sc,instance,ref=None):
    if ref is not None:
        src=identity.resolve(sc,ref,for_write=False)
        if src['s3_instance']!=instance or src.get('s3_motion') not in ('roof','post'):
            raise EditError('所选部位与车顶接点不符。')
    items=read(sc,instance)
    master=items['roof.skin']
    cm=number(height(master),0,sc['s3_max_cm'])
    os=motion(items,'post')
    writable(os,True)
    _check_linked(os)
    _check_linked(motion(items,'roof'),cm)
    before=identity.snapshot(sc)
    anchor_guard(sc,instance,items,before)
    orig={o:_state(o) for o in os}
    try:
        _set(os,cm)
        after,delta=_commit(sc,before,os,'只接窗柱与前后风挡')
        if delta['changed']:
            sc['_s3_join_undo_'+instance]=encode({
                'before':{o['s3_part']:[v,old] for o,(v,old) in orig.items()},
                'uids':{o['s3_part']:o['s3_uid'] for o in os},
                'matrix':{o['s3_part']:after['parts'][identity.key(o)]['matrix'] for o in os}})
            _joints(sc,instance,os,after)
        return delta
    except Exception:
        _restore(orig)
        raise


def undo_join(sc,instance):
    key='_s3_join_undo_'+instance
    if not sc.get(key):raise EditError('这辆车没有可单独撤销的接柱记录。')
    rec=json.loads(sc[key])
    items=read(sc,instance)
    os=motion(items,'post')
    writable(os,True)
    before=identity.snapshot(sc)
    anchor_guard(sc,instance,items,before)
    if set(rec['before'])!={o['s3_part'] for o in os}:
        raise EditError('连接表已变化，保留现状。')
    for o in os:
        k=o['s3_part']
        if rec['uids'][k]!=o['s3_uid'] or rec['matrix'][k]!=before['parts'][identity.key(o)]['matrix']:
            raise EditError('窗柱被移动或替换，未回滚。')
    orig={o:_state(o) for o in os}
    try:
        _restore({o:rec['before'][o['s3_part']] for o in os})
        after,delta=_commit(sc,before,os,'只撤销接柱')
        _joints(sc,instance,os,after)
        del sc[key]
        return delta
    except Exception:
        _restore(orig)
        raise


def duplicate(sc,instance,new,offset=(0.,2.55,0.)):
    result=identity.duplicate_instance(sc,instance,new,offset=offset)
    for prefix in ('_s3_joints_','_s3_roof_','_s3_lock_paint_','_s3_track_','_s3_hatch_'):
        if prefix+instance in sc: sc[prefix+new]=sc[prefix+instance]
    sc['s3_active']=new
    sc['s3_revision']+=1
    return result


def move(sc,instance,group,cm):
    """厘米是与出厂尺寸的差。按今天的坐标加差量，保留已有微调。"""
    data=read(sc,instance)
    spec=json.loads(sc['s3_spec'])
    prop='_s3_'+group+'_'+instance
    old=float(sc.get(prop,0.))
    if group=='track':
        cm=number(cm,-3,6)
        os=[o for k,o in data.items() if k.startswith(('wheel.','floor.axle.'))]
    elif group=='hatch':
        cm=number(cm,-5,4)
        os=[data[k] for k in ('hatch.skin','hatch.edge','hatch.handle')]
    else:raise EditError('未知调整。')
    writable(os)
    if any(o.parent or o.constraints for o in os):
        raise EditError('安装位置受父级或约束控制。请先另存，未改动。')
    before=identity.snapshot(sc)
    orig={o:(o.location.copy(),o.scale.copy()) for o in os}
    try:
        for o in os:
            k=o['s3_part']
            if k.startswith('wheel.'):
                sign=1 if k.split('.')[1].endswith('r') else -1
                o.location.y+=sign*(cm-old)/200
            elif k.startswith('floor.axle.'):
                base=spec['track']+spec['wheel_width']*.2
                o.scale.z*=(base+cm/100)/(base+old/100)
            elif k=='hatch.handle': o.location.z+=(cm-old)/150
            else:
                width=.989 if k.endswith('skin') else .998
                o.scale.y*=(width+cm/100)/(width+old/100)
        _,delta=_commit(sc,before,os,'轮距和轮轴' if group=='track' else '尾门宽度和拉手')
        sc[prop]=cm
        return delta
    except Exception:
        for o,(p,v) in orig.items():o.location=p;o.scale=v
        bpy.context.view_layer.update()
        raise


def paint(sc,instance,hexcode):
    if protect_state(sc,instance):raise EditError('车漆已保护。')
    if not re.fullmatch('[0-9a-fA-F]{6}',hexcode):raise EditError('请输入六位色号。')
    items=read(sc,instance)
    seed=items['shell.l']
    mat=seed.active_material
    if mat is None or mat.library or mat.node_tree is None:raise EditError('车漆来源不明。')
    rgb=(*linear(hexcode),1.)
    targets=[o for o in bpy.data.objects if any(slot.material==mat for slot in o.material_slots)]
    if any(o not in items.values() for o in targets):raise EditError('车漆还被车外的物体共用，未修改。')
    writable(targets)
    nodes=[n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED']
    if len(nodes)!=1 or nodes[0].inputs['Base Color'].is_linked:
        raise EditError('车漆使用了独立贴图或混色网络，已保留。')
    socket=nodes[0].inputs['Base Color']
    before=identity.snapshot(sc)
    orig=tuple(mat.diffuse_color),tuple(socket.default_value)
    try:
        mat.diffuse_color=rgb
        socket.default_value=rgb
        return _commit(sc,before,targets,'共用车漆同步变色')[1]
    except Exception:
        mat.diffuse_color=orig[0]
        socket.default_value=orig[1]
        raise


def command(sc,ref,text):
    """窄语法中文提改。只识别已列明的局部意图，不将任意文字交给解释器。"""
    obj=identity.resolve(sc,ref,for_write=False)
    inst=obj['s3_instance']
    text=''.join(text.split()).strip('。！')
    if text in ('接回窗柱','接好窗柱','只接窗柱','把窗柱接上','让窗柱贴合车顶','接上窗柱'):
        if obj.get('s3_motion') not in ('roof','post'):raise EditError('请先点车顶或窗柱，已保留原物。')
        return join(sc,inst)
    if text in ('撤销接柱','只撤销接柱') and obj.get('s3_motion') in ('roof','post'):
        return undo_join(sc,inst)
    m=re.fullmatch(r'(?:把)?(?:车顶)?(?:后沿)?(?:压低|下压|降到|压到)([0-9]+(?:\.[0-9]+)?)(?:厘米|公分|cm)',text)
    if m and obj.get('s3_motion')=='roof':return lower(sc,inst,float(m[1]))
    m=re.fullmatch(r'(尾门|轮距)(?:加宽|增加)([0-9]+(?:\.[0-9]+)?)(?:厘米|公分|cm)',text)
    if m:
        if m[1]=='尾门' and obj['s3_owner']=='hatch':return move(sc,inst,'hatch',float(m[2]))
        if m[1]=='轮距' and obj['s3_owner'].startswith('wheel.'):return move(sc,inst,'track',float(m[2]))
    cols={'青瓷':'157978','深湾青':'157978','琥珀红':'AA3928','靛蓝':'294767','岩灰':'83837D'}
    m=re.fullmatch(r'车漆(?:改为|换成|改成)(.+)',text)
    if m and m[1] in cols and obj.get('s3_finish')=='paint':return paint(sc,inst,cols[m[1]])
    raise EditError('指令与选中部位不匹配，或超出当前支持范围。可选车顶后输入「压低8厘米」或「只接窗柱」。')
