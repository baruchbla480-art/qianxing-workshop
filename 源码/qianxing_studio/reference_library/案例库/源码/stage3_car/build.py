"""从空白工厂场景构造一个新样件。拒绝将已有工程当输出。"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import uuid
import bpy

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage3_car import studio,identity
from stage3_car.model import Car


def create(style,look='bay'):
    if not bpy.app.background or bpy.data.filepath or '--factory-startup' not in sys.argv:
        raise RuntimeError('只在工厂配置的空白后台进程中新建。')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.file_preview_type='NONE'
    sc=bpy.context.scene
    car=Car(sc,style)
    car.build()
    from stage3_car import looks
    looks.apply(car.parts,look)
    sc['s3_look']=look
    sc['s3_lineage']=uuid.uuid4().hex
    studio.setup(sc)
    studio.viewport(sc,car.parts['roof.skin'])
    identity.initialize(sc)
    from stage3_car.export import stock_key
    sc['_s3_build_keys']=json.dumps({key:stock_key(o) for key,o in car.parts.items()},separators=(',',':'))
    snap=identity.snapshot(sc)
    sc['_s3_origin']=json.dumps(snap,ensure_ascii=False,separators=(',',':'))
    sc['_s3_sources']=json.dumps({'reference':'本地原创造型试作','accepted':False,'scale':'m','front':'-X','up':'+Z'},ensure_ascii=False)
    print('CAR',style,len(snap['parts']),snap['digest'],flush=True)
    return sc


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--style',choices=('A','B'),default='A')
    p.add_argument('--dir',type=Path,required=True)
    p.add_argument('--look',default='bay')
    p.add_argument('--views',nargs='*',default=[])
    p.add_argument('--size',type=int,default=1600)
    p.add_argument('--samples',type=int,default=16)
    p.add_argument('--open',type=Path)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    dest=a.dir.resolve()
    base=Path(__file__).resolve().parents[2]
    roots=(base/'草稿'/'第三阶段'/'Codex',base/'样板'/'第三阶段'/'汽车',base/'成品'/'第三阶段')
    if not any(r in dest.parents for r in roots) or (a.open and not any(r in a.open.resolve().parents for r in roots)):
        raise ValueError('仅支持第三阶段汽车目录、成品和本轮草稿。')
    if len(set(a.views))!=len(a.views) or any(v.removesuffix('_grey') not in studio.VIEWS for v in a.views):
        raise ValueError('仅支持登记的机位，每个机位只写一次。')
    dest.mkdir(parents=True,exist_ok=False)
    if a.open:
        if not bpy.app.background: raise ValueError('只读后台预览')
        bpy.ops.wm.open_mainfile(filepath=str(a.open.resolve()),use_scripts=False)
        sc=bpy.context.scene
        if sc.get('s3_derived'):
            meta=json.loads(sc['s3_readback_report'])
            if meta['source_kind']!='decoded_gia' or meta['in_game_verified'] is not False:
                raise ValueError('没有回读依据。')
        else:identity.index(sc)
    else:
        sc=create(a.style,a.look)
        bpy.ops.wm.save_as_mainfile(filepath=str(dest/(a.style+'.blend')),compress=True)
    record={'views':{},'width':a.size,'samples':a.samples,'readback':bool(sc.get('s3_derived'))}
    if a.open:
        record['input_sha256']=hashlib.sha256(a.open.read_bytes()).hexdigest()
        if record['readback']:record['gia_sha256']=meta['sha256']['candidate.gia']
        else:record['live_digest']=identity.snapshot(sc)['digest']
    for view in a.views:
        studio.render(sc,dest/(view+'.png'),view.removesuffix('_grey'),a.size,a.samples,view.endswith('_grey'))
        cam=sc.camera
        record['views'][view]={'matrix':[list(r) for r in cam.matrix_world],'lens':cam.data.lens,
                            'scale':cam.data.ortho_scale,'type':cam.data.type,
                            'sha256':hashlib.sha256((dest/(view+'.png')).read_bytes()).hexdigest()}
    if a.views:(dest/'机位.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__': main()
