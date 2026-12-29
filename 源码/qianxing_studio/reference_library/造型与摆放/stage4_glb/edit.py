"""改变局改副本上选区中的一个像素，写入全新草稿并从文件反读，不覆盖输入。"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
from uuid import uuid4

sys.dont_write_bytecode = True
if __package__ in ('',None):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import numpy as np
from stage4_convert import verify_package
from stage4_glb.source import (patch_texture,read_old,stamp,require,digest,surfaces,
                                PATCH,TRIAL,LOG)
from stage4.safe import write_new
from stage4_glb.pipeline import local_path,SET,generate
from stage4_glb.inspect_gia import compare_pixels,decode,space
from stage4_glb.gallery import png,photo,SHOTS


def edit_one(source,x,y,hex_color):
    require(re.fullmatch(r'#?[0-9A-Fa-f]{6}',hex_color),'颜色格式用六位十六进制 RGB')
    color = np.array(list(bytes.fromhex(hex_color.lstrip('#'))),'u1').reshape(1,1,3)
    a,b,c,d = PATCH
    require(a<=x<c and b<=y<d,'此入口只改朱印选区，横纵坐标分别为 9 到 19')
    original = local_path(source,file=True)
    require(original.suffix.lower()=='.glb','必须选中独立 GLB')
    blob = original.read_bytes()
    basis,budget = read_old()
    ref = surfaces(stamp(basis))
    actual = surfaces(blob)
    require(len(actual)==len(ref),'原图元表不一致')
    preserve = np.ones((64,64),bool)
    preserve[b:d,a:c]=False
    for i,(s,t) in enumerate(zip(actual,ref)):
        require(all(np.array_equal(getattr(s,k),getattr(t,k)) for k in ('v','f','uv','world')),
                '局部试改入口只处理同一整灯的徽记，不重写已变动的模型')
        require((s.rgb.shape==t.rgb.shape and np.array_equal(s.rgb[preserve],t.rgb[preserve]))
                if i==24 else np.array_equal(s.rgb,t.rgb),'选区外已有其他修改，请保留另案核实')
    new = patch_texture(blob,0,24,(x,y),color)
    edited = surfaces(new)
    changed = np.argwhere((edited[24].rgb!=actual[24].rgb).any(-1))
    require(changed.tolist()==[[y,x]] and np.array_equal(edited[24].rgb[y,x],color[0,0]),
            '所选颜色无变化或涉及选区外像素')
    folder = local_path(LOG/('续改-'+uuid4().hex[:10]),new=True)
    write_new(folder/'改后.glb',new)
    write_new(folder/'来源.json',{'prior_sha256':digest(blob),'after_sha256':digest(new),
                                 'uv0_texel_xy':[x,y],'rgb':color[0,0].tolist(),'in_game_verified':False})
    target = folder/'逐像素'
    print('续改副本',folder,flush=True)
    status = generate(target,new,'exact',True,1,budget)
    out = target/'结果'
    require(verify_package(target/'请求/request.json',out)['ok'],'独立回读失败')
    scene,proof = decode(out/'candidate.gia')
    proof['pixels'] = compare_pixels(edited,scene)
    proof['space'] = space(scene)
    require(proof['pixels']['matched']==4096 and proof['pixels']['dense_mismatches']==0 and
            proof['space']['clear_handle_rays_of_99']==99,'实物纹理或提手孔不一致')
    require(original.read_bytes()==blob,'原输入发生变化，暂停后续工作')
    proof['in_game_verified'] = False
    write_new(folder/'读回.json',proof)
    write_new(folder/'改后小印.png',png(photo(scene,SHOTS[5])))
    print(status['counts']['decorations'],'件，1 组合，原图和上一版均保留。仅离线验证。')
    return folder


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=TRIAL/SET/'工作稿/局改副本.glb')
    parser.add_argument('--x',type=int,default=13)
    parser.add_argument('--y',type=int,default=13)
    parser.add_argument('--color',default='177E73',help='六位 sRGB 颜色，默认把青色点改为深青色')
    opts = parser.parse_args()
    edit_one(opts.source,opts.x,opts.y,opts.color)
