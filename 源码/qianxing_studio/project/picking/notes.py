"""Pascal e5520a9f2, MIT. construction-dimension.ts 与 geometry.ts 的 Blender 三维坐标适配。
自家 harbor/app.js 177、191 的机位、相对笔迹与部件指认保存在主稿 annotations。
"""
import copy
import json
from functools import lru_cache
import time
import bpy
from mathutils import Vector
from ...vendor.pascal.runtime import Worker
from ..schema import new_uid
from ..undo import history_order
from ..fingerprint import _digest
from . import frames
from .geometry import check_point

MODES={'linear':'线性','radius':'半径','diameter':'直径','center-mark':'圆心标记',
       'chord':'弦长','arc-length':'弧长','angular':'角度','coordinate':'坐标'}
TERMINATORS={'architectural-tick':'斜线','filled-arrow':'实心箭头','open-arrow':'空心箭头','dot':'圆点'}
CHAINS={'point-to-point':'逐段标','continuous':'连续标'}
DRAWINGS=('floor-plan','foundation-plan','reflected-ceiling-plan','roof-plan','site-plan')
DEFAULTS=dict(mode='linear', chainMode='point-to-point', featureCount=1,showCenterMark=True,
              prefix='',suffix='',textOverride=None,datumPolicy='centerline',terminator='architectural-tick',
              textPosition='above',imperialPrecision='1/16',metricNotation='meters',extensionStartGap=.075,
              extensionOvershoot=.12,drawingType='floor-plan',drawingOverrides=[],controllingDimensionId=None,
              baseline=None,unit='metric')


def style(r):
    result={k:copy.deepcopy(r.get(k,v)) for k,v in DEFAULTS.items()}
    for key,choices in dict(mode=MODES,chainMode=CHAINS,terminator=TERMINATORS,
                            datumPolicy=('centerline','wall-face','structural-face','finish-face'),
                            textPosition=('above','centered'),imperialPrecision=('1','1/2','1/4','1/8','1/16'),
                            metricNotation=('meters','millimeters'),drawingType=DRAWINGS,
                            unit=('metric','imperial')).items():
        if result[key] not in choices:
            raise ValueError('无法识别标注参数 '+key)
    count=result['featureCount']
    if type(count)!=int or not 1<=count<=999 or type(result['showCenterMark'])!=bool:
        raise ValueError('标注数量需在 1 到 999 之间，圆心标记需勾选或取消')
    for key in ('extensionStartGap','extensionOvershoot'):
        x=result[key]
        if type(x) not in (int,float) or not 0<=x<=1:
            raise ValueError('标注引线参数需在 0 到 1 米之间')
    for key in ('prefix','suffix'):
        if not isinstance(result[key],str) or len(result[key])>40:
            raise ValueError('标注前后缀各最多 40 字')
    override=result['textOverride']
    if override is not None:
        if not isinstance(override,str) or not 1<=len(override.strip())<=120:
            raise ValueError('覆盖文字需要 1 到 120 字')
        result['textOverride']=override.strip()
    overrides=result['drawingOverrides']
    if not isinstance(overrides,list) or len(overrides)>5:
        raise ValueError('图纸选项最多五种')
    for item in overrides:
        if (not isinstance(item,dict) or item.get('drawingType') not in DRAWINGS
                or item.get('presentation') not in ('shown','omit','controlled')):
            raise ValueError('图纸标注显示方式无效')
        skip=item.setdefault('suppressedSegmentIndexes',[])
        if not isinstance(skip,list) or len(skip)>200 or any(type(i)!=int or not 0<=i<=999 for i in skip):
            raise ValueError('隐藏段编号无效')
    if result['baseline'] is not None:
        base=result['baseline']
        if not isinstance(base,dict):
            raise ValueError('基准线必须给出原点和方向')
        for key in ('origin','direction'):
            point=base.get(key)
            if isinstance(point,(list,tuple)) and len(point)==2:
                point=[*point,0]
            base[key]=check_point(point,3)
        if Vector(base['direction']).length<=1e-9:
            raise ValueError('基准线方向不能为零')
    return result


def born(doc,key):
    origins=(op for op in doc.history if not op.undone and any(
        ch.get('uid')==key and ch['change_kind']=='add_part' for ch in op.changes))
    origin=max(origins,key=history_order,default=None)
    return origin.op_id if origin else None


def anchor(doc,obs,value):
    if isinstance(value,(list,tuple)):
        value={'point':value}
    if not isinstance(value,dict):
        raise ValueError('锚点需要世界坐标或零件和局部坐标')
    key=value.get('uid')
    if key is None:
        return dict(point=check_point(value.get('point'),3))
    if key not in obs:
        raise ValueError('锚点零件不在当前稿件')
    ob=obs[key]
    if 'local' in value:
        loc=check_point(value['local'],3)
    else:
        world=Vector(check_point(value.get('point'),3))
        loc=list(ob.matrix_world.inverted() @ world)
    return dict(uid=key,born=born(doc,key),local=loc,face=value.get('face'),
                instance=copy.deepcopy(value.get('instance')),mesh=doc.parts[key].mesh_digest)


def resolve(doc,obs,entry):
    if 'uid' not in entry:
        return Vector(entry['point'])
    key=entry['uid']
    ob=obs.get(key)
    if (not ob or ob.get('qx_id')!=key or key not in doc.parts or born(doc,key)!=entry['born']
            or doc.parts[key].state=='deleted_by_user'):
        raise ValueError('原零件已移除或重建')
    if entry.get('face') is not None and doc.parts[key].mesh_digest!=entry.get('mesh'):
        raise ValueError('原表面已经变化，请重新指定锚点')
    if entry.get('instance',{} ) and entry['instance'].get('path'):
        from .geometry import pieces
        prior=entry['instance']
        item=next((p for p in pieces(doc,obs,only={key}) if list(p.instance)==prior['path']
                   and p.source.name_full==prior['source']),None)
        if not item or any(abs(a-b)>1e-5 for x,y in zip(item.mat,prior['matrix']) for a,b in zip(x,y)):
            raise ValueError('原实例位置已变化')
    return ob.matrix_world @ Vector(entry['local'])


_worker=None


@lru_cache(maxsize=256)
def _calculate(payload):
    global _worker
    if _worker is None:
        _worker=Worker('dimensions.mjs')
    return _worker.call(json.loads(payload))


def dispose():
    global _worker
    _calculate.cache_clear()
    if _worker:
        _worker.close()
        _worker=None


def _data(row,pts):
    return dict(id=row.get('id'),settings={k:row.get(k,v) for k,v in DEFAULTS.items()},
                points=[list(p) for p in pts])


def layout(doc,obs,note,points,drawing=None):
    job=_data(note,points)
    if drawing:
        if drawing not in DRAWINGS:
            raise ValueError('请选择已有图纸')
        job['drawing']=drawing
    control=note.get('controllingDimensionId')
    if control:
        linked=next((n for n in doc.annotations if n.get('kind')=='dimension' and n.get('id')==control),None)
        if linked and linked.get('id')!=note.get('id'):
            job['controller']=_data(linked,[resolve(doc,obs,e) for e in linked['anchors']])
    payload=json.dumps(job,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    return copy.deepcopy(_calculate(payload))


def _hit(doc,obs,r,xy):
    row=frames.pick(frames.engine(),doc,obs,dict(seq=r.get('seq'),sessionId=r.get('sessionId',frames.engine().session),
                                               x=xy[0],y=xy[1],skip_transparent=r.get('skip_transparent',False)))
    if row['kind']!='surface':
        raise ValueError('没点到实物表面，请重新点选')
    return row


def dimension(doc,obs,r):
    args=style(r)
    raw=r.get('anchors')
    if raw is None:
        raw=[_hit(doc,obs,r,check_point(xy)) for xy in r.get('points',[])]
    if not isinstance(raw,list):
        raise ValueError('尺寸标注需要锚点列表')
    entries=[anchor(doc,obs,a) for a in raw]
    row=dict(kind='dimension',anchors=entries,**args)
    segments=layout(doc,obs,row,[resolve(doc,obs,e) for e in entries])
    return row,segments


def annotate(doc,obs,r):
    frame=frames.engine()
    frames.require(frame,doc,obs,r)
    points=[check_point(xy) for xy in r.get('points',[])]
    if len(points)<2:
        raise ValueError('请在画面上圈出范围')
    comment=r.get('text')
    if not isinstance(comment,str) or not comment.strip():
        raise ValueError('请先写下要改什么')
    center=r.get('xy') or [(min(c)+max(c))/2 for c in zip(*points)]
    row=_hit(doc,obs,r,check_point(center))
    if r.get('id',row['uid'])!=row['uid']:
        raise ValueError('圈注中心被别的零件挡住，请重新指定表面')
    target=anchor(doc,obs,row)
    base=doc.parts[row['uid']].source_meta.get('observed',{})
    return dict(kind='comment',text=comment.strip(),points=points,xy=row['xy'],target=target,uid=target['uid'],
                target_matrix=[list(v) for v in obs[target['uid']].matrix_world],
                observed=_digest(base),camera=copy.deepcopy(frame._qx_camera),source=copy.deepcopy(frame._qx_source),
                original=frame.capture['png'],project=doc.project_uid,revision=doc.revision)


def check(doc,obs,note,drawing=None):
    if note['kind']=='dimension':
        pts=[resolve(doc,obs,entry) for entry in note['anchors']]
        return layout(doc,obs,note,pts,drawing)
    if note['project']!=doc.project_uid:
        raise ValueError('圈注属于另一份稿件')
    resolve(doc,obs,note['target'])
    part=doc.parts[note['uid']]
    matrix=obs[note['uid']].matrix_world
    if (_digest(part.source_meta.get('observed',{}))!=note['observed'] or
            any(abs(a-b)>1.e-5 for u,v in zip(matrix,note['target_matrix']) for a,b in zip(u,v))):
        raise ValueError('原零件已经改变，圈注只保留在原图上')
    if note['source'] and frames.image_stamp(note['source']['path'])!=note['source']:
        raise ValueError('原图已被替换')
    return []


def replace(doc,key,old,new,index):
    prior=next((n for n in doc.annotations if n.get('id')==key),None)
    if prior!=old:
        raise ValueError('这条标注已被改过，请先核对')
    if prior is not None:
        doc.annotations.remove(prior)
    if new is not None:
        doc.annotations.insert(min(index,len(doc.annotations)),copy.deepcopy(new))


def restore(doc,obs,note):
    check(doc,obs,note)
    if note['kind']!='comment':
        raise ValueError('只有圈注记录了机位')
    win,area,region,space=frames.bridge.viewport()
    camera=note['camera']
    if win.scene!=bpy.context.scene or win.view_layer.name!=camera['layer']:
        raise ValueError('请先切回圈注对应的视图层')
    if camera['perspective']=='CAMERA' and (not win.scene.camera or win.scene.camera.name!=camera['camera']):
        raise ValueError('原相机已更换')
    rd=space.region_3d
    space.lens=camera['lens']
    space.clip_start,space.clip_end=camera['clip']
    rd.view_perspective=camera['perspective']
    rd.view_distance=camera['distance']
    rd.view_rotation=camera['rotation']
    rd.view_location=camera['location']
    rd.view_camera_zoom=camera['zoom']
    rd.view_camera_offset=camera['offset']
    rd.update()
    area.tag_redraw()
    return dict(uid=note['uid'],message=note['text'],camera=camera)


def dispatch(doc,obs,r,actor):
    from . import commit
    cmd=r['cmd']
    key=r.get('note')
    old=next((n for n in doc.annotations if n.get('id')==key),None)
    if cmd=='pick_notes':
        items=[]
        for n in doc.annotations:
            if n.get('kind') not in ('dimension','comment') or (key and n.get('id')!=key):
                continue
            item={k:v for k,v in n.items() if k!='original' or r.get('original')}
            try:
                item.update(segments=check(doc,obs,n,r.get('drawing')),valid=True)
            except (ValueError, OSError) as exc:
                item.update(valid=False,reason=str(exc))
            items.append(item)
        return dict(items=items,count=len(items),message=f'共 {len(items)} 条标注')
    if cmd in ('pick_remove','pick_edit','pick_restore') and not old:
        raise ValueError('找不到这条标注')
    if cmd=='pick_restore':
        return restore(doc,obs,old)
    index=doc.annotations.index(old) if old else len(doc.annotations)
    segments=[]
    if cmd=='pick_remove':
        new=None
        title='移除标注'
    elif cmd=='pick_edit':
        new=copy.deepcopy(old)
        if old['kind']=='dimension':
            opts=dict(old,**r)
            if 'points' in r and 'anchors' not in r:
                opts.pop('anchors',None)
            if 'points' in r or 'anchors' in r:
                fields,segments=dimension(doc,obs,opts)
                new.update(fields)
            else:
                new.update(style(opts))
                segments=check(doc,obs,new)
        else:
            text=r.get('text','')
            if not isinstance(text,str) or not text.strip():
                raise ValueError('请输入圈注意见')
            if 'points' in r:
                new.update(annotate(doc,obs,r))
            else:
                new['text']=text.strip()
        title='修改标注'
    else:
        if old:
            raise ValueError('标注编号重复')
        key=new_uid('note')
        if cmd=='pick_dimension':
            new,segments=dimension(doc,obs,r)
            title='标注 · '+MODES[new['mode']]
        else:
            new=annotate(doc,obs,r)
            title='圈注 · '+new['text'][:24]
        new.update(id=key,actor=actor,created=time.time())
    replace(doc,key,old,new,index)
    change=dict(change_kind='annotation',uid=key,index=index,before=old,after=new)
    result=commit(doc,obs,r,actor,title,change)
    result.pop('changes',None)
    return dict(result,note=key,segments=segments,message=title)
