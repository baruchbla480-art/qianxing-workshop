"""把实际求值后的候选网格和压顶位移写进单个离线网页。网页无回写权限。"""
import argparse
import base64
import gzip
import json
from pathlib import Path
import sys
import bpy
import numpy as np

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage3_car import identity
from stage3_car.model import KEY


def page(template,data):
    folder=Path(__file__).parent
    html=(folder/template).read_text(encoding='utf8')
    shader=(folder/'shaders.js').read_text(encoding='utf8')
    if html.count('/*__STUDIO__*/')!=1 or html.count('/*__CAR_DATA__*/')!=1:
        raise ValueError('网页模板不完整。')
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('</','<\\/')
    return html.replace('/*__STUDIO__*/',shader).replace('/*__CAR_DATA__*/',payload)


def surface(o,graph):
    item=o.evaluated_get(graph)
    mesh=item.to_mesh()
    try:
        mesh.calc_loop_triangles()
        vx=np.empty((len(mesh.vertices),3),dtype=np.float32)
        ni=np.empty((len(mesh.loops),3),dtype=np.float32)
        iv=np.empty(len(mesh.loops),dtype=np.int32)
        loop=np.empty(len(mesh.loop_triangles)*3,dtype=np.int32)
        mesh.vertices.foreach_get('co',vx.ravel())
        mesh.corner_normals.foreach_get('vector',ni.ravel())
        mesh.loops.foreach_get('vertex_index',iv)
        mesh.loop_triangles.foreach_get('loops',loop)
        w=np.array(item.matrix_world,dtype=np.float32)
        pos=(vx@w[:3,:3].T)+w[:3,3]
        return pos,ni@np.linalg.inv(w[:3,:3]),iv,loop
    finally:
        item.to_mesh_clear()


def pack(path):
    bpy.ops.wm.open_mainfile(filepath=str(path.resolve()),use_scripts=False)
    sc=bpy.context.scene
    parts=identity.index(sc)
    g=bpy.context.evaluated_depsgraph_get()
    raw=bytearray()
    rows=[]
    mx=sc['s3_max_cm']
    links={o:o.data.shape_keys.key_blocks[KEY] for o in parts.values() if o.get('s3_motion')}
    if any(abs(k.value)>1.e-5 for k in links.values()):
        raise ValueError('交互预览要从未下压的展示副本生成，不从活稿推回基准。')
    # 窗柱切角随形态变化重新布线。网页保留内外壁和包边，仅在内存中关闭这六处小倒角。
    for o in links:
        if o.type=='MESH' and o.get('s3_owner')=='post':
            for mod in o.modifiers:
                if mod.type in ('BEVEL','WEIGHTED_NORMAL'): mod.show_viewport=False
    bpy.context.view_layer.update()
    rest={o:surface(o,g) for o in parts.values()}
    for k in links.values(): k.value=mx/18.
    bpy.context.view_layer.update()
    for k,o in parts.items():
        v,n,iv,loop=rest.pop(o)
        if o in links:
            vv,nn,ivv,_=surface(o,g)
            if vv.shape!=v.shape:
                raise ValueError('压顶后拓扑不稳定，停止生成 '+k)
            if not np.array_equal(ivv,iv):
                if o.type!='CURVE': raise ValueError('面角编号已变化 '+k)
                nn=n
            dv=vv-v
        else:
            dv=np.zeros_like(v)
            nn=n
        # 每个面角用原法线，避免抹平铬边、格栅与轮眉，位置分辨率为 0.1 毫米。
        data=np.column_stack((v[iv]*10000,n*30000,dv[iv]*90000,nn*30000))
        if np.max(abs(data))>32766: raise ValueError('超出试改量化范围 '+k)
        encoded=np.rint(data[loop]).astype('<i2')
        m=o.active_material
        p=next(node for node in m.node_tree.nodes if node.type=='BSDF_PRINCIPLED')
        rows.append([o['s3_part'],o['s3_label'],o.get('s3_motion',''),len(loop),list(p.inputs['Base Color'].default_value)[:3],
                     p.inputs['Metallic'].default_value,p.inputs['Roughness'].default_value,
                     p.inputs['Emission Strength'].default_value,o.get('s3_finish',''),p.inputs['Coat Weight'].default_value])
        raw.extend(encoded.tobytes())
    for key in links.values(): key.value=0.
    spec=json.loads(sc['s3_spec'])
    ref=parts[sc['s3_active']+':roof.skin']
    pts=[list(p.co) for p in ref.data.vertices]
    x,y,z=max((p for p in pts if abs(p[1])<.001),key=lambda p:p[0])
    return dict(model=sc['s3_variant'],limit=mx,parts=rows,axles=spec['axles'],track=spec['track'],handle=[x,y,z],
                blob=base64.b64encode(gzip.compress(raw,compresslevel=3,mtime=0)).decode('ascii'))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('blends',nargs='+',type=Path)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or a.out.exists() or a.out.suffix!='.html':
        raise ValueError('只允许在隔离后台创建新网页')
    data=[pack(path) for path in a.blends]
    with a.out.open('x',encoding='utf-8') as fp:
        fp.write(page('viewer.html',data))
    print('PREVIEW',a.out,a.out.stat().st_size,[(d['model'],len(d['parts'])) for d in data])

if __name__=='__main__': main()
