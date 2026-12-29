"""分件、转换、复开、读回、再验。只向独立的新目录写入。"""
from __future__ import annotations

from collections import Counter
import json
import numpy as np

from stage4_convert import convert, verify_package
from stage4.safe import check_path,write_new,digest,serialize
from .source import TRIAL,LOG,ORIGINAL_HASH,OLD_REQUEST_HASH,PATCH,require,surfaces
from .parts import convert_rows,THIN
from .inspect_gia import decode,old_voxels,space,geometry,compare_pixels,project,camera

CASES = (
    ('原图/轻量','distant',False,None),
    ('原图/换回底座','vector',False,'原图/轻量'),
    ('原图/再换回像素边','exact',False,'原图/换回底座'),
    ('局改/逐像素','exact',True,'原图/再换回像素边'),
    ('局改/斜边与原底座','vector',True,'局改/逐像素'),
    ('局改/轻量','distant',True,'局改/斜边与原底座'),
)
SET = '提灯同预算'
TITLES = ('原图 · 轻量','原图 · 换回底座','原图 · 再换回像素边','局改 · 逐像素',
          '局改 · 原底座与斜边','局改 · 轻量')


def local_path(p,*,new=False,file=False):
    return check_path(p,new=new,file=file,roots=(TRIAL,LOG))


def request_for(blob,mode,edited,revision,budget):
    rows,ledger = convert_rows(blob,mode,edited)
    require(len(ledger)==25 and ledger[-1]['primitive']==24,'本试件只处理原整灯分区')
    table = {'schema':'stage4.lantern-source.v1','input_file':'input.glb','input_sha256':digest(blob),
             'original_sha256':ORIGINAL_HASH,'budget_request_sha256':OLD_REQUEST_HASH,
             'mode':mode,'edited':edited,'uv0_patch_xyxy_exclusive':PATCH if edited else None,
             'units':'m','basis':'project_yup','coordinates':'(-x,y,z), one world transform',
             'texture':'sRGB PNG * linear factor; nearest; CLAMP_TO_EDGE; opaque',
             'thin_plate_mm':THIN*1000,'source_surfaces':ledger,
             'input_triangles':sum(r['input_triangles'] for r in ledger),
             'after_planar_collapse':sum(r['coalesced_triangles'] for r in ledger),
             'size_splits':0,'deleted_objects':[],'decorations':len(rows),
             'prefabs':dict(Counter(str(r['prefab_id']) for r in rows)),
             'in_game_verified':False}
    req = {'schema':'stage3.request.v1','project_id':'tideline_stage4_lantern',
           'lineage_id':'whole_'+ORIGINAL_HASH[:12],'revision':revision,
           'mode':'grouped','max_per_host':999,'glb_basis':'project_yup',
           'budget':budget, 'parts':rows,'source_sha256':digest(serialize(table)),
           'in_game_verified':False}
    return req,table


def generate(folder,blob,mode,edited,revision,budget,previous=None,*,expect_fail=False):
    req,table = request_for(blob,mode,edited,revision,budget)
    target = local_path(folder,new=True)
    source = target/'请求'
    out = target/'结果'
    write_new(source/'input.glb',blob)
    write_new(source/'source.json',table)
    write_new(source/'request.json',req)
    status = convert(source/'request.json',out,previous)
    if expect_fail:
        require(not status['ok'] and set(z.name for z in out.iterdir())=={'result.json'} and
                '预算不足' in str(status['errors']), '预算拒绝未生效或留有误报')
    else:
        require(status['ok'] and status['counts']['decorations']==len(req['parts'])<=budget,
                '未导出预期件数 '+str(status['errors']))
    return status


def compare_shape(source,scene):
    def front(m,yaw,pitch):
        return project(m,[0,.395,0],camera(yaw,pitch),(.66,.91),(330,455))[1]
    views = []
    for yaw,pitch in ((0,0),(44,18),(90,0),(165,-14)):
        original,actual = front(source,yaw,pitch),front(scene,yaw,pitch)
        a,b = np.isfinite(original),np.isfinite(actual)
        common = a & b
        diff = np.abs(original[common]-actual[common])*1000
        views.append({'yaw_deg':yaw,'pitch_deg':pitch,'mm_per_sample':2.,
                      'changed_silhouette_samples':int((a^b).sum()),
                      'missing':int((a&~b).sum()),'extra':int((b&~a).sum()),
                      'union_samples':int((a|b).sum()),
                      'coincident_depth_p99_mm':float(np.quantile(diff,.99))})
    return views


def certify(folder,blob,mode,edited,revision,budget,*,run_silhouettes=False):
    local_path(folder)
    request = folder/'请求/request.json'
    result = folder/'结果'
    source = local_path(request.parent/'input.glb',file=True).read_bytes()
    require(source==blob,'与预期的整件输入不一致')
    req,table = request_for(source,mode,edited,revision,budget)
    for f,val in [(request,req),(request.parent/'source.json',table)]:
        require(local_path(f,file=True).read_bytes()==serialize(val),'请求或源部位表与 GLB 不匹配')
    checked = verify_package(request,result)
    require(checked['ok'] and checked['in_game_verified'] is False,'离线复核未过或冒充实机')
    scene,proof = decode(result/'candidate.gia')
    original = surfaces(source)
    read = json.loads((result/'result.json').read_bytes())
    counts = read['counts']
    proof.update(input_glb_sha256=digest(source),mode=mode,edited=edited,revision=revision,budget=budget,
                 prefabs=table['prefabs'],input_triangles=table['input_triangles'],
                 triangles_after_planar_collapse=table['after_planar_collapse'],
                 requested_decoration_rows=len(req['parts']),per_host=counts['per_host'],
                 reused=counts['reused_parts'],direct_checked=checked['verification']['direct_checked'],
                 texture_plan=table['source_surfaces'][-1]['color_plan'],
                 geometry=geometry(original,scene),space=space(scene),pixels=compare_pixels(original,scene),
                 in_game_verified=False)
    if run_silhouettes:
        proof['silhouettes'] = compare_shape(original,scene)
    require(proof['decorations']==len(req['parts'])==proof['direct_checked'] and
            proof['per_host']==[proof['decorations']] and proof['hosts']==1,'数量或直接件复核漏项')
    gaps = proof['space']
    src_gaps = space(original)
    require(gaps['clear_handle_rays_of_99']==src_gaps['clear_handle_rays_of_99']==99 and
            abs(gaps['top_m']-src_gaps['top_m']) < 1.e-6 and
            np.allclose(gaps['body_gap_mm'],src_gaps['body_gap_mm'],atol=.001,rtol=0) and
            np.allclose(gaps['texture_gap_mm'],np.array(src_gaps['texture_gap_mm'])-.1,atol=.001,rtol=0),
            '提手孔、细缝、正反或高度变化')
    pixels = proof['pixels']
    require(pixels['total']==4096 and not pixels['dense_missing'],'纹理出现孔洞')
    if mode in ('exact','vector','distant'):
        require(pixels['matched']==4096 and
                (pixels['dense_mismatches']==0 if mode=='exact' else
                 pixels['dense_mismatches']/pixels['dense_samples']<.01),
                '原色、小印、像素或接缝损失超出本试件预期')
        if edited:
            require(pixels['patch_matched']==121 and pixels['near_edge_matched']==40 and
                    pixels['dark_line_matched']==5 and pixels['open_notch_matched'] and
                    pixels['cyan_stamp_pixel']==[50,210,201],'保护的局部修改丢失')
    for item in proof['geometry']:
        limit = 3.01 if mode=='distant' and item['primitive']==0 else (
            .301 if item['primitive']==24 else .101)
        require(max(item['source_to_actual_mm'],item['actual_corner_to_source_mm'])<=limit,
                '回读采样偏差超范围 '+str(item))
    return scene,proof


def compare_reuse(previous,folder,selected):
    def bypart(base):
        vals = json.loads(local_path(base/'结果/readback.json',file=True).read_bytes())['records']
        return {v['part_id']:v for v in vals if v['owner_id'] != f'node00.primitive{selected:02}'}
    a,b = bypart(previous),bypart(folder)
    require(a.keys()==b.keys(),'换回局部时影响了别处的归属')
    reuse = {r['part_id'] for r in json.loads((folder/'结果/result.json').read_bytes())['parts'] if r['reused']}
    for name,row in a.items():
        require(name in reuse and b[name]['owner_id']==row['owner_id'] and
                all(b[name][k]==row[k] for k in ('prefab_id','appearance','collision','world_matrix','protected')),
                '非选区没有原样复用 '+name)
    return {'selected_primitive':selected,'other_rows_preserved':len(a),
            'other_rows_sha256':digest(serialize([{k:v for k,v in r.items() if k not in ('gia_id','host_id')}
                                                   for r in a.values()]))}


def control(blob):
    scene,meta = old_voxels()
    source = surfaces(blob)
    meta.update(input_glb_sha256=digest(blob),space=space(scene,archive=True),
                pixels=compare_pixels(source,scene),silhouettes=compare_shape(source,scene),
                in_game_verified=False)
    return scene,meta
