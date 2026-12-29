"""同一窗口换题与选回。网页只含复核后的实包件。"""
import base64, gzip, json
from pathlib import Path
import numpy as np
from stage4.kit import PREFAB, geometry, shape
from harbor.model import digest, serialize, tx, world, safe
from harbor.reuse import real_rows
from .make import display_mesh,read_shell

HERE = Path(__file__).parent


def gallery(folder):
    examples = {}
    for name in ('拱窗','加宽窗','步桥','齿轮','改齿','绞盘','拱窗对角拆分','齿轮对角拆分',
                 '斜背椅','加宽椅','站桌','斜背椅逐孔拆分','雪松舟','宽舱','卷边浴缸'):
        loc = folder/name
        doc = json.loads(safe(loc/'核验.json',file=True).read_bytes())
        if 'plates' in doc['measurements']:
            parts=json.loads(safe(loc/'输入/source.json',file=True).read_bytes())['parts']
            _,expanded,_=read_shell(loc,list(parts.values()))
            rows=display_mesh(expanded)
        else:
            rows = display_mesh(real_rows(loc))
        if digest((loc/'千星候选/candidate.gia').read_bytes()) != doc['gia'] or doc['name'] != name:
            raise ValueError('对照包混版 '+name)
        points = np.vstack([tx(geometry(r)[0],world(r)) for r in rows])
        center = (points.min(0) + points.max(0)) / 2
        data = doc['measurements']
        if 'plates' in data:
            dims=data['shell']['dimensions_mm']
            desc=f"壳宽 {dims['beam']:g} 毫米 · 含 {data['thin_pieces']} 片薄板"
        elif 'seat_mm' in data:
            desc = f"净跨 {data['span_mm']:.1f} 毫米 · 座高 {data['seat_mm']:.1f} 毫米"
        elif name == '站桌':
            desc = f"脚踏斜孔 {data['rest_degrees']:.0f}° · {data['tenons']} 榫 · {data['keys']} 销"
        elif 'teeth' in data:
            desc = f"{data['teeth']} 齿 · 轴孔 {data['through_diameter_m']*1000:.0f} 毫米 · 五辐"
        elif name == '绞盘':
            desc = f"轴孔 {data['through_diameter_m']*1000:.0f} 毫米 · 含柄高 {np.ptp(points[:,2]):.3f} 米"
        elif name == '步桥':
            desc = f"桥洞净宽 {data['clear_span_m']:.2f} 米 · 镜像转 24°"
        else:
            desc = f"窗宽 {data['width_m']:.2f} 米 · 框厚 {data['normal_thickness_mm'][0]:.0f} 毫米 · {data['openings']} 孔"
        for r in rows:
            for key in ('native_prism','solid','lock','uid'):
                r.pop(key,None)
        examples[name] = dict(parts=rows,center=center.tolist(),span=np.ptp(points,axis=0).tolist(),desc=desc,
                              source=doc['counts']['source_parts'],groups=doc['counts']['hosts'])
    payload = gzip.compress(serialize(dict(entries=examples,meta={},native={},shapes={k:shape(k) for k in PREFAB})),6,mtime=0)
    html = (HERE/'gallery.html').read_text('utf8')
    for key,value in [('VIEW',(HERE.parent/'view.js').read_text('utf8')),('SHA',digest(payload)),('DATA',base64.b64encode(payload).decode())]:
        html = html.replace('__'+key+'__',value)
    return html.encode()
