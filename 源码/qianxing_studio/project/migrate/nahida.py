"""纳西妲 59216889c06b backend/core/scene.py 的完整旧工程校验，GPL-3.0。
兼容星构同字段。颜色校验共用工坊的 protocol.appearance_fields。
"""
import copy
import math
import re
from ...protocol.appearance_fields import validate_appearance

SCHEMA='nahidagia/1'
MAX_NODES=16000

def vec(value,default,scale=False):
    v=default if value is None else value
    if not isinstance(v,(list,tuple)) or len(v)!=3 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in v):raise ValueError('三维参数必须由三个有限数字组成')
    if scale and any(x<.001 or x>10000 for x in v):raise ValueError('缩放必须在 0.001-10000 之间')
    if any(abs(x)>1000000 for x in v):raise ValueError('位置/角度超出本工具可处理范围')
    return list(map(float,v))


def native_template(asset_id):
    if re.fullmatch(r'template:[1-9][0-9]{0,9}', asset_id):
        tid = int(asset_id[9:])
        if tid <= 0xffffffff:
            return tid
    return None


def validate_terrain(terrain):
    if not isinstance(terrain, dict) or terrain.get('cellSize') != 5:
        raise ValueError('地形格尺寸须为 5 米')
    origin = vec(terrain.get('origin'), [0, 0, 0])
    cells = terrain.get('cells')
    if not isinstance(cells, list) or len(cells) > 65536:
        raise ValueError('地形格清单无效')
    terrain['name'] = str(terrain.get('name') or '地形')[:160]
    if type(terrain.setdefault('visible', True)) is not bool:
        raise ValueError('地形可见性须为布尔值')
    seen = set()
    tile_count = 0
    for cell in cells:
        if not isinstance(cell, dict):
            raise ValueError('地形格必须为对象')
        for key in ('gx', 'gz', 'layers', 'biome'):
            v = cell.get(key)
            if type(v) is not int or not 0 <= v <= 65535:
                raise ValueError('地形格坐标，层数或材质无效')
        if any(type(cell.get(key)) is not bool for key in ('surface','water')):
            raise ValueError('地形格水面或表层标记无效')
        gx, gz = cell['gx'], cell['gz']
        cell_origin = origin
        if 'origin' in cell:
            cell_origin = cell['origin'] = vec(cell['origin'], origin)
        ox, oy, oz = cell_origin
        x, z = -(ox+(gx+.5)*5), oz+(gz+.5)*5
        if (x,oy,z) in seen:
            raise ValueError('重复的地形格坐标')
        seen.add((x,oy,z))
        tile_count += 1 if cell['water'] else cell['layers']
        cell.update(x=x, z=z, topY=oy+cell['layers']*2.5, waterY=oy+2.32)
    if tile_count > 262144:
        raise ValueError('地形层数超过预览预算')
    water = sum(c['water'] for c in cells)
    terrain.update(origin=origin, waterCount=water, landCount=len(cells)-water)


def validate(scene,catalog):
    if not isinstance(scene,dict) or scene.get('schema') not in (SCHEMA,'maplemw/1'):raise ValueError(f'请打开 NahidaGIAStudio 工程（{SCHEMA}）')
    s=copy.deepcopy(scene);s['schema']=SCHEMA;defs=s.get('definitions',{})
    if not isinstance(defs,dict) or len(defs)>300:raise ValueError('自定义资产数量超出本工具预算')
    if not isinstance(s.get('nodes'),list) or len(s['nodes'])>MAX_NODES:raise ValueError(f'本工具单工程最多 {MAX_NODES} 个对象')
    seen=set()
    def decoration(d):
        if not isinstance(d,dict):raise ValueError('装饰物必须为对象')
        if not isinstance(d.get('id'),str) or not d['id'] or len(d['id'])>100:raise ValueError('装饰物缺少唯一标识')
        a=str(d.get('assetId',''))
        if a not in catalog.by_id and native_template(a) is None:raise ValueError('未找到装饰物资产：'+a)
        d['assetId']=a;d['name']=str(d.get('name',catalog.by_id.get(a,{}).get('name',a)))[:160]
        d['position']=vec(d.get('position'),[0,0,0]);d['rotation']=vec(d.get('rotation'),[0,0,0]);d['scale']=vec(d.get('scale'),[1,1,1],True)
        d['visible']=bool(d.get('visible',True))
        if type(d.get('collision',True)) is not bool:raise ValueError('碰撞须为布尔值')
        if type(d.get('climb',False)) is not bool:raise ValueError('攀爬须为布尔值')
        validate_appearance(d, is_primitive=bool(catalog.by_id.get(a,{}).get('primitive')))

    def node(n):
        if not isinstance(n,dict):raise ValueError('物件必须为对象')
        if not isinstance(n.get('id'),str) or not n['id'] or len(n['id'])>100:raise ValueError('物件缺少唯一标识')
        a=str(n.get('assetId',''))
        if a not in catalog.by_id and a not in defs and native_template(a) is None:raise ValueError('未找到资产：'+a)
        n['assetId']=a;n['name']=str(n.get('name',catalog.by_id.get(a,{}).get('name',a)))[:160]
        n['position']=vec(n.get('position'),[0,0,0]);n['rotation']=vec(n.get('rotation'),[0,0,0]);n['scale']=vec(n.get('scale'),[1,1,1],True)
        n['visible']=bool(n.get('visible',True));n['locked']=bool(n.get('locked',False));n['layer']=str(n.get('layer','场景'))[:80]
        if type(n.get('collision',True)) is not bool:raise ValueError('碰撞须为布尔值')
        if type(n.get('climb',False)) is not bool:raise ValueError('攀爬须为布尔值')
        if n.get('modelVisible') is None:n.pop('modelVisible',None)
        elif type(n['modelVisible']) is not bool:raise ValueError('模型可见须为布尔值')
        validate_appearance(n, is_primitive=bool(catalog.by_id.get(a,{}).get('primitive')))
        if 'decorations' in n and n['decorations'] is not None:
            decs = n['decorations']
            if not isinstance(decs,list) or len(decs)>999:raise ValueError('单个实体的装饰物数量须在 0-999 之间')
            dec_ids=set()
            for d in decs:
                decoration(d)
                if d['id'] in dec_ids:raise ValueError('同一实体的装饰物标识重复')
                dec_ids.add(d['id'])
    for key,d in defs.items():
        if not isinstance(d,dict) or not isinstance(d.get('components'),list) or not 1<=len(d['components'])<=999:raise ValueError('组合物件需包含 1-999 个组件')
        if key in catalog.by_id or native_template(key):raise ValueError('自定义资产不能覆盖游戏物件')
        for c in d['components']:node(c)
    for n in s['nodes']:
        node(n)
        if n['id'] in seen:raise ValueError('场景物件标识重复')
        seen.add(n['id'])
    heights={}
    def acyclic(k,stack):
        if k in stack:raise ValueError('自定义资产出现循环引用')
        if len(stack)>8:raise ValueError('组合层级过深')
        if k in heights:return heights[k]
        if k in defs:
            h=1+max(acyclic(c['assetId'],stack+[k]) for c in defs[k]['components'])
            if h>8:raise ValueError('组合层级过深')
            heights[k]=h;return h
        return 0
    for k in defs:acyclic(k,[])
    s['name']=str(s.get('name','未命名场景'))[:120];s['definitions']=defs
    settings=s.get('settings') or {}
    if not isinstance(settings,dict):raise ValueError('工程设置无效')
    for k,default,lo,hi in [('snap',1,0,100),('rotateSnap',15,1,180)]:
        v=settings.get(k,default)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi:raise ValueError('吸附设置无效')
        settings[k]=v
    floor=settings.get('groundHeight',0)
    if isinstance(floor,bool) or not isinstance(floor,(int,float)) or not math.isfinite(floor) or abs(floor)>1000000:raise ValueError('地面高度无效')
    settings['groundHeight']=floor
    if settings.setdefault('atmosphere','studio') not in ('studio','daylight','sunset','night'):
        raise ValueError('未知的场景光照预设')
    if any(type(settings.get(key,True)) is not bool for key in ('lampGlow','grid')):
        raise ValueError('场景效果开关须为布尔值')
    if 'terrain' in s:validate_terrain(s['terrain'])
    s['settings']=settings
    return s
