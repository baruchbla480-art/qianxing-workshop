"""从已登记的原图输出精灵帧。单帧静态、跟随组装和逐帧控制图均由原版引擎产生。"""
from pathlib import Path
import base64
import hashlib
import json
import math
import os
import subprocess
import bpy
import numpy as np
from ..config import EXPORT,checked_path,available,atomic_write,filename
from ..protocol import import_gia_bytes,wire as w
from ..protocol.verifier import discover_node_exe

RESERVED={'Active Entities','Entity Cache','Animation FPS','Current Entities','Current Animation',
          'Frame','Starting Animation','Anim Finished'}


def _check(value,reason):
    if not value:raise ValueError('精灵帧 '+reason)


def _number(v,lo,hi):
    return type(v) in (int,float) and lo<=v<=hi


def _name(v):
    _check(isinstance(v,str) and 1<=len(v)<=60 and v==v.strip() and filename(v)==v,'名称须为1到60个可用文件名字符')
    return v


def _plan(r):
    _check(not {'path','replace','output','overwrite'}.intersection(r),'只能在工坊导出目录另存')
    frames=r.get('frames')
    _check(type(frames)==list and 1<=len(frames)<=512,'请给1到512个帧定义')
    default=[dict(name='Idle',frames=list(range(len(frames))))]
    clips=r.get('animations',default)
    _check(type(clips)==list and 1<=len(clips)<=128,'请给1到128个动作')
    animations=[]
    names=set()
    for a in clips:
        _check(type(a)==dict and not set(a)-{'name','frames','fps','seconds','loop'},'动作字段不符')
        key=_name(a.get('name'))
        _check(key not in names|RESERVED,'动作重名或与控制变量冲突')
        names.add(key)
        indices=a.get('frames')
        _check(type(indices)==list and 1<=len(indices)<=4096 and
               all(type(i)==int and 0<=i<len(frames) for i in indices),'动作中的帧编号从0起且不能越界')
        _check(not ('fps' in a and 'seconds' in a),'帧率和每帧秒数只填一项')
        fps=a.get('fps',10)
        _check(_number(fps,1/3600,1000),'每帧须为0.001到3600秒')
        seconds=a.get('seconds',1/fps)
        _check(_number(seconds,.001,3600),'每帧须为0.001到3600秒')
        loop=a.get('loop',True)
        _check(type(loop)==bool,'循环需要布尔值')
        animations.append(dict(name=key,frames=indices,seconds=seconds,loop=loop))
    _check(sum(len(a['frames']) for a in animations)<=4096,'动作总长度超过4096帧，请分段')
    animated=len(clips)>1 or len(clips[0]['frames'])>1
    starting=r.get('starting',animations[0]['name'])
    _check(isinstance(starting,str) and starting in names,'找不到首播动作')
    plan=dict(name=_name(r.get('name','Sprite')).replace(' ','_'),animations=animations,animated=animated,starting=starting)
    for k,d in [('overdraw',True),('collision',True),('auto_assemble',False),('write',False)]:
        plan[k]=r.get(k,d)
        _check(type(plan[k])==bool,k+' 需要布尔值')
    _check(not (animated and plan['auto_assemble']),'多帧动作已自带控制图，不能同时开启单帧自动组装')
    _check(not (plan['write'] and r.get('preview_only')),'试算不能另存')
    for k,d,lo,hi in [('pixel_size',.05,.01,5),('thickness',.1,.05,5),('alpha_cutoff',.5,0,1)]:
        plan[k]=r.get(k,d)
        _check(_number(plan[k],lo,hi),f'{k} 需要 {lo} 到 {hi} 之间的数值')
    return plan


def _pixels(path):
    img=bpy.data.images.load(str(path),check_existing=False)
    try:
        width,height=img.size
        _check(0<width*height<=16777216,'请将原图控制在16777216像素以内')
        data=np.empty(width*height*4,np.float32)
        img.pixels.foreach_get(data)
        data=data.reshape(-1,4)
        # Blender exposes byte-backed sRGB files as normalized encoded bytes.
        # Floating buffers are scene-linear. Alpha is never gamma encoded.
        if img.is_float:
            for i in range(0,len(data),65536):
                rgb=data[i:i+65536,:3]
                rgb[:]=np.where(rgb<=.0031308,rgb*12.92,np.maximum(rgb,0)**(1/2.4)*1.055-.055)
        np.clip(data,0,1,out=data)
        return np.rint(data*255).astype(np.uint8).reshape(height,width,4)[::-1]
    finally:bpy.data.images.remove(img)


def _frames(doc,items,plan,inline=None):
    images=doc.settings.get('qx_textures',{})
    used={i for a in plan['animations'] for i in a['frames']}
    result=[None]*len(items)
    summary={}
    total=0
    grouped={}
    for i,f in enumerate(items):
        _check(type(f)==dict and not set(f)-{'key','crop','pivot'},'帧只接受 key、crop 和 pivot')
        key=f.get('key')
        _check(isinstance(key,str) and (key in images or (inline and key==inline['key'])),'原图未登记，请检查 key')
        grouped.setdefault(key,[]).append(i)
    for key,indices in grouped.items():
        if inline:
            width,height=inline['size']
            rgba=np.frombuffer(base64.b64decode(inline['rgba'],validate=True),np.uint8).reshape(height,width,4)
            actual=inline['source_sha256']
        else:
            path=checked_path(images[key],{'.png','.jpg','.jpeg','.webp'})
            pin=doc.settings.get('qx_texture_sha',{}).get(key)
            actual=hashlib.sha256(path.read_bytes()).hexdigest()
            _check(not pin or pin==actual,'原图自登记后有变动，请重新登记')
            rgba=_pixels(path)
            _check(hashlib.sha256(path.read_bytes()).hexdigest()==actual,'载入时源文件变化，请重试')
        h,w=rgba.shape[:2]
        for i in indices:
            f=items[i]
            crop=f.get('crop',[0,0,w,h])
            _check(type(crop)==list and len(crop)==4 and all(type(k)==int for k in crop),'裁切框须为四个整数')
            x,y,a,b=crop
            _check(0<=x and 0<=y and 0<a<=2048 and 0<b<=2048 and x+a<=w and y+b<=h,'裁切超出原图或单帧超过2048像素边长')
            pivot=f.get('pivot',[a*.5,b])
            _check(type(pivot)==list and len(pivot)==2 and all(_number(v,-1e6,1e6) for v in pivot),'支点须为两个有限像素坐标')
            if i not in used:continue
            total+=a*b
            _check(total<=16777216,'引用帧超过16777216像素，请分段处理')
            block=rgba[y:y+b,x:x+a]
            summary[i]=dict(key=key,sha256=actual,crop=crop,pivot=pivot,partial=int(((block[:,:,3]>0)&(block[:,:,3]<255)).sum()))
            result[i]=dict(width=a,height=b,pivot=pivot,rgba=base64.b64encode(block.tobytes()).decode('ascii'))
    return result,summary


def _engine(plan,frames):
    node=discover_node_exe()
    _check(node,'需要本机 Node，请检查 QIANXING_NODE')
    script=Path(__file__).parent/'sprite_engine'/'export.mjs'
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('NODE_')}
    env['NODE_DISABLE_COMPILE_CACHE']='1'
    try:
        result=subprocess.run([str(node),'--max-old-space-size=768',str(script)],cwd=script.parent,env=env,
                              input=json.dumps(dict(plan,frames=frames),allow_nan=False).encode('ascii'),
                              timeout=120,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (subprocess.TimeoutExpired,OSError) as exc:raise ValueError('精灵转换超时或未启动，请减小帧图或检查本机 Node') from exc
    if result.returncode:
        lines=result.stderr.decode('utf8','replace').splitlines()
        raise ValueError('精灵转换失败 '+next((s[:240] for s in lines if s.startswith('Error:')),str(result.returncode)))
    return json.loads(result.stdout)


def _many(fields,n):
    return [w.parse_fields(v.value) for v in fields if v.number==n and v.wire_type==2]


def _text(row,n):
    return w.first_bytes(row,n,b'').decode('utf8')


def _read_controller(ent,plan):
    body=w.message(w.message(w.parse_fields(ent.raw_entry_bytes),11),1)
    entries=_many(w.component(body,8,1,11) or [],1)
    table={_text(row,2):w.message(row,4) for row in entries}
    _check(len(entries)==len(table) and set(table)==RESERVED|{a['name'] for a in plan['animations']},'控制器变量表不符')
    start=_text(w.message(table['Starting Animation'],16),1)
    _check(start==plan['starting'],'文件首播名不符')
    def pairs(key):
        d=w.message(table[key],37)
        keys,values=_many(d,501),_many(d,502)
        rows=[_many(w.message(row,35),1) for row in _many(d,1)]
        _check(len(keys)==len(values)==len(rows) and rows==[[k,v] for k,v in zip(keys,values)],'两份帧表不一致')
        return rows
    speed={_text(w.message(k,16),1):w.unpack_fixed32(w.first_field(w.message(v,15),1,5))
           for k,v in pairs('Animation FPS')}
    result={}
    for clip in plan['animations']:
        key=clip['name']
        _check(key in speed and math.isclose(speed[key],clip['seconds']*(1 if clip['loop'] else -1),rel_tol=1e-6),'动作速度或循环标记错误')
        ids=[]
        for n,(k,v) in enumerate(pairs(key),1):
            _check(w.first_varint(w.message(k,13),1)==n,'帧表顺序错误')
            ids.append([w.first_varint(ref,2) for ref in _many(w.message(v,33),1)])
        _check(len(ids)==len(clip['frames']),'帧数错误')
        result[key]=ids
    return dict(starting=start,signed_seconds=speed,frame_guids=result)


def _read(blob,plan,result):
    doc=import_gia_bytes(blob)
    entities={e.guid:e for e in doc.entities}
    _check(len(entities)==len(doc.entities) and len(doc.all_decorations())==result['count'],'总件数或实体编号错误')
    _check(len(doc.node_graphs)==int(plan['animated'] or plan['auto_assemble']),'控制图数量错误')
    by_frame={row['index']:row['pieces'] for row in result['frames']}
    data=dict(version=doc.game_version,entities=len(entities),decorations=result['count'],graphs=len(doc.node_graphs))
    if doc.node_graphs:
        roots=[e for e in doc.entities if e.graph_guid==doc.node_graphs[0]['guid']]
        _check(len(roots)==1 and roots[0].dynamic,'找不到唯一动态控制器')
    if plan['animated']:
        data.update(_read_controller(roots[0],plan))
        entities.pop(roots[0].guid)
    for clip in plan['animations']:
        for j,index in enumerate(clip['frames']):
            ids=data['frame_guids'][clip['name']][j] if plan['animated'] else sorted(entities)
            pieces=[]
            for guid in ids:
                _check(guid in entities,'帧实体重复或缺失')
                ent=entities.pop(guid)
                _check(len(ent.decorations)<=999 and ent.collision==plan['collision'],'宿主件数或碰撞不符')
                _check(not plan['animated'] or (ent.dynamic and ent.follow),'帧缺跟随组件')
                for d in ent.decorations:
                    _check(d.template_id==10009001 and d.owner_id==guid,'装饰模板或归属错误')
                    pieces.append([*d.position,*d.scale,d.appearance.color_rgb])
            actual=np.asarray(pieces)
            expected=np.asarray(by_frame[index])
            _check(actual.shape==expected.shape and len(actual) and
                   np.array_equal(actual[:,6],expected[:,6]) and
                   np.allclose(actual[:,:6],expected[:,:6],atol=1e-5,rtol=1e-7),'帧坐标、倍率或颜色错误')
    _check(not entities,'发现未被帧表引用的实体')
    return data


def make(doc,r):
    inline=None
    if 'frame_source' in r:
        from .sprite_engine import prepare,workshop
        src=r['frame_source']
        _check(isinstance(src,dict) and isinstance(src.get('path'),str) and 'frames' not in r,'请只给帧表 frames 或 frame_source 原图')
        inline=prepare(workshop(),src['path'],{k:v for k,v in src.items() if k!='path'},inline=True)
        r={**inline['params'],**r}
    plan=_plan(r)
    frames,summary=_frames(doc,r['frames'],plan,inline)
    result=_engine(plan,frames)
    blob=base64.b64decode(result.pop('data'),validate=True)
    readback=_read(blob,plan,result)
    output=dict(plan,count=result['count'],readback=readback,sha256=hashlib.sha256(blob).hexdigest(),
                frames=[dict(summary[v['index']],index=v['index'],count=v['count'],pixels=v['pixels']) for v in result['frames']],
                notes=['原库6.7格式。仅核实文件，未验证游戏实际播放。半透明依阈值取舍。'])
    # 原写入器按秒记录打包时间。比较试算与另存时另给件数据指纹，不改原件格式。
    output['piece_sha256']=hashlib.sha256(json.dumps(result['frames'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if inline:
        output['frame_source']={k:inline[k] for k in ('durations_ms','source_loop','optimization','source_sha256')}
        if inline['source_loop'] not in (0,None):
            output['notes'].append('原图指定了有限重复次数，控制图默认播放一次，需要重复请明确编排动作帧表。')
    if plan['write']:
        suffix=' · 帧动画.gia' if plan['animated'] else ' · 精灵.gia'
        path=available(checked_path(EXPORT/(plan['name']+suffix),{'.gia'},write=True))
        atomic_write(path,blob,replace=False)
        actual=path.read_bytes()
        _check(actual==blob and _read(actual,plan,result)==readback,'落盘结果和试算不符')
        output.update(path=str(path),message='已另存 '+str(path))
    else:output['message']=f"精灵试算 · {result['count']}件 · {readback['graphs']}张控制图，未写文件"
    return output
