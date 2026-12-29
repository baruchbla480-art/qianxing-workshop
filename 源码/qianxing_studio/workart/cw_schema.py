"""纯数据参数表，供独立客户端与 Blender 共用。"""
def obj(required=(), **fields):
    return dict(type='object', properties=fields, required=list(required), additionalProperties=False)


def seq(item, **fields):
    return dict(type='array', items=item, **fields)


def enum(*choices):
    return dict(type='string', enum=list(choices))


T=dict(type='string',minLength=1)
N=dict(type='number')
I=dict(type='integer',minimum=0)
B=dict(type='boolean')
IDs=seq(T,uniqueItems=True)
XYZ=seq(N,minItems=3,maxItems=3)
VISTA=obj(('name','location','target'), name=T,location=XYZ,target=XYZ,
          lens=dict(N,minimum=1,maximum=5000),deliberate_reveal=B)
GROUP=obj(('id','kind','anchor','members'),id=T,kind=T,anchor=T,zone=T,intent=T,
          members=dict(type='object',additionalProperties=T,minProperties=1))
STAGE=obj(('path','review','sha256'),path=T,review=T,sha256=T)
XY=seq(dict(N,minimum=0,maximum=1),minItems=2,maxItems=2)
POINT=obj(('reference','blockout'),reference=XY,blockout=XY,final=XY)
VIEW=obj(('source','image','sha256','role','tolerance','points','blockout'),
         source=T,image=T,sha256=T,role=enum('plan','height','detail'),
         tolerance=dict(N,exclusiveMinimum=0,maximum=1),
         points=dict(type='object',additionalProperties=POINT,minProperties=3),
         blockout=STAGE,final=STAGE)
GUIDE=dict(topic=enum('auto','building','prop','interior','landscape','road','painting','planting','dressing','reference','light','export','shape'))
AUDIT=dict(scene_scale=enum('auto','prop','cottage','town','interior','gameplay'),
           composition_goals=seq(enum('landmark','terraces','ridge'),uniqueItems=True),
           max_findings=I,ground_z=N,no_world_ground=B,allow_primitives=B,
           expected_plants=I,expected_assemblies=I,expected_float=IDs,detail_ids=IDs,
           backdrop_prefixes=IDs,gap_threshold=dict(N,exclusiveMinimum=0),intentional_repetition=B,
           enclosure_center=XYZ,enclosure_gap_deg=dict(N,minimum=0,maximum=360),
           groups=seq(GROUP,minItems=1),vistas=seq(VISTA,minItems=1),focus=IDs,
           samples=dict(I,minimum=1,maximum=512),width=dict(I,minimum=1,maximum=8192),
           height=dict(I,minimum=1,maximum=8192),tolerance=dict(N,minimum=0))
WEB=dict(ground_z=N,eye=VISTA,embed=B,keep_glb=B)
LANDMARK=dict(stage=enum('blockout','final'),target=T,scope=enum('building','site'),pending=seq(T),
              views=dict(type='object',additionalProperties=VIEW,minProperties=1),
              crop=seq(I,minItems=4,maxItems=4),lighting_study=B)
REVIEW=dict(images=seq(T,minItems=1),record=T,note=T)
# 原搭建器的入参采用 Blender 世界米，yaw 为顺时针度数。仅声明固定计算方法。
POS=dict(N,minimum=.0001,maximum=1e6)
C=seq(dict(N,minimum=0,maximum=1),minItems=3,maxItems=4)
PID=dict(I,minimum=1,maximum=4294967295)
COUNT=dict(I,minimum=1,maximum=10000)
UV=seq(N,minItems=2,maxItems=2)
PIECE=obj(('prefab_id','name','x','y','z'),prefab_id=PID,name=T,x=N,y=N,z=N,
          sx=POS,sy=POS,sz=POS,yaw=N,rx=N,rz=N,color=C,opacity=dict(N,minimum=0,maximum=100),
          blend_mode=dict(I,enum=[6700,6701]),float_ok=B,fill_material=I,collision=B,climbable=B)
METHODS='mass box cyl sphere prefab add_entity fit run_line arc_line spline_line scatter scatter_avoid place_assembly add_vista'.split()
PARAMS=dict(PIECE['properties'],cat=T,pid=PID,prefix=T,scale=POS,mirror_x=B,assembly=seq(PIECE,minItems=1,maxItems=10000),
            p0=UV,p1=UV,points=seq(seq(N,minItems=2,maxItems=3),minItems=2,maxItems=2048),anchor=enum('bottom','center','top'),
            facing=enum('tangent','radial_out','radial_in'),skip=seq(I,maxItems=10000),spacing=POS,overlap=N,
            count=COUNT,seed=dict(type='integer'),smin=POS,smax=POS,agent_radius=dict(N,minimum=0),min_dist=dict(N,minimum=0),
            max_attempts=dict(I,minimum=1,maximum=400000),samples_per_seg=dict(I,minimum=1,maximum=128),
            avoid=seq(seq(N,minItems=3,maxItems=4),maxItems=1024),location=XYZ,target=XYZ,lens=POS)
PARAMS.update({k:N for k in 'x0 y0 z0 x1 y1 z1 cx cy cz bx by bz ry z_ref z_floor a0_deg a1_deg local_axis_deg sink lift'.split()})
PARAMS.update({k:POS for k in 'w d h uniform_w dia dx dy dz radius'.split()})
BUILD=dict(steps=seq(obj(('method','args'),method=enum(*METHODS),args=obj(**PARAMS)),minItems=1,maxItems=2048,
                     description='按 scene_builder.py 同名方法填 args。位置为 Blender XYZ 米，yaw 顺时针度，color 为 0 至 1。place_assembly 的 assembly 为局部件列表。'),
           budget=I)
RGB8=seq(dict(I,maximum=255),minItems=3,maxItems=4)
CELL=obj(('x','y','z','color'),x=dict(type='integer'),y=dict(type='integer'),z=dict(type='integer'),color=RGB8)
VOXEL=dict(voxels=seq(dict(oneOf=[CELL,seq(dict(oneOf=[dict(type='integer'),RGB8]),minItems=4,maxItems=4)]),
                       minItems=1,maxItems=300000,description='每格 [x,y,z,[R,G,B]]，整数网格，颜色为 0 至 255，第四通道只能 255。'),
           voxel_size=POS,origin=XYZ,collision=B,climbable=B,budget=I)
RING=seq(seq(I,minItems=2,maxItems=2),minItems=3,maxItems=50000)
CUTOUT=dict(image=T,mask=T,polygons=seq(obj(('outer',),outer=RING,holes=seq(RING)),minItems=1,maxItems=4096),
            refine=enum('cypress'),band=dict(I,minimum=1,maximum=512),fill=enum('rows','patches'),margin=dict(I,maximum=512),
            patch_radius=dict(I,minimum=1,maximum=128),seams=enum('feather','poisson'))
PROOF=dict(AUDIT,proof_view=VISTA,sightline=B,mannequin=XYZ,proof_width=dict(I,minimum=256,maximum=4096))
MODES=dict(proof=PROOF,build=BUILD,voxel=VOXEL,cutout=CUTOUT,guide=GUIDE,audit=AUDIT,web=WEB,landmark=LANDMARK,review=REVIEW)
FIELDS={key:val for spec in MODES.values() for key,val in spec.items()}
SCHEMA=obj(('mode',),mode=enum(*MODES),**FIELDS)
SCHEMA['description']='guide 按 question 或 topic 返回原规程、适用全文、示例和配图。audit 查当前可见原稿，groups 以工坊编号绑定角色，vistas 按行进顺序，focus 传目标编号数组。web 生成独立网页，eye 与 ground_z 二选一。landmark 提供 target、scope、views.ref_match 及其他视图，path 为 look 单张原图，sha256 锁定图片。review 对 images 做批次拼图，读图后同参补 record 和 note。 build 传 steps，voxel 传 voxels 和 voxel_size（默认 0.25 米）。返回 operations 再以 batch 试摆。cutout 用工作区图片 image 及 mask 或 polygons，可选补景 fill。'
