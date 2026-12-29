"""离线可转模型与回读对照。内嵌已用的显示几何，绝不从网页写活稿。"""
from __future__ import annotations

import sys
from pathlib import Path
import argparse
import base64
import json
import gzip
import math
import numpy as np
from .safe import DRAFT,WORK,OUT,ROOT,serialize,write_new,digest,check_path
from .scene import model, parameters, cameras, MIN_WIDTH, max_width, THEMES, shape
from .kit import PREFAB

HERE=Path(__file__).parent


def assets(keys):
    ret={}
    for key in sorted(keys):
        for folder in (WORK/'小店'/'显示依赖',DRAFT/'素材'/'web'):
            f=folder/(str(key)+'.json')
            if f.is_file():
                data=json.loads(check_path(f,file=True).read_text('utf8'))
                if str(data['id'])!=str(key) or not data['tri'] or not data['texture']:
                    raise ValueError(f'原生件 {key} 缺少显示网格或贴图')
                from stage4_native import verify_web_asset
                verify_web_asset(data,key)
                ret[str(key)]=data
                break
        else:raise ValueError(f'原生件 {key} 未就绪')
    return ret


def measured_views(source):
    """按重开的实际机位取景。标准朝向外的移轴或倾斜不能用预设悄悄顶替。"""
    defaults=cameras(source['p']['code'])
    if source['cameras'].keys()!=defaults.keys():raise ValueError('实际机位不完整')
    views={}
    for key,(eye0,target0,angle) in defaults.items():
        cam=source['cameras'][key]
        m=np.array(cam['matrix'],dtype=float).reshape(4,4)
        scale=np.linalg.norm(m[:3,:3],axis=0)
        if (not np.isfinite(m).all() or np.min(scale)<1e-8 or any(cam['shift']) or cam['fit']!='VERTICAL' or
            cam['projection']!=('ORTHO' if key=='plan' else 'PERSP')):
            raise ValueError(key+' 相机使用移轴、特殊投影或其他取景比例。请在副本保留竖直感光面与标准投影')
        axes=m[:3,:3]/scale
        pos=m[:3,3]; direction=-axes[:,2]
        right=np.cross(direction,[0,1,0] if abs(direction[2])>.9999 else [0,0,1])
        right/=np.linalg.norm(right)
        if not np.allclose(axes[:,:2],np.stack((right,np.cross(right,direction)),axis=1),atol=2.e-5,rtol=0):
            raise ValueError(key+' 机位有横滚或剪切。本地转动页不能准确显示，请保留活稿并另存调整')
        fov=math.degrees(2*math.atan(cam['sensor_height']/(2*cam['lens'])))
        if not 5<fov<160:raise ValueError(key+' 视角超出转动页可用范围')
        dist=np.linalg.norm(np.subtract(target0,eye0))
        views[key]=[pos.tolist(),(pos+direction*dist).tolist(),fov]
        if key=='plan':
            if abs(direction[2]+1)>1.e-7 or np.linalg.norm(direction[:2])>1.e-5:
                raise ValueError('俯视机位须垂直朝下')
            views[key].append(cam['ortho_scale'])
    return views


def candidate(code,p=None,rows=None,identity=None,*,source=None):
    p=p or parameters(code)
    vals=rows or model(p)
    low,high=MIN_WIDTH,max_width(code)
    home=p['door']
    refv=model(p)
    maxi=model(dict(p,door=high if high!=home else low))
    items=[];blocked=[]
    moving=[];obstacles={}
    for i,r in vals.items():
        a=dict(r)
        if i in maxi and refv[i]['m']!=maxi[i]['m']:
            moving.append(i)
            if (set(r.get('lock',[]))&{'all','position','shape'} or
                set(r.get('altered',[]))&{'m','mesh','basis','parent'}):blocked.append(i)
            a['dm']=[round((y-x)/((high if high!=home else low)-home),8)
                     for x,y in zip(refv[i]['m'],maxi[i]['m'])]
        elif source and (i not in refv or set(r.get('altered',[]))&{'m','mesh','basis','parent'}):
            if i in {'wall.front.beam','floor.main','facade.post.L','facade.post.R'}:
                blocked.append(i)
            from .kit import geometry,tx,world
            geom=geometry(r,assets([r['a']]) if r['k']=='native' else None)[0]
            v=tx(geom,world(r))
            obstacles[i]=(v.min(0),v.max(0))
        items.append(a)
    why=[]
    if obstacles and not blocked:
        from .door import usable
        (low,high),why=usable(code,home,high if high!=home else low,refv,maxi,moving,obstacles)
        if high==low:blocked.extend(why)
    key=digest(serialize(vals))
    return dict(code=code,name=THEMES[code]['title'],parts=items,camera=measured_views(source) if source else cameras(code),p=p,
                identity=identity or dict(project_id='inlet-tea-'+code,lineage_id='study-'+key[:20],revision=1),
                digest=key,low=low,high=high,blocked=blocked,**({'limitsBy':why} if why else {}))


def publish(file, options, *, page='viewer', extra=None):
    data={'options':options,'shapes':{k:shape(k) for k in PREFAB},'mode':page,'in_game_verified':False}
    data.update(extra or {})
    ids={r['a'] for c in options for r in c['parts'] if r['k']=='native'}
    data['native']=assets(ids)
    blob=gzip.compress(serialize(data),compresslevel=6,mtime=0)
    if page not in ('viewer','compare'):raise ValueError('没有该展示入口')
    html=(HERE/(page+'.html')).read_text('utf8')
    css=(HERE/'studio.css').read_text('utf8')
    if page=='compare':css+='\n'+(HERE/'compare.css').read_text('utf8')
    for edit,text in (('__ART__',css),
                      ('__ENGINE__',(HERE/'orbit.js').read_text('utf8')),
                      ('__CONTROLS__',(HERE/('compare.js' if page=='compare' else 'controls.js')).read_text('utf8')),
                      ('__PAYLOAD__',base64.b64encode(blob).decode('ascii')),
                      ('__HASH__',digest(blob))):
        assert html.count(edit)==1,edit
        html=html.replace(edit,text)
    write_new(file,html.encode('utf8'))
    return digest(html.encode('utf8'))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args()
    print(publish(a.out,[candidate('A'),candidate('B')]))
