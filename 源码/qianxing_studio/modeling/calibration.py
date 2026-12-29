"""从星构 5e05593e1c39 的校准数据扩展成可回填的比较场；所有结果走普通命令。"""
import json,math
from pathlib import Path
from .. import protocol as P
from ..project.schema import new_uid
from itertools import product
from mathutils import Euler,Vector

def frame(r):
    if 'width' not in r or 'height' not in r:raise ValueError('压框需要 width 和 height 两个正数')
    spec=P.wireframe_recipe(r.get('shape','窗框'),r['width'],r['height'],r.get('depth',.01),plane=r.get('plane','XY'))
    result={k:r[k] for k in ('position','id','name','group','color','op_id','label','parent','role','revision','project') if k in r}
    result.update(cmd='create',kind=spec['template_id'],rotation=[math.degrees(x) for x in P.native_to_blender_rot_rad(spec['rotation'])],
                  scale=P.native_to_blender_scale(spec['scale']))
    return result

def scene(start=(0.,0.,0.)):
    from ..project.transaction import vec3
    start=vec3(start,'校准场原点')
    fixture=json.loads((Path(__file__).parent/'data/坐标校准.starscene.json').read_text(encoding='utf8'))
    ops=[]
    def add(name,kind,pos,color,**kwargs):
        ops.append(dict(cmd='create',kind=kind,name=name,position=[a+b for a,b in zip(start,pos)],
                        color=color,group='方向与实物',**kwargs))
    for node in fixture['nodes']:
        add(node['name'],int(node['assetId']),P.native_to_blender_pos(node['position']),node['color'],
            scale=P.native_to_blender_scale(node['scale']),rotation=[math.degrees(x) for x in P.native_to_blender_rot_rad(node['rotation'])],
            collision=node is fixture['nodes'][0])
    floor=fixture['settings']['groundHeight']
    for node in fixture['nodes']:
        if not any(node['rotation']):
            continue
        rot=Euler(P.native_to_blender_rot_rad(node['rotation'])).to_matrix()
        origin=Vector(P.native_to_blender_pos(node['position']))
        scale=P.native_to_blender_scale(node['scale'])
        low=min((origin+rot@Vector([x*s for x,s in zip(sign,scale)])
                 for sign in product((-.5,.5),repeat=3)),key=lambda v:v.z)
        if low.z>floor:
            h=low.z-floor
            add('转角托座','cylinder',(low.x,low.y,floor+h/2),'#3D675D',size=(1.32,1.32,h))
            add('托座包边','cylinder',(low.x,low.y,low.z+.018),'#AF8247',size=(1.15,1.15,.036))
    for i,(kind,spec) in enumerate(P.PRIMITIVE_SPECS.items()):
        x,y=-5.65+(i%6)*1.75,-5.35+(i//6)*1.78
        z=floor-spec['bounds_min_blender'][2]
        if spec['category']=='plane':
            add('薄片背板','box',(x,y,floor+.03),'#547A74',size=(1.14,1.14,.06))
            z+=.061
        add(spec['zh']+' · 原始尺寸',kind,(x,y,z),('#FE9358','#6ABCB3','#EEE3C4')[i%3])
    for x,(label,shape) in enumerate((('红顶','tri_prism'),('绿顶','pent_prism'),('金角','triangle_patch'))):
        add(label,shape,(-5.1+x*1.95,3.1,.6 if shape=='triangle_patch' else 1.35),
            ['#CF573E','#69BA8B','#E5A44F'][x],scale=(1.5,.85,1.5),rotation=(0,0,0))
    add('直角标记','sphere',(-1.2,3.1,.6),'#FCEBCD',size=(.13,.13,.13))
    for i,(label,opts) in enumerate([('冰',dict(fill_material=6710)),('石化',dict(fill_material=6711)),
                                  ('哑光',dict(smoothness=5,metallic=0)),('金属',dict(smoothness=83,metallic=95)),
                                  ('半挡色',dict(color_strength=50)),('正片叠底',dict(blend_mode='multiply'))]):
        add(label,'sphere',(-5.6+i*1.82,-1.76,1.05),'#D5A454',size=(.9,.9,.9),**opts)
    add('空气墙 · 不能攀爬','box',(5.,-4.3,1.8),'#43BDCC',size=(2.,.3,2.4),model_visible=False,collision=True)
    add('攀爬对照','box',(5.,-2.,1.8),'#799484',size=(2.,.3,2.4),collision=True,climbable=True)
    lampids=[]
    for typ,pos,c in [('point',(-3.,2.,3.4),'#FFCB80'),('spot',(3.5,-2.,4.8),'#80A8FF')]:
        uid=new_uid('light');lampids.append(uid)
        ops.append(dict(cmd='light',id=uid,kind=typ,name='校准 · '+('点光' if typ=='point' else '聚光'),
                        color=c,radius=7,intensity=2.5,angle=62,position=[a+b for a,b in zip(start,pos)]))
    ops.append(dict(cmd='environment',name='校准夜空',hour=20,light_ids=lampids,stars=True,milky_way=True,clouds=False))
    return ops

def complete(answer,*,preview=False):
    """预演只返回表格内容。正式新增后再写 Blender 文本，同一请求只写一份。"""
    import bpy
    answer['calibration_form']=form()
    if not preview and not answer.get('idempotent') and answer.get('created'):
        note=bpy.data.texts.new("校准回填表.tsv")
        note.write(answer['calibration_form'])
        note.use_fake_user=True
        answer['form']=note.name
    return answer

def resolve(doc,obs,r,actor,factory):
    from ..project import proposals
    proposal=proposals._pending.get(r.get('proposal'))
    answer=proposals.resolve(doc,obs,r,actor,factory)
    if r['cmd']=='accept' and getattr(proposal,'action',None)=='calibration':
        return complete(answer)
    return answer

def form():
    tests=[('轴标','游戏 +X 红、+Y 绿、+Z 蓝'),('原点','1 米立方体'),('旋转与支点','对照金色混合转角块与直角标记'),
           ('白模','11 件的底面、尖端、线框粗细'),('材质','冰、石化、哑光、金属、半挡色、正片叠底'),
           ('碰撞','隐形墙能否挡住，实墙能否攀爬'),('照明','暖色点光、蓝色聚光覆盖位置及方向'),('天色','20 时、星空、银河和云层')]
    return '项目\t应核对的内容\t游戏实测\t差异\n'+''.join(a+'\t'+b+'\t没在游戏里看过\t\n' for a,b in tests)
