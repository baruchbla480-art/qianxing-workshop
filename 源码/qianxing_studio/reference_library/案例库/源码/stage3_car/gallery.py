"""将核准的同角度呈现和当前 GIA 一一配对。原始图按字节复制，不做修图。"""
from __future__ import annotations
from pathlib import Path
from hashlib import sha256
import argparse
import json
from uuid import uuid4
import shutil
import sys
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'源码'))
from stage3_fallback.convert import verify_package,read_json

DRAFT=ROOT/'草稿'/'第三阶段'/'Codex'
GALLERY=ROOT/'成品'/'第三阶段'
REQUESTS=ROOT/'样板'/'第三阶段'/'汽车'/'转换请求'
PACKAGES=GALLERY/'千星候选'
GROUPS={'原高':('原高',0,'balanced'),'压顶':('后沿压低8厘米',8,'balanced'),
        '原高回读':('原高',0,'balanced'),'压顶回读':('后沿压低8厘米',8,'balanced'),
        '省件回读':('原高省件',0,'light')}
VIEWS={'front','side','rear','roof','window','wheel','front_grey','side_grey','rear_grey','roof_grey'}


def check(ok,msg):
    if not ok:raise ValueError(msg)


def publish(images,target):
    images=images.resolve();target=target.resolve()
    check(DRAFT in images.parents and (DRAFT in target.parents or target==GALLERY),'只接受本轮图页和本地输出。')
    name=target/'同角度对照.html'
    out=target/'对照图'
    check(not name.exists() and not out.exists(),'已有对照，不自动覆盖。')
    stats={};angles={};evidence={};files={}
    for folder,(kind,drop,precision) in GROUPS.items():
        meta=read_json(images/folder/'机位.json')
        req=REQUESTS/kind/'request.json'
        package=PACKAGES/kind
        request=read_json(req)
        source=read_json(req.with_name('source.json'))
        check(meta['readback']==folder.endswith('回读') and set(meta['views'])==VIEWS,'图组不完整 '+folder)
        check(source['drop_cm']==drop and request['lod']==precision and source['source_parts']==267,'源稿不符 '+folder)
        if kind not in stats:
            report=verify_package(req,package)
            status=read_json(package/'result.json')
            check(status['request_sha256']==source['request_sha256'],'请求身份不符')
            check(report['ok'] and report['in_game_verified'] is False,'未获离线核验')
            stats[kind]=dict(counts=status['counts'],hash=status['sha256']['candidate.gia'],
                             source=request['live_digest'],revision=request['revision'])
        if meta['readback']:
            check(meta['gia_sha256']==stats[kind]['hash'],'配错了千星候选 '+folder)
        else:
            check(meta['live_digest']==stats[kind]['source'],'展示车稿不是转换来源 '+folder)
        for view,cam in meta['views'].items():
            s={k:v for k,v in cam.items() if k!='sha256'}
            check(angles.setdefault(view,s)==s,'机位不同 '+folder+' '+view)
            p=images/folder/(view+'.png')
            check(p.resolve()==p and sha256(p.read_bytes()).hexdigest()==cam['sha256'],'图片有变 '+str(p))
            with Image.open(p) as im:
                check(im.size==(1920,1080) and im.mode=='RGB','尺寸或模式不符 '+str(p))
                check(max(b-a for a,b in im.getextrema())>40,'画面为空 '+str(p))
            files[folder,view]=p
        evidence[folder]=meta
    check(stats['原高']['source']==stats['原高省件']['source'],'精度对照来自不同的源稿')
    check(len(read_json(REQUESTS/'后沿压低8厘米'/'source.json')['changes']['unchanged'])==234,'改稿部位变化，请重新确认对照说明。')
    def total(k):return format(stats[k]['counts']['pieces'],',')
    data={'base':total('原高'),'lower':total('后沿压低8厘米'),'light':total('原高省件'),
          'hosts':stats['原高']['counts']['hosts']}
    check(data['hosts']==stats['后沿压低8厘米']['counts']['hosts'],'两包宿主数不同')
    template=Path(__file__).with_name('compare.html').read_text('utf8')
    token='/*__FACTS__*/{}'
    check(template.count(token)==1,'没有件数位置')
    rendered=template.replace(token,json.dumps(data,ensure_ascii=False))
    target.mkdir(parents=True,exist_ok=True)
    staging=target/('.compare-'+uuid4().hex)
    staging.mkdir()
    for (folder,view),p in files.items():
        output=staging/folder/p.name
        output.parent.mkdir(exist_ok=True)
        shutil.copyfile(p,output)
        check(sha256(output.read_bytes()).hexdigest()==evidence[folder]['views'][view]['sha256'],'图片复制核验失败')
    staging.rename(out)
    with name.open('x',encoding='utf8') as outfp:outfp.write(rendered)
    proof=images/('同角度核验-'+uuid4().hex[:8]+'.json')
    with proof.open('x',encoding='utf8') as fp:
        json.dump({'angles':angles,'groups':evidence,'packages':stats,'in_game_verified':False},fp,ensure_ascii=False,indent=2)
    print(name, len(files),'images',data,proof)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--images',type=Path,default=DRAFT/'图页')
    parser.add_argument('--target',type=Path,default=GALLERY)
    args=parser.parse_args()
    publish(args.images,args.target)
