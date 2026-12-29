"""以 Blender 活稿为准的分页查询。query_nodes 原样来自纳西妲 59216889c06b backend/core/scene.py，GPL-3.0。"""
from collections import defaultdict
import copy
import math
from contextlib import nullcontext
from .transaction import vec3


def vec(value,default):
    return vec3(value if value is not None else default,'范围')


class Page:
    def __init__(self,doc,obs):
        self.active_id=doc.project_uid
        self.lock=nullcontext()
        children=defaultdict(list)
        for p in doc.active_parts():
            if p.parent_uid:children[p.parent_uid].append(p.uid)
        nodes=[dict(id=p.uid,name=p.name,assetId=str(p.prefab_id or ''),position=p.location,
                    rotation=[math.degrees(a) for a in p.rotation_euler],scale=p.scale,layer=p.export_group,
                    visible=p.state=='normal' and p.model_visible and p.uid in obs and obs[p.uid].visible_get(),
                    decorations=children[p.uid],parent=p.parent_uid,kind=p.shape or p.kind,
                    selected=bool(p.uid in obs and obs[p.uid].select_get())) for p in doc.active_parts()]
        self.entries={doc.project_uid:dict(project=dict(nodes=nodes),revision=doc.revision)}

    def _require_scene(self,scene_id):
        if scene_id!=self.active_id:raise ValueError('查询目标不属于当前稿件')
        return scene_id

    def query_nodes(self, scene_id=None, query='', layer='', asset_id='', visible_only=False,
                    bounds=None, limit=50, offset=0, fields='summary'):
        with self.lock:
            key = self.active_id if scene_id is None else self._require_scene(scene_id)
            state = self.entries[key]
            project = state['project']
            q_low = str(query or '').strip().casefold()
            layer_str = str(layer or '').strip()
            asset_str = str(asset_id or '').strip()
            bmin = bmax = None
            if bounds is not None:
                if not isinstance(bounds, dict) or 'min' not in bounds or 'max' not in bounds:
                    raise ValueError('bounds 必须包含 min 和 max 三维坐标')
                bmin = vec(bounds['min'], [0, 0, 0])
                bmax = vec(bounds['max'], [0, 0, 0])
            matched = []
            for n in project['nodes']:
                if visible_only and not n.get('visible', True):
                    continue
                if layer_str and n.get('layer', '场景') != layer_str:
                    continue
                if asset_str and n.get('assetId') != asset_str:
                    continue
                if q_low and q_low not in f"{n.get('id','')} {n.get('name','')} {n.get('assetId','')} {n.get('layer','')}".casefold():
                    continue
                if bmin is not None:
                    pos = n['position']
                    if any(pos[i] < bmin[i] or pos[i] > bmax[i] for i in range(3)):
                        continue
                matched.append(n)
            lim = max(1, min(200, int(limit)))
            off = max(0, int(offset))
            page = matched[off:off + lim]
            if fields == 'full':
                out = copy.deepcopy(page)
            else:
                out = [dict(id=n['id'], name=n['name'], assetId=n['assetId'],
                            position=list(n['position']), rotation=list(n['rotation']),
                            scale=list(n['scale']), layer=n.get('layer', '场景'),
                            visible=n.get('visible', True),
                            decorationCount=len(n.get('decorations') or ())) for n in page]
            return dict(sceneId=key, revision=state['revision'], totalNodes=len(project['nodes']),
                        totalMatched=len(matched), offset=off, limit=lim, nodes=out)

def query(doc,obs,r):
    if r.get('revision',doc.revision)!=doc.revision:
        raise ValueError('稿件已变，请从第一页重新查')
    if r.get('fields','summary') not in ('summary','full'):
        raise ValueError('请选择简表或完整记录')
    b=r.get('bounds')
    if b is not None:
        if not isinstance(b,dict) or 'min' not in b or 'max' not in b or any(a>z for a,z in zip(vec3(b['min']),vec3(b['max']))):
            raise ValueError('范围需要正确的三轴最小值和最大值')
    page=Page(doc,obs)
    result=page.query_nodes(scene_id=r.get('project',r.get('sceneId')),query=r.get('query',r.get('name','')),
               layer=r.get('layer',r.get('group','')),asset_id=r.get('asset_id',r.get('assetId',r.get('template_id',''))),
               visible_only=r.get('visible_only',r.get('visibleOnly',False)),bounds=b,
               fields=r.get('fields','summary'),offset=r.get('offset',0),limit=r.get('limit',50))
    for row in result['nodes']:
        p=doc.parts[row['id']]
        row['kind']=p.shape or p.kind
        row['parent']=p.parent_uid
        row['size']=list(p.size)
        row['selected']=bool(p.uid in obs and obs[p.uid].select_get())
        if r.get('fields')=='full':row['record']=p.to_dict()
    result['project']=doc.project_uid
    result['message']=f"找到 {result['totalMatched']} 件 · 本页 {len(result['nodes'])} 件"
    return result
