"""面板与本机助手共用的工作命令。写入沿用工坊提案、锁、历史和回滚。"""
from copy import deepcopy
from pathlib import Path
import json,os,re,subprocess,uuid
import bpy,numpy as np
from . import workart,workshape
from .assets import native
from .config import ROOT,WORK,LIBRARY,checked_path,atomic_write
from .project import transaction as tx,proposals,live,batches,patch
from .modeling import free,surgery
from .io import shell
from .preview import assembly,render

ACTIONS={
 'tumble':'Tumblify 连续画刷、持续投放和逐件磁吸',
 'anchor_mate':'BOSL2 · 通用锚点对接',
 'building_tools':'Building Tools · 平面、楼层、屋顶、门窗、阳台、楼梯、道路和阵列',
 'architect_plan':'Game Architect 原规划检查和整楼生成',
 'atrium_plan':'Atrium 房间、走廊、回路和楼内通达',
 'wall_kit':'成套素墙或菱花墙、内外转角、门洞与收边','capture_kit':'整套登记手搭配方','tile_profile':'从实物 UV 量砖缝',
 'kit_seams':'量构件接缝、漏缝和穿插','kit_sheet':'拍摄成套构件图册','export_kit':'按组导出并逐件回读',
 'day_cycle':'全天光照','blender_inspect_motion':'逐帧检查动作','blender_inspect_attachments':'逐帧检查挂点',
 'sprite':'图案动画','piece_select':'选拼装件','scene_style':'纳西妲风格预览','reduce_plan':'对照省件','split_asset':'拆件副本','animation':'动画运动器','editable_assembly':'另存可编辑拼装','scene_glb':'输出场景 GLB','scene_plan':'文字搭景','terrain_plan':'读取地形','terrain_brush':'试刷地形','texture_info':'已登记贴图','texture_adjust':'贴图调色',
 'painting':'按图分层、提线或折画',
 'part_precision':'设置部位精度','opening':'通孔抽查','vertex_edit':'局部改点','confirm_source':'核对手动合并来源','mesh':'自由网格','shape':'沿轮廓造型','texture_register':'登记贴图','arrange':'排列',
 'face_candidates':'找局部面','split_faces':'拆选面','join_parts':'合并并记来源',
 'art_query':'美术检索','look':'同角度看图','align_reference':'对齐参考图','notes':'作品备忘',
 'asset_layout':'沿路与区域摆放','asset_sheet':'编号拼图','asset_measure':'测量原件','asset_place':'试摆与换件','favorite':'收藏',
 'library_settings':'本机目录','collection_list':'收藏和最近使用','convert':'千星效果','source_select':'定位原件',
 'estimate':'估件数','dependencies':'检查依赖','mesh_read':'读取选面与 UV'}
READS={'day_cycle','blender_inspect_motion','blender_inspect_attachments','reduce_plan','scene_plan','terrain_plan','terrain_brush','texture_info','opening','asset_sheet','asset_measure','collection_list','art_query','look','align_reference','convert','estimate','face_candidates','source_select','dependencies','mesh_read'}
READS.update(('tumble','anchor_mate','building_tools','architect_plan','atrium_plan', 'wall_kit','tile_profile','kit_seams','kit_sheet'))
IMAGES={'.png','.jpg','.jpeg','.webp'}

def _probe_library():
    """只读主目录，检查清单有效性和一个带实物的样本。各件导入时另做完整散列检查。"""
    import hashlib
    table=LIBRARY/'catalog.json'
    modern=table.is_file()
    table=table if modern else LIBRARY/'inventory.json'
    if not table.resolve().is_relative_to(LIBRARY) or not table.is_file():
        raise ValueError('未找到素材索引')
    info=json.loads(table.read_bytes())
    rows=info['assets'] if modern else info
    if not isinstance(rows,list) or not rows:raise ValueError('素材索引没有记录')
    sample=None
    for item in rows:
        rel=(item.get('file') or item.get('glb')) if modern else item.get('glb')
        if not rel:continue
        if item.get('id') is None or not item.get('name') or (not modern and not (item.get('internal_name') and item.get('group'))):
            raise ValueError('素材记录缺编号、名称或分类')
        rel=Path(rel)
        if rel.anchor or '..' in rel.parts or rel.suffix.lower()!='.glb':
            raise ValueError('模型相对路径无效')
        if sample is not None:continue
        model=(LIBRARY/rel).resolve()
        if not model.is_relative_to(LIBRARY) or not model.is_file():
            raise ValueError('索引所指模型缺失')
        with model.open('rb') as fp:
            header=fp.read(12)
            if header[:8]!=b'glTF\x02\x00\x00\x00' or int.from_bytes(header[8:12],'little')!=model.stat().st_size:
                raise ValueError('模型文件头或长度不符')
            fp.seek(0)
            digest=hashlib.file_digest(fp,'sha256').hexdigest()
        want=(item.get('mesh') or {}).get('sha256') or item.get('sha256')
        if want and want.lower()!=digest:raise ValueError('索引与模型不符')
        points,faces=native._read(str(model),digest)
        if not len(points) or not len(faces):raise ValueError('模型为空')
        sample=dict(file=rel.as_posix(),vertices=len(points),faces=len(faces),sha256=digest)
    if sample is None:raise ValueError('没有可读模型')
    # 用正式目录解析器再检查别名、尺寸、旧版验证表和分类字段。
    catalog=native.Catalog(LIBRARY,use_bindings=False)
    if not catalog.available or not any(item.get('glb') for item in catalog.assets):
        raise ValueError('目录没有可用实物')
    return dict(index=table.name,rows=len(rows),sample=sample)



def _probe_space():
    from .bridge import relations
    empty=dict(schema_version='bas-scene-ir/0.1',source='',blender_version=bpy.app.version_string,frame=1,
               meters_per_unit=1.,limitations=[],objects=[])
    result=relations.execute(dict(scene=empty,options={}),timeout=5)
    if result['scene_object_count']!=0 or not isinstance(result['quality']['issues'],list):
        raise ValueError('返回值不符合空间检查协议')
    return dict(objects=result['scene_object_count'],status=result['quality']['status'])


def _current_health():
    # 同一套状态供手动、MCP 和后台识别活稿。目录或程序变化时复查。
    from .bridge import relations
    try:
        engine=relations.runtime()
        engine_key=(engine,native._signature(engine))
    except (OSError,RuntimeError,ValueError):engine_key=None
    if engine_key is None or _last.get('engine')!=engine_key:
        try:running=bool(engine_key is not None and _probe_space())
        except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.TimeoutExpired):
            running=False
        _last.update(engine=engine_key,running=running)
    health,_=_library_health()
    return dict(health,sceneRuntime=_last['running'])


def _library_health(*,refresh=False):
    """依赖检查与日常状态使用实际检索的同一份合并库。人工复查还会重读索引。"""
    from struct import error as InvalidData
    try:
        if refresh:native.catalog.cache_clear()
        lib=native.catalog()
        sample=_last.get('sample')
        if refresh or _last.get('catalog') is not lib or not sample or _last['model']!=native._signature(sample):
            probe=_probe_library()
            sample=LIBRARY/probe['sample']['file']
            _last.update(catalog=lib,sample=sample,model=native._signature(sample),probe=probe)
        if not lib.available or not lib.assets:raise ValueError('没有可用素材')
    except (OSError,ValueError,TypeError,AttributeError,IndexError,KeyError,RuntimeError,ArithmeticError,InvalidData) as exc:
        _last.pop('catalog',None)
        error=str(exc) if isinstance(exc,native.CatalogError) else _library_issue
        return dict(library=False,assetCount=0,libraryMessage=error),None
    warning=''
    if lib.offline:
        warning='附加库离线，已保留其他可用素材。请检查目录和索引文件。'+'、'.join(lib.offline)
    return dict(library=True,assetCount=len(lib.assets),libraryMessage=warning),_last['probe']


_last={}
_library_issue='主库原件和本机还原所需的索引或模型无法读取，请核对素材库完整性并设置 QIANXING_LIBRARY 到 library 文件夹'


def dependencies():
    from .vendor.pascal import runtime
    issues=[]
    probes={}
    def node(entry,body):
        attempt=subprocess.run(runtime.arguments(entry),input=json.dumps(body).encode('utf8')+b'\n',
            capture_output=True,timeout=10,**runtime.options())
        if attempt.returncode:raise ValueError('入口未启动')
        data=json.loads(attempt.stdout)
        if data.get('ok') is not True or not data.get('value'):raise ValueError('没有可用结果')
        return data['value']
    try:
        args=runtime.arguments('dimensions.mjs')
        probe=subprocess.run([args[0],'--version'],capture_output=True,timeout=5,**runtime.options())
        if probe.returncode or int(probe.stdout.strip()[1:].split(b'.')[0])<24:raise ValueError()
        size=node('dimensions.mjs',dict(points=[[0,0,0],[3,4,0]],settings={}))
        if len(size)!=1 or size[0]['value']!=5:raise ValueError()
        schema=node('recipes.mjs',dict(cmd='schema'))
        if not isinstance(schema,dict):raise ValueError()
        probes['pascal']=dict(dimension=5,recipe_schema=sorted(schema),node=probe.stdout.strip().decode())
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError,subprocess.TimeoutExpired):
        issues.append('配方或标注组件无法运行。请检查插件是否完整。配方、软边拟合、网格精简和 Node 交叉回读需 Node 24，请设置 QIANXING_NODE。Python 独立回读仍可用')
    try:
        from .workart import strokes
        test=np.zeros((8,8),np.uint8)
        test[:,4:]=255
        if not strokes.edges(test,'Canny').any():raise ValueError('缺少测试边缘')
        probes['canny']=True
    except (OSError,ValueError,RuntimeError,ImportError,KeyError,subprocess.TimeoutExpired):
        issues.append('提线和变宽矩形带需要 OpenCV 和 NumPy，请把 QIANXING_OPENCV_PYTHON 指向可用的本机 python.exe。旧版提线可选 legacy')
    try:
        probes['space']=_probe_space()
    except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.TimeoutExpired):
        issues.append('空间关系检查缺少可用的 bas-runtime，请恢复随包程序或设置 QIANXING_BAS_RUNTIME')
    health,probe=_library_health(refresh=True)
    if health['libraryMessage']:issues.append(health['libraryMessage'])
    if probe is not None:probes['library']=deepcopy(probe)
    return dict(issues=issues,probes=probes,root=str(ROOT),work=str(WORK),library=str(LIBRARY),message=' · '.join(issues) or '本机依赖已找到')

def image_data(path):
    image=bpy.data.images.load(str(path),check_existing=False)
    try:return shell.pixels(image)
    finally:bpy.data.images.remove(image)

def sheet(r,doc):
    from .assets.gallery import sheet as make_sheet
    return make_sheet(r,doc)

def _paired_owners(shot,aliases):
    """对照时按真实输出归属比较可见像素。保持原始照片和逐件采样记录不变。"""
    if not aliases or not shot.get('field'):return shot
    import base64
    from .workart.audit import _field
    mask,ids=_field(shot)
    keys={}
    values=np.zeros(max(ids.values(),default=0)+1,dtype='<u4')
    for key,index in ids.items():
        owner=aliases.get(key,key)
        values[index]=keys.setdefault(owner,len(keys)+1)
    field=dict(shot['field'],ids=keys,data=base64.b64encode(values[mask].tobytes()).decode('ascii'))
    return dict(shot,field=field)

def look(doc,obs,r,*,trial=False):
    stage=workart.lighting(r.get('mode','base'),r.get('hour',16))
    cam=r.get('camera') or {}
    if not isinstance(cam,dict):raise ValueError('机位需要位置、朝向和焦距')
    before=checked_path(r['before'],{'.png'}) if r.get('before') else None
    previous_info={}
    if before:
        from .workart.audit import prior_shot
        previous_info[str(before)]=prior_shot(before,doc.project_uid,full=True)
        prior=previous_info[str(before)]
        if prior.get('proposal') and (prior['proposal']!=r.get('proposal') or prior['revision']!=doc.revision):
            raise ValueError('改前图属于其他提案或旧版，请在当前提案重新拍摄')
        if prior.get('receipt') and (r.get('source')!='gia' or prior['receipt']!=doc.gia_mapping.get('receipt')):
            raise ValueError('改前图来自另一份核对文件，请重新拍摄')
        previous=previous_info[str(before)]['camera']
        if cam and cam!=previous:raise ValueError('改前改后请使用同一机位')
        cam=previous
    width=r.get('width') or max(256,min(4096,cam.get('width',640)))
    height=r.get('height',round(width*cam.get('height',width)/max(1,cam.get('width',width))))
    if cam.get('width') and abs(height-width*cam['height']/cam['width'])>.501:
        raise ValueError('拍摄宽高比例与参考机位不同')
    if before and (width,height)!=(cam['width'],cam['height']):raise ValueError('对照图请沿用原始分辨率')
    angle=r.get('view','斜前')
    opts=dict(cmd='render_views',mode=stage['preset'],study=stage['mode'],width=width,height=height,
              samples=r.get('samples',4),raw_colors=stage['raw_colors'],source=r.get('source','scene'),views=[angle])
    for field in ('hour','sky','eye_height','ground_z','focus','context'):
        if field in r:opts[field]=r[field]
    if cam:opts['camera']={angle:cam}
    if 'path' in r:opts['path']=r['path']
    if r.get('ids') and opts['source']=='visible':
        opts['ids']=r['ids']
        available=set(obs)|{o.get('qx_shell') for o in bpy.context.scene.objects if o.get('qx_preview')}
        if set(r['ids'])-available:raise ValueError('找不到指定的可见物件')
        chosen={k:obs[k] for k in r['ids'] if k in obs}
    else:chosen={k:obs[k] for k in r['ids']} if r.get('ids') else obs
    if r.get('ids') and opts['source']=='gia':
        opts['guids']=[int(k) for k,v in doc.gia_mapping.get('origins',{}).items() if any(i in chosen for i in v.get('parts',[v['part']]))]
        if not opts['guids']:raise ValueError('回读稿未包含这些部位')
    assembly_info={}
    if opts['source']=='assembly':
        from .io import receipts
        settings=r.get('conversion',{})
        if not isinstance(settings,dict):raise ValueError('拼装参数须为字典')
        settings=dict(settings,cmd='convert',show=False)
        assembled,rows=assembly.plan(doc,obs,settings)
        opts['_assembly']=assembled
        opts['_transforms']=receipts.transforms(rows)
        opts['_origins']={str(x['guid']):receipts.origin(doc,x) for x in rows}
        opts['guids']=[int(k) for k,v in opts['_origins'].items() if any(i in chosen for i in v['parts'])]
        if not opts['guids']:raise ValueError('取景范围中没有输出件')
        assembly_info=dict(count=len(rows),hosts=receipts.groups(assembled),**receipts.check_loss(doc,rows,settings))
        included={i for x in opts['_origins'].values() for i in x['parts']}
        chosen={k:o for k,o in chosen.items() if k in included}
    elif opts['source']=='gia' and doc.gia_mapping.get('scope'):
        chosen={k:o for k,o in chosen.items() if k in doc.gia_mapping['scope']}
        opts['_transforms']=doc.gia_mapping.get('transforms',{})
    shared={}
    aliases={}
    if opts['source'] in ('gia','assembly'):
        origins=opts.get('_origins',doc.gia_mapping.get('origins',{}))
        visible=set(map(str,opts['guids'])) if 'guids' in opts else None
        for guid,item in origins.items():
            ids=item.get('parts') or [item['part']]
            if len(ids)<=1 or visible is not None and str(guid) not in visible:continue
            shared[guid]=ids
            aliases.update((k,item['part']) for k in ids)
        if aliases:
            # 选到任一原件，文件里看到的都是整块长板。两边必须取同一组来源。
            chosen={k:o for k,o in obs.items() if k in chosen or k in aliases}
    ref=checked_path(r['reference'],IMAGES) if r.get('reference') else None
    pair=opts['source'] in ('gia','assembly') and r.get('paired')
    original=render.inspect_views(doc,chosen,dict(opts,source='export',_pair_original=True)) if pair else None
    focus=opts.get('focus')
    if focus in aliases:opts['focus']=aliases[focus]
    pic=render.inspect_views(doc,chosen,opts,match=original['cameras'] if pair else None)
    if shared:
        pic['shared_sources']=shared
        pic.setdefault('included',list(chosen))
        if focus in aliases:pic['shared_focus']=dict(requested=focus,output=aliases[focus])
    from .workart.audit import record_shot,compare
    identity=dict(proposal=r.get('proposal'),receipt=doc.gia_mapping.get('receipt') if opts['source']=='gia' else None)
    current=record_shot(pic,doc.project_uid,**identity)
    if original:
        previous_info[original['picture']]=_paired_owners(record_shot(original,doc.project_uid,**identity),aliases)
        pic['original_included']=original.get('included',[])
    if opts['source']=='gia':
        pic.update(checked_file=opts['path'],receipt=doc.gia_mapping.get('receipt'),
                   file_scope=doc.gia_mapping.get('scope',[]))
    pic['note']=stage['note']
    if assembly_info:pic['assembly']=assembly_info
    pic['preferences']=doc.settings.get('qx_notes',{}).get('preferences',[])
    if original:pic['original_audit']=original.get('audit',{})
    if ref:pic['reference']=str(ref)
    if pair or ref or before:
        paths=([str(before)] if before else [])+([original['picture']] if pair else [])+[pic['picture']]+([str(ref)] if ref else [])
        pic['audit']['comparison']=compare(pic,[path for path in paths if path!=pic['picture']],image_data,current=current,previous=previous_info)
        if shared and original:
            for result in pic['audit']['comparison']:
                if result.get('file')==original['picture'] and result.get('silhouette'):
                    result['silhouette']['basis']='同机位可见面采样。合并件按整件比较，逐段原件见 shared_sources'
        scale=min(1,2048/max(width,height))
        sx,sy=max(1,round(width*scale)),max(1,round(height*scale))
        buf=np.zeros((sy,sx*len(paths),4),np.float32)
        buf[:,:,3]=1
        for i,path in enumerate(paths):
            src=image_data(path)
            h,w=src.shape[:2]
            scale=min(sy/h,sx/w)
            dh,dw=max(1,round(h*scale)),max(1,round(w*scale))
            y,x=(sy-dh)//2,i*sx+(sx-dw)//2
            buf[y:y+dh,x:x+dw]=src[np.arange(dh)[:,None]*h//dh,np.arange(dw)[None,:]*w//dw]
        out=Path(pic['folder'])/'对照.png'
        image=bpy.data.images.new('工坊对照',buf.shape[1],sy,alpha=True,float_buffer=False)
        try:
            image.pixels.foreach_set(buf.ravel())
            image.filepath_raw=str(out)
            image.file_format='PNG'
            image.save()
        finally:bpy.data.images.remove(image)
        label=('试改稿导出范围、试改拼装' if trial else '原稿导出范围、实际拼装') if pair and opts['source']=='assembly' else ('原稿导出范围、回读' if pair else '当前拍摄')
        pic.update(picture=str(out),comparison=paths,message=('改前、' if before else '')+label+('、参考图' if ref else '')+' · 从左到右')
        from .preview.recent import keep
        keep(doc,str(out),opts['source'],opts.get('path'),paired=bool(pair or before))
    return pic

def place(work,r):
    from .assets import contact
    target=[0,0,0]
    key=r['assetId']
    row=native.entry(key)
    if not row.get('exportable') or row.get('conflict'):raise ValueError('素材编号缺失、冲突或缺文件，请先核对目录')
    pts,faces=native.actual(key)
    options=dict(r.get('options',{}))
    if options.pop('identity',row['identity'])!=row['identity']:raise ValueError('素材版本已变化，请重新搜索')
    mode=r.get('mode','free')
    if r.get('id'):
        part=tx.by_id(work,r['id'])
        previous=part.source_meta.get('placement',{})
        old_normal=previous.get('options',{}).get('normal') if previous.get('mode')==mode=='wall' else None
        options.setdefault('scale',part.scale)
        if 'target' not in r and 'ray' not in options:
            old=native.actual(part.prefab_id)[0]
            if (previous.get('mode')==mode and live.same(previous.get('matrix'),[list(v) for v in tx.transform(part)])):
                target=previous['target']
                if previous.get('support'):options.setdefault('support',previous['support'])
                if previous.get('identity')==row['identity'] and previous.get('anchor') is not None:
                    options.setdefault('anchor',previous['anchor'])
                for k,v in previous.get('options',{}).items():options.setdefault(k,v)
            elif mode=='free':target=list(part.location)
            else:
                transform=np.asarray(tx.transform(part))
                points=old@transform[:3,:3].T+transform[:3,3]
                if old_normal is not None:
                    n=np.asarray(options.setdefault('normal',old_normal))
                    band=points[points@n<=(points@n).min()+1e-5]
                    target=((band.min(0)+band.max(0))*.5).tolist()
                else:target=workshape.measure(points)[{'hang':'top','wall':'back'}.get(mode,'bottom')]
        if 'rotation' not in options:
            if old_normal is not None and options.get('align') is not False:
                from .workshape.spatial import wall_local_rotation
                options['rotation']=wall_local_rotation(part.rotation_euler,old_normal)
            else:options['rotation']=np.degrees(part.rotation_euler).tolist()
        part.source_meta.setdefault('replace_history',[]).append(dict(template=part.prefab_id,name=part.name,
            model_sha256=part.source_meta.get('model_sha256'),asset=part.source_meta.get('asset_key'),
            identity=part.source_meta.get('asset_identity')))
        old_name=native.part_entry(part)['name']
        patch.change_template(part,key)
        if part.name==old_name:part.name=row['name']
    else:
        part=patch.native_part(dict(assetId=key))
        work.add_part(part)
    pose=contact.fit(work,part.uid,pts,faces,mode,r.get('target',target),options)
    tx.edit(part,dict(position=pose['location'],rotation=pose['rotation'],scale=pose['scale']))
    kept={k:v for k,v in options.items() if k in ('gap','clearance','beam_axes','beam_limits','beam_thickness',
          'corner_normal','slope_mode','align')}
    kept['normal']=pose['normal']
    part.source_meta['placement']=dict(mode=mode,target=pose['target'],support=pose['support'],options=kept,
        matrix=[list(v) for v in tx.transform(part)],identity=row['identity'],version=row['version'])
    if options.get('anchor') is not None:
        part.source_meta['placement']['anchor']=list(options['anchor'])
        pose['anchor']=list(options['anchor'])
    tx.move_descendants(live.read(bpy.context.scene),work)
    from .assets import collections
    collections.save(work.settings,'recent',row['id'],identity=row['identity'])
    return dict(placement=pose,asset=row['id'])

def inspect_mesh(ob,r,doc=None):
    return surgery.inspect_mesh(ob,r,doc)

def dispatch(doc,obs,r,actor):
    cmd=r['cmd']
    from .bridge.contracts import writing
    if cmd not in READS and not (cmd=='notes' and 'changes' not in r) and (cmd!='split_asset' or writing(cmd,r)):
        if actor!='user' and (not r.get('project') or not r.get('op_id') or type(r.get('revision'))!=int):
            raise ValueError('写入前请先核对工程、版本与操作编号')
    if cmd in ('tile_profile','kit_seams'):
        from .spatial import kit_fit
        return kit_fit.tile_profile(obs,r) if cmd=='tile_profile' else kit_fit.seams(obs,r)
    if cmd=='kit_sheet':
        from .workart.kit_sheet import shoot
        return shoot(doc,obs,r)
    if cmd in ('wall_kit','capture_kit','export_kit'):
        from .project import kits
        if cmd=='wall_kit':return kits.wall_plan(doc,r)
        if cmd=='export_kit':return kits.export(doc,obs,r)
        return kits.register(doc,obs,r,actor)
    if cmd=='day_cycle':
        from .project.day_cycle import plan
        return plan(doc,r)
    if cmd in ('blender_inspect_motion','blender_inspect_attachments'):
        from .workshape.inspect_motion import inspect
        return inspect(doc,obs,r)
    if cmd=='dependencies':return dependencies()
    if cmd=='opening':
        from .spatial.opening import check
        return check(doc,obs,r)
    if cmd=='convert':return assembly.report(doc,obs,r)
    if cmd=='estimate':return assembly.report(doc,obs,dict(r,cmd='convert',show=False))
    if cmd=='source_select':
        from .commands import select
        if r.get('_shown_ids') and 'path' not in r and 'guid' not in r:return select(obs,r['_shown_ids'])
        if r.get('id') and 'guid' not in r and 'path' not in r:return select(obs,[r['id']])
        if r.get('ids') and 'guid' not in r and 'path' not in r:return select(obs,r['ids'])
        from .io.exchange import require_current
        data=require_current(doc,r)
        if 'ids' in r:
            ids=r['ids']
            if 'guid' in r or 'id' in r or not ids or set(ids)-set(data['scope']):raise ValueError('核对文件与定位部位不匹配')
            return dict(select(obs,ids),checked_file=data['path'])
        if r.get('id'):
            if r['id'] not in data['scope']:raise ValueError('这份文件未导出该部位')
            if 'guid' not in r:return dict(select(obs,[r['id']]),checked_file=data['path'])
        origin=data['origins'].get(str(r.get('guid')))
        if not origin:raise ValueError('这份文件中没有该输出编号')
        if r.get('id') and r['id'] not in origin['parts']:raise ValueError('输出编号与原件编号不对应')
        return dict(select(obs,[r['id']] if r.get('id') else origin['parts']),origin=origin,checked_file=data['path'])
    if cmd=='sprite':
        if r.get('preview_only') and r.get('write'):raise ValueError('图案预演不写文件')
        from .io import sprite
        return sprite.make(doc,r)
    if cmd=='piece_select':
        from .io.piece_select import choose
        return choose(doc,obs,r)
    if cmd=='reduce_plan':
        from .io import reduce_plan
        return reduce_plan.make(doc,obs,r.get('options',{}))
    if cmd=='split_asset':
        from .io.reedit import split_asset
        return split_asset(r)
    if cmd=='animation':
        from .io import animation
        if r.get('preview_only') and r.get('write'):raise ValueError('试算不写文件')
        return animation.run(r)
    if cmd in ('editable_assembly','scene_glb','scene_style') and r.get('preview_only'):
        raise ValueError('请先核对当前稿件，再明确执行另存')
    if cmd=='editable_assembly':
        from .io.editable import branch
        return branch(doc,obs,r,actor)
    if cmd=='scene_style':
        from .modeling import scene_style,scene_contract
        return scene_style.export_html(**{k:r[k] for k in scene_contract.STYLE if k in r})
    if cmd=='scene_glb':
        from .modeling import terrain_plan
        return terrain_plan.export_glb(r.get('path','场景.glb'))
    if cmd=='atrium_plan':
        from .modeling.atrium import plan
        return plan(r)
    if cmd=='architect_plan':
        from .modeling.architect import generate
        return generate(r)
    if cmd=='building_tools':
        from .modeling.building_tools import generate
        return generate(r,obs)
    if cmd=='anchor_mate':
        from .modeling.bosl import generate
        return generate(doc,obs,r)
    if cmd=='tumble':
        from .assets import tumblify
        return tumblify.run(doc,obs,r,actor)
    if cmd=='scene_plan':
        from .modeling import scene_layout
        return scene_layout.generate(doc,r.get('idea',''),r.get('options'))
    if cmd=='terrain_brush':
        from .modeling import terrain_brush,scene_contract
        return terrain_brush.generate(doc,**{k:r[k] for k in scene_contract.BRUSH if k in r})
    if cmd=='terrain_plan':
        from .modeling import terrain_plan
        return terrain_plan.generate(doc,checked_path(r['path'],{'.gia','.zip','.json'}),r.get('options'))
    if cmd=='texture_info':
        from .workart.grade import info
        return info(doc)
    if cmd=='art_query':
        if 'crazyworld' in r.get('context',{}):
            from .workart.crazyworld import execute
            return execute(doc,obs,r,actor)
        if actor=='user' and 'lines' not in r:r=dict(r,lines=15)
        result=workart.query(r.get('question',''),r.get('limit',6),notes=doc.settings.get('qx_notes',{}),
                             **{k:r[k] for k in ('document','start','lines','offset','context') if k in r})
        from .workart.archive import illustrations
        return illustrations(result,actor,r.get('image_offset',0))
    if cmd=='align_reference':
        options=r.get('options')
        if not isinstance(options,dict):raise ValueError('请填写机位参数')
        if 'fspy' in options:
            if len(options)!=1:raise ValueError('fSpy 工程与手工选点不能混用')
            from .workart import fspy
            return fspy.read(options['fspy'])
        if not all(k in options for k in ('landmarks_3d','landmarks_2d','image_size','init_pos')):
            raise ValueError('缺少完整的选点、图像尺寸或初始位置')
        return workart.fit_reference_camera_pnp(**options)
    if cmd=='look':return look(doc,obs,r)
    if cmd=='asset_sheet':return sheet(r,doc)
    if cmd=='asset_measure':
        from .assets import measurement
        return measurement.inspect(r['assetId'])
    if cmd=='collection_list':
        from .assets import collections
        return collections.report(native.catalog(),doc.settings,shared=r.get('shared',False))
    if cmd=='favorite' and r.get('shared'):
        if actor!='user' or r.get('preview_only'):raise ValueError('跨作品收藏只由作者在面板确认')
        from .assets import collections
        collections.shared_save(r['assetId'],enabled=r.get('enabled',True),identity=r.get('identity'))
        return dict(message='已更新跨作品收藏')
    if cmd=='face_candidates':return dict(items=surgery.candidates(obs[r['id']],r.get('options',{})))
    if cmd=='mesh_read':return inspect_mesh(obs[r['id']],r,doc)
    if cmd=='library_settings':
        if actor!='user':raise ValueError('只有本机用户可以设置素材目录和编号')
        return native.configure(r)
    if cmd=='notes' and 'changes' not in r:
        notes=doc.settings.get('qx_notes',{})
        return dict(notes=notes,text=workart.memo_text(notes),manual={p.uid:p.manual_override_fields for p in doc.active_parts() if p.manual_override_fields},
                    locks={p.uid:p.locks for p in doc.active_parts() if p.locks},revision=doc.revision)
    prior=proposals.replay(doc,r)
    if prior:return prior
    work=deepcopy(doc)
    extra={}
    if cmd=='confirm_source':
        if actor!='user':raise ValueError('未确认的来源只可由作者核对')
        p=tx.by_id(work,r['id'])
        lost=p.source_meta.pop('uncertain',[])
        if not lost or r.get('sources')!=lost:raise ValueError('请先查看这件待核对的来源编号')
        p.source_meta['manual_origins']=lost
        meta=p.source_meta
        witness=meta.pop('rejoin_witness',None)
        if witness!=[p.mesh_digest,meta.get('observed',{}).get('face_witness'),lost]:
            # 异源合并或标签无法逐面核实。仅保留作者确认的整件范围。
            meta['lineage_before_confirmation']={k:meta.pop(k) for k in
                ('segments','segment_order','face_origins','face_owner') if k in meta}
            meta['confirmed_mesh']=p.mesh_digest
    elif cmd=='vertex_edit':
        free.vertices_plan(work,obs,r)
    elif cmd in ('mesh','shape'):
        if cmd=='shape':spec=workshape.mesh(r['kind'],**r.get('options',{}))
        else:spec=r['mesh']
        p=free.plan(work,dict(r,mesh=spec),obs)
        if cmd=='shape':p.source_meta['form']=dict(kind=r['kind'],options=r.get('options',{}))
        if p.source_meta.get('construction'):extra['construction']=p.source_meta['construction']
    elif cmd=='texture_adjust':
        from .workart.grade import adjust
        if actor!='user' and not r.get('preview_only'):raise ValueError('贴图调色请先提交试改，等作者确认')
        extra=adjust(work,obs,r)
    elif cmd=='texture_register':
        key=batches.uid(r['key'])
        path=checked_path(r['path'],IMAGES)
        image_data(path)
        import hashlib
        previous=work.settings.get('qx_texture_sha',{}).get(key)
        fingerprint=hashlib.sha256(path.read_bytes()).hexdigest()
        if previous and previous!=fingerprint and any(key in x.source_meta.get('free_images',{}) for x in work.active_parts()):
            raise ValueError('这张原图仍在使用，请换标识登记，现有引用保持不变')
        work.settings.setdefault('qx_texture_sha',{})[key]=fingerprint
        work.settings.setdefault('qx_textures',{})[key]=str(path)
    elif cmd=='painting':
        from .workart import painting
        extra=painting.plan(work,r)
    elif cmd=='arrange':
        from .modeling.distribute import plan
        extra=plan(work,obs,r,actor)
    elif cmd in ('split_faces','join_parts'):surgery.plan(work,obs,r)
    elif cmd=='part_precision':
        if r.get('quality') not in ('high','balanced','light','inherit'):raise ValueError('请选择部位精度或恢复跟随全稿')
        if not isinstance(r.get('ids'),list) or not r['ids']:raise ValueError('请先选中部位')
        for k in r['ids']:
            p=tx.by_id(work,k)
            if r['quality']=='inherit':p.params.pop('qx_quality',None)
            else:p.params['qx_quality']=r['quality']
    elif cmd=='asset_place':extra=place(work,r)
    elif cmd=='asset_layout':
        from .assets.layout import plan
        extra=plan(work,obs,r)
    elif cmd=='favorite':
        if type(r.get('enabled',True))!=bool:raise ValueError('收藏开关须为布尔值')
        from .assets import collections
        collections.save(work.settings,'favorites',r['assetId'],enabled=r.get('enabled',True),identity=r.get('identity'))
    elif cmd=='notes':
        notes=workart.update_notes(doc.settings.get('qx_notes'),r['changes'])
        for row in notes['references']:checked_path(row['path'],IMAGES)
        work.settings['qx_notes']=notes
        extra['text']=workart.memo_text(notes)
    else:raise ValueError('未识别的操作')
    title=ACTIONS[cmd]
    if cmd=='asset_layout':
        title={'physics':'物理下落','drop':'下落堆叠','region':'区域摆放','path':'沿路摆放'}.get(r.get('kind'),title)
    result=proposals.commit_plan(doc,work,obs,r,actor,title)
    if 'construction' in extra:
        info=extra['construction']
        result['message']=' · '.join([info['summary'],*info.get('warnings',[]),result.get('message','')])
    if cmd in ('asset_place','asset_layout') and result.get('proposal') and actor=='user':
        from .project import trials
        try:result.update(trials.display(doc,obs,result['proposal']))
        except Exception:
            proposals._pending.pop(result['proposal'],None)
            raise
        tips='、'.join(extra.get('placement',{}).get('warnings',[]))
        if tips:result['message']+=' · '+tips
    return dict(result,**extra)

