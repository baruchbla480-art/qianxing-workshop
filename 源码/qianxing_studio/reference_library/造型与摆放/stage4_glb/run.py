"""从项目根执行 python -B -X utf8 源码/stage4_glb/run.py。默认只在唯一草稿里复跑。"""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import sys
from uuid import uuid4

sys.dont_write_bytecode = True
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[k] = '1'

if __package__ in ('',None):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from stage4.safe import write_new,digest,serialize
from stage4_glb.pipeline import (CASES,SET,TRIAL,LOG,compare_reuse,local_path,
    generate,certify,space,control,compare_pixels)
from stage4_glb.source import pack,unpack_glb,PATCH,read_old,stamp,require,surfaces
from stage4_glb.gallery import gallery
from stage4_glb.seams import stress_copy,repair_badge
from stage4_glb.parts import convert_rows
from stage4_convert import convert
import numpy as np


def verify_edit(raw,edited):
    a,b = surfaces(raw),surfaces(edited)
    require(len(a)==len(b),'局改改变了图元数')
    for p,q in zip(a,b):
        require(all(np.array_equal(getattr(p,k),getattr(q,k)) for k in ('v','f','uv','world')),
                '局改改变了几何、绕序、UV 或父级变换')
    changed = [i for i,(p,q) in enumerate(zip(a,b)) if not np.array_equal(p.rgb,q.rgb)]
    require(changed==[24],'局改影响了另一个实例或其他图元')
    x,y,x2,y2 = PATCH
    diff = np.any(a[24].rgb!=b[24].rgb,axis=-1)
    n = int(diff.sum())
    require(n>0 and n==diff[y:y2,x:x2].sum(),'局改越出选区')
    d0,t0 = unpack_glb(raw)
    d1,t1 = unpack_glb(edited)
    require(t1.startswith(t0) and d0['accessors']==d1['accessors'] and
            d0['images']==d1['images'][:len(d0['images'])] and
            d0['materials']==d1['materials'][:len(d0['materials'])],
            '原几何数据、图片或材质被覆盖')
    return {'changed_surfaces':changed,'changed_texels':n,'unchanged_surfaces':len(a)-1,
            'preserved_sha256_of_original_bin':digest(t0),'world_geometry_uv_equal':True}


def shared_fixture(raw):
    """为原单节点提灯新增两次同网格引用，明确区分补充试件和原稿。"""
    doc,bin0 = unpack_glb(raw)
    offset = np.array([1.22,.1,-.4])
    scale = np.array([1.2,.9,.85])
    angle = np.deg2rad(33.)
    doc['nodes'] = [
        {'name':'选中这盏','mesh':0,'translation':[-.45,0,0]},
        {'name':'同网格的另一盏','mesh':0,'translation':[.45,0,0]},
        {'name':'非均匀父级','children':[0,1],'translation':offset.tolist(),'scale':scale.tolist(),
         'rotation':[0,float(np.sin(angle/2)),0,float(np.cos(angle/2))]}]
    doc['scenes'][0]['nodes'] = [2]
    original = pack(doc,bin0)
    edited = stamp(original)
    meta = verify_edit(original,edited)
    q = surfaces(edited)
    a = surfaces(raw)
    c,s = np.cos(angle),np.sin(angle)
    rot = np.array([[c,0,s],[0,1,0],[-s,0,c]])
    sign = np.array([-1.,1.,1.])
    err = 0.
    for i,x in enumerate((-.45,.45)):
        for k,source in enumerate(a):
            goal = (((source.v*sign+[x,0,0])*scale) @ rot.T+offset)*sign
            err = max(err,float(np.abs(goal-q[i*len(a)+k].v).max()))
    require(err<1.e-7,'坐标、缩放或层级重复施加')
    new_doc,_ = unpack_glb(edited)
    require(new_doc['nodes'][1]['mesh']==0 and new_doc['nodes'][0]['mesh']==1 and
            np.array_equal(q[49].rgb,a[24].rgb) and q[24].material!=q[49].material,
            '共享材质没有分离')
    return original,edited,{**meta,'max_world_transform_error_m':err,'shared_before':True,
        'isolated_after':True,'units':'m','parent_scale':scale.tolist(),'rotation_y_deg':33,
        'before_sha256':digest(original),'after_sha256':digest(edited)}


def refuse_raw(folder,blob,budget):
    local_path(folder,new=True)
    source = folder/'请求'
    write_new(source/'input.glb',blob)
    req = {'schema':'stage3.request.v1','project_id':'tideline_stage4_lantern',
           'lineage_id':'guard','revision':1,'mode':'grouped','max_per_host':999,
           'budget':budget,'glb_basis':'project_yup',
           'parts':[{'kind':'mesh','glb':'input.glb','glb_sha256':digest(blob),
                     'owner_id':'whole','part_id':'whole_mesh','protected':True,
                     'appearance':{},'collision':{'is_active':True,'penetrable':False}}]}
    write_new(source/'request.json',req)
    ret = convert(source/'request.json',folder/'结果')
    require(not ret['ok'] and '贴图' in str(ret['errors']) and
            {p.name for p in (folder/'结果').iterdir()}=={'result.json'},
            '未阻止用中心色替代整幅纹理')
    return ret['errors']


def evidence(root,*,building,logs=None):
    local_path(root,new=building)
    if building:
        local_path(logs,new=True)
    raw,budget = read_old()
    modified = stamp(raw)
    pair,marked,shared = shared_fixture(raw)
    broken = stress_copy(modified)
    repaired,seam = repair_badge(broken)
    try:
        convert_rows(broken,'exact',True)
    except ValueError as exc:
        require('UV 不连续' in str(exc),'窄缝反例被其他错误提前拦截')
        seam['before_refused'] = str(exc)
    else:
        raise ValueError('未拦截意外的徽记窄缝')
    require(convert_rows(repaired,'exact',True)[0]==convert_rows(modified,'exact',True)[0],
            '接缝修复后的转换结果没有回到局改目标')
    editable = {'工作稿/整灯原稿.glb':raw,'工作稿/局改副本.glb':modified,
                '共享试件/同源两灯.glb':pair,'共享试件/仅改一盏.glb':marked,
                '接缝试件/人为错位.glb':broken,'接缝试件/保留双缝线对位.glb':repaired}
    for rel,data in editable.items():
        if building:
            write_new(root/rel,data)
        else:
            require(local_path(root/rel,file=True).read_bytes()==data,'工作稿发生变化，先核对依据 '+rel)
    scenes = {'原稿':surfaces(raw),'局改':surfaces(modified)}
    old,archive = control(raw)
    scenes['体素'] = old
    proofs = {'体素':archive}
    report = {'schema':'stage4.lantern-evidence.v1','input_sha256':digest(raw),
              'edited_sha256':digest(modified),'budget':budget,'edit':verify_edit(raw,modified),
              'supplementary_shared_fixture':shared,'artificial_seam':seam,'original_space':space(scenes['原稿']),
              'original_pixels':compare_pixels(scenes['原稿'],scenes['原稿']),
              'in_game_verified':False,'results':proofs}
    seq = list(CASES)
    for i,(tag,mode,edited,previous) in enumerate(seq,1):
        folder = root/tag
        blob = modified if edited else raw
        if building:
            generate(folder,blob,mode,edited,i,budget,root/previous/'结果' if previous else None)
        values,meta = certify(folder,blob,mode,edited,i,budget,run_silhouettes=True)
        if previous:
            selected = 0 if i in (2,6) else 24
            meta['reuse_checked'] = compare_reuse(root/previous,folder,selected)
        scenes[tag],proofs[tag] = values,meta
        print(tag,meta['decorations'],'件，复用',meta['reused'],'，色心',meta['pixels']['matched'],flush=True)
    if building:
        # 反例只交到草稿。图表可见，正式样板不混入损坏输入、超限件和未保留手改的结果。
        bad = local_path(logs/'反例',new=True)
        patched = logs/'修缝回读'
        generate(patched,repaired,'exact',True,4,budget)
        _,joint = certify(patched,repaired,'exact',True,4,budget)
        require(joint['source_gia_sha256']==proofs['局改/逐像素']['source_gia_sha256'],
                '接缝修复后实物与无缝局改文件不一致')
        write_new(logs/'修缝回读.json',joint)
        x = bad/'粗采样'
        generate(x,modified,'negative',True,1,budget)
        scenes['反例'],proofs['反例'] = certify(x,modified,'negative',True,1,budget)
        require(proofs['反例']['pixels']['patch_matched']==51,'反例没有测出实际失色')
        poor = bad/'粗采样保印'
        generate(poor,modified,'coarse',True,1,budget)
        _,proofs['粗采样保印'] = certify(poor,modified,'coarse',True,1,budget)
        require(proofs['粗采样保印']['pixels']['patch_matched']==121,
                '同等粗采样条件下保留小印失败')
        report['rejections'] = {
            'flat':generate(bad/'整灯平铺超限',raw,'flat',False,1,budget,expect_fail=True)['errors'],
            'one_piece_short':generate(bad/'局改少一件',modified,'exact',True,1,
                                      proofs['局改/逐像素']['decorations']-1,expect_fail=True)['errors'],
            'unsupported_raw':refuse_raw(bad/'未切原图',raw,budget)}
        write_new(logs/'验收复算.json',report)
        gallery(root,scenes,proofs)
        # 汇总与可重复通过的证据分开。拒错或有意失色仅在草稿保留。
        del report['rejections'],proofs['反例'],proofs['粗采样保印']
        write_new(root/'本地复核.json',report)
        files = {str(p.relative_to(root).as_posix()):digest(p.read_bytes())
                 for p in root.rglob('*') if p.is_file()}
        write_new(root/'文件摘要.json',files)
    else:
        recorded = json.loads(local_path(root/'本地复核.json',file=True).read_bytes())
        require(serialize(report)==serialize(recorded),'复开重算指标与原交付不符')
        files = json.loads(local_path(root/'文件摘要.json',file=True).read_bytes())
        for name,sha in files.items():
            p = local_path(root/name,file=True)
            require(root in p.parents and digest(p.read_bytes())==sha,'文件摘要不符 '+str(name))
    require(raw==read_old()[0],'旧原稿在验证期间发生变化')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument('--sample',action='store_true',help='仅在样板不存在时新建正式样板')
    g.add_argument('--verify',nargs='?',const=TRIAL/SET,type=Path,help='只读复开复核指定目录，默认正式样板')
    args = parser.parse_args()
    if args.verify is not None:
        root = local_path(args.verify)
        evidence(root,building=False)
    else:
        log = local_path(LOG/('复测-'+uuid4().hex[:10]),new=True)
        root = local_path(TRIAL/SET if args.sample else log/'对照',new=True)
        print('草稿',log,flush=True)
        evidence(root,building=True,logs=log)
    print('离线验收通过，未进游戏',root)


if __name__=='__main__':
    main()
