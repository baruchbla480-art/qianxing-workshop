# SPDX-License-Identifier: GPL-3.0-only
"""星构 0.4.0，Crazyfourrrrrrrrrrr/XingGou，5e05593e1c392c2a65885317111a1fa8425f7854。
2026-12-28 修改。仅摘取 core/scene.py 的节点校验、core/generator.py 的离线原生场景计算。
排除服务器、联网提供方和写入工程的代码。对应授权见 licenses/XingGou.txt。
"""
import copy, hashlib, math, random, re, uuid

SCHEMA='starscene/1'
def uid(prefix='n'):return prefix+'_'+uuid.uuid4().hex[:12]
def empty(name='未命名场景'):
    return dict(schema=SCHEMA,name=name,nodes=[],definitions={},settings=dict(snap=1,rotateSnap=15),design=None)

def vec(value,default,scale=False):
    v=default if value is None else value
    if not isinstance(v,(list,tuple)) or len(v)!=3 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in v):raise ValueError('三维参数必须由三个有限数字组成')
    if scale and any(x<.001 or x>10000 for x in v):raise ValueError('缩放必须在 0.001–10000 之间')
    if any(abs(x)>1000000 for x in v):raise ValueError('位置/角度超出本工具可处理范围')
    return list(map(float,v))

def validate(scene,catalog):
    if not isinstance(scene,dict) or scene.get('schema')!=SCHEMA:raise ValueError('请打开 XingGou 星构工具箱工程（兼容 starscene/1）')
    s=copy.deepcopy(scene);defs=s.get('definitions',{})
    if not isinstance(defs,dict) or len(defs)>300:raise ValueError('自定义资产数量超出本工具预算')
    if not isinstance(s.get('nodes'),list) or len(s['nodes'])>5000:raise ValueError('本工具单工程最多 5000 个对象')
    seen=set()
    def node(n):
        if not isinstance(n,dict):raise ValueError('物件必须为对象')
        if not isinstance(n.get('id'),str) or not n['id'] or len(n['id'])>100:raise ValueError('物件缺少唯一标识')
        a=str(n.get('assetId',''))
        if a not in catalog.by_id and a not in defs:raise ValueError('未找到资产：'+a)
        n['assetId']=a;n['name']=str(n.get('name',catalog.by_id.get(a,{}).get('name',a)))[:160]
        n['position']=vec(n.get('position'),[0,0,0]);n['rotation']=vec(n.get('rotation'),[0,0,0]);n['scale']=vec(n.get('scale'),[1,1,1],True)
        n['visible']=bool(n.get('visible',True));n['locked']=bool(n.get('locked',False));n['layer']=str(n.get('layer','场景'))[:80]
        if n.get('color') and not re.fullmatch(r'#[0-9a-fA-F]{6}',n['color']):raise ValueError('颜色须为 #RRGGBB')
        if n.get('color') and a in catalog.by_id and not catalog.by_id[a].get('primitive'):raise ValueError('本工具仅支持原生基元调色，请保留原生模型材质')
    for key,d in defs.items():
        if not isinstance(d,dict) or not isinstance(d.get('components'),list) or not 1<=len(d['components'])<=999:raise ValueError('组合物件需包含 1–999 个组件')
        if key in catalog.by_id:raise ValueError('自定义资产不能覆盖游戏物件')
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
    s['settings']=settings
    return s

def node(asset,name,position=(0,0,0),scale=(1,1,1),rotation=(0,0,0),color=None,layer='场景'):
    n=dict(id=uid(),assetId=str(asset),name=name,position=list(position),scale=list(scale),rotation=list(rotation),visible=True,locked=False,layer=layer)
    if color:n['color']=color
    return n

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

def bounded_plan(plan):
    if not isinstance(plan,dict):raise ValueError('设计草案必须是 JSON 对象')
    p=copy.deepcopy(plan)
    def number(k,default,lo,hi):
        value=p.get(k,default)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('草案参数无效：'+k)
        p[k]=int(max(lo,min(hi,value)))
    for args in [('width',64,24,200),('depth',64,24,200),('buildings',4,0,30),('trees',20,0,160),('rocks',8,0,80),('seed',42,0,2147483647)]:number(*args)
    p['theme']=str(p.get('theme','village'))[:40];p['title']=str(p.get('title','林溪营地'))[:80];p['summary']=str(p.get('summary',''))[:1200]
    kinds=p.get('nativeFeatures',p.get('customAssets',[]))
    if not isinstance(kinds,list):raise ValueError('草案 nativeFeatures 必须为列表')
    p.pop('customAssets',None)
    p['water']=bool(p.get('water',False));p['nativeFeatures']=list(dict.fromkeys(k for k in kinds if k in ('bridge','arch','well','tower','stall')))[:8]
    p['assetPolicy']='native-only'
    zones=p.get('zones',[])
    p['zones']=[dict(name=str(z.get('name','区域'))[:80],purpose=str(z.get('purpose',''))[:200]) for z in zones[:8] if isinstance(z,dict)] if isinstance(zones,list) else []
    return p

def offline_plan(idea):
    idea=str(idea).strip()
    if not idea:raise ValueError('先写下你的场景想法')
    theme='ruins' if any(x in idea for x in ('遗迹','废墟','神殿')) else 'camp' if '帐篷' in idea or '营地' in idea and not any(x in idea for x in ('木屋','房屋','村')) else 'market' if any(x in idea for x in ('集市','城镇','市集')) else 'village'
    size=96 if any(x in idea for x in ('大型','辽阔','大场景')) else 48 if any(x in idea for x in ('小型','小巧','迷你')) else 64
    water=any(x in idea for x in ('河','溪','水','桥','湖'))
    houses=re.search(r'(\d+)\s*(?:栋|座|间|个)\s*(?:木质|石质|木|石)?(?:房屋|房|屋|建筑|帐篷)',idea)
    kinds=[k for k,terms in {'arch':['门','拱'],'well':['井'],'tower':['塔'],'stall':['摊','集市']}.items() if any(t in idea for t in terms)]
    if water:kinds.insert(0,'bridge')
    if not kinds:kinds=['arch']
    title={'ruins':'林荫旧迹','camp':'林溪营地','market':'山间集市','village':'溪畔小聚'}[theme]
    return bounded_plan(dict(title=title,theme=theme,summary='沿原生石路组织建筑，两侧保留植被缓冲；'+('优先使用原生水体和桥梁连接两岸，水体效果需在游戏中核对。' if water else '原生入口与中心节点建立游览动线。'),width=size,depth=size,buildings=int(houses.group(1)) if houses else (6 if theme=='market' else 4),trees=28 if '森林' in idea or '密林' in idea else 18,rocks=8,water=water,seed=int(hashlib.sha256(idea.encode()).hexdigest()[:7],16),zones=[dict(name='入口',purpose='从现有完整门楼中选用，保留原生模型'),dict(name='生活区' if theme!='ruins' else '遗迹区',purpose='原生建筑沿步道错落分布'),dict(name='自然缓冲',purpose='树木与岩石避让主路和建筑')],nativeFeatures=kinds,prompt=idea,mode='offline'))

def offline_scene(plan,catalog):
    p=bounded_plan(plan);rng=random.Random(p['seed']);s=empty(p['title']);s['design']=p
    w,d=p['width'],p['depth'];ns=s['nodes'];occupied=[];notes=[]
    native=[a for a in catalog.assets if is_native_model(a)]
    # The existing native terrain is the floor. A box is not a substitute for
    # an unbound terrain tile, and an absent model is never a whitebox fallback.
    s['settings']['groundHeight']=0
    houses=[a for a in native if ('帐篷' in a['name'] if p['theme']=='camp' else '石质' in a['name'] and ('房屋' in a['name'] or '遗迹' in a['name']) if p['theme']=='ruins' else a['name']=='木质房屋') and 4<max(a['dimensions'][::2])<16]
    if p['theme'] in ('village','market'):
        preferred=[a for a in houses if a['id'] in ('20002061','20002062','20002064','20002078','20002218','20002219')]
        if preferred:houses=preferred
    trees=[a for a in native if a['name']=='乔木' and 5<a['dimensions'][1]<13 and max(a['dimensions'][::2])<12 and any(k in a['internalName'] for k in ('SongShu','Fs_','QiaoMu','Arbor'))]
    rocks=[a for a in native if a['name'] in ('岩石','石块') and 1<max(a['dimensions'])<7]
    preferred=[a for a in rocks if any(k in a['internalName'] for k in ('Rock_A_','Rock_Full_','Rock_Quarry'))]
    if preferred:rocks=preferred
    if not trees:trees=[a for a in native if '植被' in a['tags']][:10]
    if p['buildings'] and not houses:notes.append('缺少符合主题的原生房屋：保留建筑区域，未用基元替代。')
    if p['trees'] and not trees:notes.append('缺少原生树木：未放置白模树。')
    if p['rocks'] and not rocks:notes.append('缺少原生岩石：未放置白模岩石。')
    def place_native(a,name,x,z,target,angle,layer):
        k=target/max(.1,max(a['dimensions'][::2]));ns.append(node(a['id'],name,(x,0,z),(k,k,k),(0,angle,0),layer=layer));return target*.58
    count=p['buildings'];rows=max(1,math.ceil(count/2));spacing=min(14,(d-16)/rows)
    for i in range(count):
        x=(-1 if i%2==0 else 1)*(w*.24);z=(i//2-(rows-1)/2)*spacing
        if p['water'] and abs(z)<10:z+=11 if z>=0 else -11
        target=min(9,w*.19,spacing*.77)
        if houses:
            a=rng.choice(houses);r=place_native(a,f'{a["name"]} {i+1}',x,z,target,90 if x<0 else -90,'建筑')
        else:continue
        occupied.append((x,z,r))
    for i in range(p['trees']):
        for attempt in range(150):
            x=rng.uniform(-w*.46,w*.46);z=rng.uniform(-d*.46,d*.46)
            if abs(x)<6 or p['water'] and abs(z)<6 or any(math.hypot(x-a,z-b)<r+2 for a,b,r in occupied):continue
            break
        else:continue
        if trees:place_native(rng.choice(trees),f'林木 {i+1}',x,z,rng.uniform(3.7,6.0),rng.uniform(0,360),'自然')
        else:continue
        occupied.append((x,z,1.7))
    for i in range(p['rocks']):
        x=rng.choice((-1,1))*rng.uniform(w*.35,w*.46);z=rng.uniform(-d*.44,d*.44)
        if rocks:place_native(rng.choice(rocks),f'岩石 {i+1}',x,z,rng.uniform(1.3,2.7),rng.uniform(0,360),'自然')
    features=p['nativeFeatures'];bridge_half=0
    for i,kind in enumerate(features):
        choices=native_candidates(kind,catalog)
        if not choices:notes.append(f'缺少可导出的原生{dict(bridge="桥梁",arch="门楼",well="水井",tower="塔楼",stall="摊位")[kind]}：已保留需求，未自动拼搭。');continue
        a=choices[0];pos=(0,0,d*.42) if kind=='arch' else (w*.34,0,-d*.32) if kind=='tower' else (7+i*5,0,-d*.31)
        scale=(1,1,1);angles=(0,0,0)
        if kind=='bridge':
            k=14.56/max(a['dimensions'][::2]);scale=(k,k,k);angles=(0,90 if a['dimensions'][0]>a['dimensions'][2] else 0,0)
            # Qiao_04's end deck is Y=1.558 in its original model; bury
            # the supports so each complete bridge end meets native ground.
            pos=(0,-1.558*k if a['id']=='20002204' else 0,0);bridge_half=7.28
        elif a['id']=='20001125':pos=(pos[0],.09706,pos[2])
        ns.append(node(a['id'],a['name'],pos,scale,angles,layer='原生设施'))
    roads=native_candidates('road',catalog)
    if roads:
        a=roads[0];k=.7 if a['id']=='20001073' else 4.5/max(.1,a['dimensions'][0]);length=a['dimensions'][2]*k
        offset_x=-.03814 if a['id']=='20001073' else 0;offset_z=-.19103 if a['id']=='20001073' else 0
        gap=bridge_half if bridge_half else 4.3 if p['water'] else 0
        if gap:
            side_length=max(0,d/2-2-gap);count=max(1,round(side_length/length)) if side_length else 0
            for sign in (-1,1):
                for i in range(count):
                    center=sign*(gap+length/2+i*(length-.14))
                    ns.append(node(a['id'],'原生石路',(offset_x,0,center+offset_z),(k,k,k),layer='道路'))
        else:
            count=max(1,math.ceil((d-4)/length))
            for i in range(count):ns.append(node(a['id'],'原生石路',(offset_x,0,(i-(count-1)/2)*(length-.14)+offset_z),(k,k,k),layer='道路'))
    else:notes.append('缺少可导出的原生道路：保留通行区域，未用基元铺路。')
    if p['water']:
        waters=native_candidates('water',catalog)
        if waters:
            a=waters[0]
            if a['id']=='10005106':ns.append(node(a['id'],'原生浅水带',(0,.02,0),(w,.08,7.7),layer='原生水体'))
            else:ns.append(node(a['id'],a['name'],layer='原生水体'))
            notes.append('已引用原生水体；网页水材质仅近似显示，浅水带的游戏内效果需复验。深河道需在原生地形工具中开挖。')
        else:notes.append('缺少可导出的原生水体：保留溪流区域，未使用蓝色白模代替。')
    notes.append('沿用游戏已有地面；原始地块编号未确认，不生成白模基座。')
    s['design']['notes']=notes
    return validate(s,catalog)

