# 取自纳西妲 59216889c06b backend/core/（GPL-3.0），保留离线流程。工坊使用 Blender 的 Z 向上坐标。
import math
import re
import uuid
from ..assets.catalog import PRIMITIVES
from ..protocol import primitive_local_scale_from_size_blender
from .parameters import PRESETS
from ..protocol.math3d import native_to_blender_pos, native_to_blender_rot_rad, native_to_blender_scale

def uid(prefix='n'):return prefix+'_'+uuid.uuid4().hex[:12]

def node(asset,name,position=(0,0,0),scale=(1,1,1),rotation=(0,0,0),color=None,layer='场景'):
    n=dict(id=uid(),assetId=str(asset),name=name,position=list(position),scale=list(scale),rotation=list(rotation),visible=True,locked=False,layer=layer)
    if color:n['color']=color
    return n


def recipe(idea,kind):
    """仅按用户在已有配方中明确选定的编号加载，不解释描述文字。"""
    if not isinstance(kind,str) or kind not in PRESETS:raise ValueError('请选择已登记的配方编号')
    cs=[];wood='#805c40';stone='#a5aa9e';dark='#4f5d52';cloth='#b55b43'
    def box(name,p,s,color=wood,r=(0,0,0)):cs.append(node('10009001',name,p,s,r,color))
    def cylinder(name,p,s,color=stone,r=(0,0,0)):cs.append(node('10009008',name,p,s,r,color))
    if kind=='bridge':
        for i in range(16):box(f'桥面木板 {i+1}',(0,.4,-5.625+i*.75),(4,.22,.69))
        for x in (-1.85,1.85):
            for z in (-5.5,-3.3,-1.1,1.1,3.3,5.5):box('桥栏立柱',(x,1.0,z),(.16,1.5,.16),dark)
            box('扶手',(x,1.7,0),(.2,.18,11.5),dark)
        name='溪上木桥';description='16 块桥板和两侧护栏，沿 Z 轴跨越。'
    elif kind=='arch':
        for x in (-2.6,2.6):
            box('柱基',(x,.3,0),(1.4,.6,1.4),stone);box('立柱',(x,2.6,0),(.72,4.2,.72),dark)
            box('柱帽',(x,4.8,0),(1.05,.3,1.05),wood)
        box('横梁',(0,5.0,0),(7,.45,1),wood)
        box('上檐左',(-1.6,5.6,0),(3.6,.3,1.5),cloth,(0,0,9));box('上檐右',(1.6,5.6,0),(3.6,.3,1.5),cloth,(0,0,-9))
        box('牌匾',(0,4.4,-.55),(1.7,.8,.15),wood)
        name='山林迎客门';description='双柱，飞檐和牌匾组成的入口。'
    elif kind=='well':
        for i in range(12):
            a=math.tau*i/12;cylinder('井壁石段',(math.cos(a)*1.1,.55,math.sin(a)*1.1),(.55,1.1,.55))
        for x in (-1.6,1.6):box('支架',(x,1.7,0),(.25,3.4,.25))
        box('横梁',(0,3.25,0),(3.6,.25,.3));cylinder('卷轴',(0,2.7,0),(.24,3.2,.24),wood,(0,0,90))
        box('井水',(0,.2,0),(1.5,.1,1.5),'#579f9d');name='林间水井';description='石砌井圈，木支架和卷轴。'
    elif kind=='tower':
        for x in (-2,2):
            for z in (-2,2):box('塔脚',(x,3.5,z),(.45,7,.45),dark)
        box('观景平台',(0,6.5,0),(5,.4,5))
        for x in (-2.3,2.3):box('护栏',(x,7.25,0),(.2,1,5),dark)
        for z in (-2.3,2.3):box('护栏',(0,7.25,z),(5,1,.2),dark)
        for i in range(12):box('梯阶',(0,.3+i*.5,2.9-i*.06),(1.3,.16,.38))
        cs.append(node('10009009','尖顶',(0,9,0),(6,2.6,6),color=cloth))
        name='木质瞭望塔';description='四根塔脚，平台，梯阶和锥形顶。'
    else:
        for x in (-1.8,1.8):
            for z in (-1,1):box('棚柱',(x,1.5,z),(.16,3,.16),dark)
        box('货台',(0,1,0),(3.6,.3,1.8));box('布棚左',(-1,3.2,0),(2.3,.12,2.8),cloth,(0,0,12));box('布棚右',(1,3.2,0),(2.3,.12,2.8),cloth,(0,0,-12))
        for x in (-1,0,1):box('陈列箱',(x,1.45,0),(.7,.6,.7),wood)
        name='林间集市摊位';description='布篷，货台与陈列箱。'
    return dict(id='custom_'+uid('asset'),name=name,description=description,components=cs,origin='offline',prompt=idea)

FEATURE_WORDS={
    'bridge':('桥','bridge','qiao_'),
    'arch':('拱门','门楼','牌坊','鸟居','入口','山门','arch','paifang'),
    'well':('水井','井','well'),
    'tower':('瞭望塔','塔楼','木塔','tower'),
    'stall':('摊位','摊棚','棚','集市','货摊','stall','lowshop'),
    'road':('石路','道路','步道','石径','road'),
    'water':('水体','水面','溪流','河流','waterobject'),
}
FEATURE_IDS={
    'bridge':('20002204','20001522','20002195','20002628'),
    'arch':('20002217','20002400'),
    'well':('20002112','20002007'),
    'tower':(),
    'stall':('20001125','20001809','20002428','20002520'),
    'road':('20001073','20001052','20001053'),
    'water':('10005106','10005107','10005108'),
}
PRIMITIVE_IDS={str(i) for i in range(10009001,10009012)}

def is_native_model(asset):
    """Check the resolved template too: aliases must not bypass the policy."""
    return bool(asset and asset.get('exportable') and asset.get('templateId')
                and not asset.get('primitive') and str(asset['templateId']) not in PRIMITIVE_IDS)

def native_candidates(kind,catalog):
    eligible=[a for a in catalog.assets if is_native_model(a)]
    preferred=[a for ident in FEATURE_IDS.get(kind,()) for a in eligible if a['id']==ident]
    words=FEATURE_WORDS.get(kind,())
    other=[a for a in eligible if a not in preferred and any(w.casefold() in (a['name']+' '+a.get('internalName','')).casefold() for w in words)]
    return preferred+other

def feature_kind(idea):
    text=str(idea).casefold()
    return next((k for k,words in FEATURE_WORDS.items() if any(w.casefold() in text for w in words)),None)

def native_matches(idea,catalog,limit=12):
    """Return actual catalog entries, never inferred IDs or primitive stand-ins."""
    text=str(idea).strip().casefold()
    exact=[a for a in catalog.assets if is_native_model(a) and (a['id']==text or a['name'].casefold()==text or a.get('internalName','').casefold()==text)]
    if exact:return exact[:limit]
    # A role mentioned in the background is not the requested object. Nor is
    # an ordinary bridge a match for a new spiral/mechanical sculptural shape.
    # Require unusual shape constraints to exist in the actual catalog text.
    constraints=re.findall(r'独特|自定义|螺旋|旋转|机械|巨龙|鲸鱼|星形|雕塑|(?:双|三|四|五|六|七|八|九|十|\d+)(?:层|头|翼)',text)
    eligible=[a for a in catalog.assets if is_native_model(a)]
    if constraints:
        def supports(a):
            metadata=(a['name']+' '+a.get('internalName','')+' '+' '.join(x['name'] for x in a.get('aliases',[]))).casefold()
            return all(term in metadata for term in constraints)
        eligible=[a for a in eligible if supports(a)]
        if not eligible:return []
    kind=feature_kind(text)
    if kind:
        rows=[a for a in native_candidates(kind,catalog) if a in eligible]
        for material in ('木质','石质','金属'):
            if material in text:rows=[a for a in rows if material in a['name']]
        return rows[:limit]
    names=[a for a in eligible if len(a['name'])>=2 and a['name'].casefold() in text]
    names.sort(key=lambda a:-len(a['name']))
    if names:return names[:limit]
    return [catalog.by_id[a['id']] for a in catalog.search(str(idea),ready=True,limit=limit) if catalog.by_id[a['id']] in eligible]

def custom_recipe(idea,components):
    from copy import deepcopy
    if not isinstance(components,list) or not 1<=len(components)<=160:
        raise ValueError('自定义配方需要 1 至 160 个基元组件')
    primitives={str(key) for key in PRIMITIVES}|{shape for _,shape in PRIMITIVES.values()}
    ids=set()
    copied=deepcopy(components)
    for index,row in enumerate(copied,1):
        if not isinstance(row,dict) or str(row.get('assetId')) not in primitives:
            raise ValueError(f'第 {index} 件请指定千星基元的 assetId')
        name=row.setdefault('id',uid())
        if type(name)!=str or not name.strip() or name in ids:
            raise ValueError(f'第 {index} 件需要不重复的编号')
        ids.add(name)
        if row.keys()&{'decorations','parent','kind','template_id'}:
            raise ValueError('请将配方中的基元直接放在 components 数组中')
        for key in ('position','rotation','scale','size'):
            if key not in row:continue
            nums=row[key]
            if not isinstance(nums,list) or len(nums)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in nums):
                raise ValueError(f'第 {index} 件的 {key} 需要三个有限数值')
            if key=='scale' and min(map(abs,nums))<1.e-7:raise ValueError(f'第 {index} 件不能使用零缩放')
        if 'size' in row:
            if 'scale' in row:raise ValueError(f'第 {index} 件只能指定尺寸或倍率之一')
            shape=str(row['assetId'])
            if shape.isdecimal():shape=PRIMITIVES[int(shape)][1]
            row['scale']=list(primitive_local_scale_from_size_blender(shape,row.pop('size')))
    return dict(id='custom_'+uid('asset'),name=idea[:120],origin='custom',prompt=idea,components=copied,
                description=f'自定义组合，共 {len(copied)} 件。Blender 世界坐标，Z 向上。')


def asset_recipe(idea,catalog,allow_primitives,*,preset=None,components=None):
    if not isinstance(allow_primitives,bool):raise ValueError('基元补充开关必须为布尔值')
    if not isinstance(idea,str) or not idea.strip():raise ValueError('先描述需要的资产')
    idea=idea.strip()[:6000]
    if preset is None and components is None:
        matches=native_matches(idea,catalog)
        if matches:
            a=matches[0]
            return dict(id=a['id'],name=a['name'],templateId=a['templateId'],origin='native',nativeModel=True,
                        description='使用目录中的完整原生模型与材质')
        raise ValueError('未找到匹配的完整原生资产。需要 AI 按描述编写 components 自定义配方，允许基元后提交，或由你明确选择已有配方。')
    if not allow_primitives:raise ValueError('使用组合配方前请先明确允许基元')
    if components is not None:
        if preset is not None:raise ValueError('已有配方与自定义组件请选择一种')
        return custom_recipe(idea,components)
    result=recipe(idea,preset)
    for row in result['components']:
        row['position']=list(native_to_blender_pos(row['position']))
        row['scale']=list(native_to_blender_scale(row['scale']))
        row['rotation']=[math.degrees(v) for v in native_to_blender_rot_rad(row['rotation'])]
    result['description']=result['description'].replace('沿 Z 轴','沿 Y 轴')
    result.update(origin='preset',preset=preset)
    return result
