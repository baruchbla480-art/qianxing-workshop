"""在本地图文意见上做一次有范围的提案。只能写入批注同目录，不会应用或启动 Blender。"""
from pathlib import Path
import json,sys
from .model import *
from .start import valid_view,check_state
from .learned import matches
import base64

def propose(note,query):
    p=safe(Path(note),file=True)
    if p.name!='选件.json' or WORK/'续改' not in p.parents or not p.parent.name.startswith('批注-'):raise ValueError('只接受联动入口的批注')
    data=json.loads(p.read_bytes())
    ident=data['ident'];folder=p.parent.parent
    seal=json.loads(safe(folder/('第%d版.json'%ident['revision']),file=True).read_bytes())
    if seal['ident']!=ident or seal['sha']!=data['sha'] or digest(safe(folder/seal['path'],file=True).read_bytes())!=data['sha']:raise ValueError('工作副本已变化')
    frame=safe(p.parent/'视口.jpg',file=True).read_bytes()
    if digest(frame)!=data['frame']:raise ValueError('截图混版')
    st=data['state'];rows=check_state(st)
    valid_view(dict(data,image='data:image/jpeg;base64,'+base64.b64encode(frame).decode()),rows)
    hit=data.get('picked')
    if not hit or data['sel']!=[hit['id']]:raise ValueError('请只点明确的一根梁底')
    host=rows[hit['id']]
    face=hanging_face(recipe(st['style'],st['n']).get(hit['id'],{}))
    if not face or np.dot(face['normal'],hit['normal'])<.99999 or host.get('lock'):
        raise ValueError('需要未锁的横梁、斜撑或坡顶底面')
    ids=matches({i:measure(i) for i in IDS},query,True)
    if len(ids)!=1:raise ValueError('挂灯不唯一，保留原状')
    local=tx([hit['where']],np.linalg.inv(world(host)))[0]
    local[face['axis']]=face['side'];code=ids[0]
    key='placed.'+digest(p.read_bytes())[:12]
    proposal=copy.deepcopy(st)
    proposal['placed'][key]=dict(code=code,host=hit['id'],local=clean(local),angle=0,scale=.93/measure(code)['size'][2])
    after=check_state(proposal);guard(rows,after)
    if not np.allclose(after[key]['at'],hit['where'],atol=.0002):raise ValueError('挂点漂移')
    out=dict(ident=ident,base=digest(serialize(st)),sha=data['sha'],note=digest(p.read_bytes()),
             target=key,proposal=proposal,message='在选中底面试挂'+IDS[code][0])
    write(p.parent/'本地提案.json',out)
    return out

if __name__=='__main__':
    r=propose(sys.argv[1],sys.argv[2]);print(r['message'],r['target'])

