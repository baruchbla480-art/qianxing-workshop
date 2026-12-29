"""Blender 右侧栏与统一操作器。"""
import json
import math
from pathlib import Path
import bpy
from bpy.props import StringProperty,FloatVectorProperty,FloatProperty,EnumProperty,BoolProperty,PointerProperty,IntProperty
from bpy.app.handlers import persistent
from . import command,protocol
from .project.day_cycle import WEATHER
from .project import colors,live,proposals,recovery,picking,migrate
from .config import EXPORT,filename
from .bridge import live as bridge
from .spatial import overlay
from .io import file_tools
from .protocol import blender_groups
from .modeling.structure import LABELS as STRUCTURES, EXAMPLES as STRUCTURE_PARAMS, INPUTS

def _form_defaults(p,ctx):
    pairs=dict(brace=dict(start=[0,0,0],end=[2,0,1]),panel=dict(points=[[0,0],[1,0],[1,1],[0,1]]),
               tube=dict(path=[[0,0,0],[0,0,1],[1,0,2]]),lathe=dict(profile=[[0,0],[1,1],[1,2],[0,2]]),
               loft=dict(sections=[[[0,0,0],[1,0,0],[0,1,0]],[[0,0,1],[.6,0,1],[0,.6,1]]]),
               sweep=dict(profile=[[0,0],[.25,0],[0,.25]],path=[[0,0,0],[0,1,1]]))
    pairs.update(STRUCTURE_PARAMS)
    p.options=json.dumps(pairs.get(p.form,{}),separators=(',',':'))

def _array_defaults(p,ctx):
    params=dict(line=dict(count=3,step=[2,0,0]),arc=dict(count=6,radius=3,axis=[0,0,1]),
                grid=dict(nx=2,ny=2,nz=1,dx=2,dy=2,dz=2),sphere=dict(count=8,radius=3),
                path=dict(points=[[0,0,0],[0,4,0],[3,4,0]],count=5),mirror=dict(axis='X',origin=[0,0,0]))
    p.array_options=json.dumps(params[p.arrange],separators=(',',':'))

PAGES=[('EDIT','改选中','局部改稿','EDITMODE_HLT',5),('FORM','造型','建模与精修','MESH_CUBE',0),('LIB','素材摆放','查找、对齐和摆放','ASSET_MANAGER',1),
       ('ART','美术参考','配色、材质和参考图','COLOR',2),('CHECK','体检预算','制作前检查','VIEWZOOM',3),
       ('EXPORT','导出回编','千星文件与回读','EXPORT',4)]
MODES=[('static_entities','独立静态件','固定布景'),('prefab','单元件','一个根最多挂 999 件'),
       ('grouped_hosts','多组','按部位装入同一文件'),('dynamic_auto_assemble','动态组装','主件与跟随件'),
       ('preserve','原样回编','将更改写回原结构，保留未知块、灯、环境与节点图')]
SHAPES=[(k,s['zh'],s['description']) for k,s in protocol.PRIMITIVE_SPECS.items()]
SHAPES.extend([('triangle_patch','直角三角片','独立于白模的直角楔片'),('empty_host','空宿主','组合支点')])

def _file_changed(self,context):
    sc=self.id_data
    wm=getattr(context,'window_manager',None)
    if '回读异色重叠' in self.status or '原模型最大偏差' in self.status:self.status=''
    if wm and 'qx_file_loss' in wm:del wm['qx_file_loss']
    if self.path.strip():
        sc['qx_review_file']=bpy.path.abspath(self.path)
    elif 'qx_review_file' in sc:del sc['qx_review_file']

class QX_MT_review(bpy.types.Menu):
    bl_idname='QX_MT_review'
    bl_label='选择核对文件'
    def draw(self,context):
        if live.KEY not in context.scene:return
        doc=live.read(context.scene)
        for path,m in reversed(list(doc.gia_mapping.get('exports',{}).items())):
            suffix=str(len(m.get('pieces',[])))+' 件' if m.get('pieces') else '灯光'
            label=Path(path).name+' · '+suffix+' · '+str(Path(path).parent.name)
            row=self.layout.row()
            row.enabled=doc.revision==m.get('revision')
            button(row,label,dict(cmd='verify',path=path))

def _conversion_changed(self,ctx):
    wm=getattr(ctx,'window_manager',None)
    if wm is None or self.id_data!=getattr(ctx,'scene',None):return
    if 'qx_conversion' in wm:
        del wm['qx_conversion']
        if 'qx_estimate_scope' in wm:del wm['qx_estimate_scope']
        self.status='参数已变，请重新估件'
    if 'qx_checked_loss' in wm:del wm['qx_checked_loss']
    if self.accept_loss:self.accept_loss=False

class QX_Settings(bpy.types.PropertyGroup):
    quality:EnumProperty(update=_conversion_changed,name='精度',items=[('high','高精度','目标 96 色，细线保护可额外保色'),('balanced','均衡','目标 32 色，细线保护可额外保色'),('light','轻量','目标 8 色，细线保护可额外保色')],default='balanced')
    accept_loss:BoolProperty(name='已查看并接受本次外观近似')
    compare_gia:BoolProperty(name='用已导出的文件还原')
    hole_axis:EnumProperty(name='通孔方向',items=[(a,a,'量规的局部轴') for a in 'XYZ'],default='Z')
    photo_view:EnumProperty(name='机位',items=[(a,a,'') for a in ['斜前','正面','侧面','背面','俯视','底面','人眼','人眼正面','背面透视','檐底仰视','斜上透视']])
    form:EnumProperty(name='造型',items=[(k,v,'') for k,v in [('arch','拱框'),('gear','齿轮'),('stairs','楼梯'),('brace','斜撑'),('panel','轮廓板'),('tube','圆管'),('lathe','回转'),('loft','放样'),('sweep','扫掠'),*STRUCTURES.items()]],update=_form_defaults)
    plan_path:StringProperty(name='黑白平面图',subtype='FILE_PATH')
    plan_width:FloatProperty(name='图中外墙总宽（米）',default=0,min=0,precision=3)
    arrange:EnumProperty(name='排列',items=[(k,v,'') for k,v in [('line','直排'),('arc','绕轴'),('grid','网格'),('sphere','球面'),('path','沿路'),('mirror','镜像')]],update=_array_defaults)
    options:StringProperty(name='造型参数',default='{}')
    array_options:StringProperty(name='排列参数',default='{"count":3,"step":[2,0,0]}')
    more:BoolProperty(name='更多参数')
    reference:StringProperty(name='参考图',subtype='FILE_PATH')
    question:StringProperty(name='美术问题',default='轮廓和配色')
    goal:StringProperty(name='作品目标')
    restore_name:StringProperty(name='存点名')
    part_page:IntProperty(name='部位页',default=1,min=1)
    sheet_page:IntProperty(name='拼图页',default=1,min=1)
    only_fav:BoolProperty(name='只看收藏')
    placement:EnumProperty(name='放到游标',items=[(k,v,'') for k,v in [('floor','落地'),('wall','贴墙'),('hang','悬挂'),('stack','堆叠'),('free','自由')]])
    beam_check:BoolProperty(name='核对水平梁底')
    beam_size:FloatVectorProperty(name='梁底长宽和厚度',size=3,unit='LENGTH',min=.001,default=(.6,.6,.2))
    swap_selected:BoolProperty(name='只换选中件')
    library_path:StringProperty(name='附加目录',subtype='DIR_PATH')
    page:EnumProperty(items=PAGES,name="工作页",default='FORM')
    kind:EnumProperty(items=SHAPES,name="原件",default='box')
    size:FloatVectorProperty(name="尺寸",subtype='XYZ',unit='LENGTH',size=3,default=(1,1,1),min=0,precision=3)
    color:FloatVectorProperty(name="颜色",subtype='COLOR',size=3,min=0.,max=1.,default=colors.rgba('#CE9C62')[:3])
    name:StringProperty(name="零件名",default='')
    show_links:BoolProperty(name='保护、联动与变体')
    variant_source:EnumProperty(name='选件用途',items=[('wall','墙',''),('fence','栏杆',''),('scene','按标注','')])
    variant_mode:EnumProperty(name='变化',items=[('wall-thickness','墙厚',''),('wall-height','墙高',''),
        ('room-proportions','房间比例',''),('open-plan','开敞布局',''),('door-positions','门位置',''),
        ('fence-style','栏杆样式',''),('zone-labels','房间名称','')])
    fence_style:EnumProperty(name='栏杆',items=[('picket','尖桩',''),('privacy','实心',''),('rail','横栏',''),
        ('slat','竖板',''),('guard','护栏',''),('horizontal','横板','')])
    variant_seed:IntProperty(name='种子',default=2026)
    variant_count:IntProperty(name='出几版',default=3,min=1,max=10)
    fit_axis:EnumProperty(name='排列轴',items=[(k,k,'') for k in 'XYZ'])
    fit_count:IntProperty(name='准备放几份',min=1,default=3)
    fit_gap:FloatProperty(name='每份间隙',precision=4,default=.05,min=0.,unit='LENGTH')
    fit_margin:FloatProperty(name='两端各留',precision=4,default=0.,min=0.,unit='LENGTH')
    fit_result:StringProperty(options={'SKIP_SAVE'})
    assembly_name:StringProperty(name='配方名称')
    assembly_value:FloatProperty(name='新数值',precision=4,default=1.)
    socket_name:StringProperty(name='接口名',default='端点')
    socket_position:FloatVectorProperty(name='局部坐标',size=3,subtype='XYZ',precision=4,default=(.5,0,0))
    socket_directed:BoolProperty(name='指定接口方向')
    socket_normal:FloatVectorProperty(name='局部法线',size=3,subtype='XYZ',default=(1,0,0))
    socket_up:FloatVectorProperty(name='局部上方',size=3,subtype='XYZ',default=(0,0,1))
    socket_align:BoolProperty(name='自动转向并对齐接口')
    socket_spin:FloatProperty(name='绕接入件法线转角（度）',precision=2)
    socket_gap:FloatProperty(name='接口间隙（米）',precision=4)
    link_offset:FloatVectorProperty(name='每份间距',subtype='XYZ',unit='LENGTH',size=3,default=(2,0,0))
    link_count:IntProperty(name='含原件共几份',min=2,default=2)
    variant_label:StringProperty(name='另一版名称',default='节日版')
    link_exception:EnumProperty(name='本件独立',items=[('color','颜色',''),('material','材质',''),('size','尺寸',''),
                ('transform','变换',''),('style','风格',''),('geometry','几何',''),('params','参数','')])
    query:StringProperty(name="素材",default='')
    filter_parts:StringProperty(name='稿内查找',default='')
    filter_group:StringProperty(name='分组',default='')
    filter_asset:StringProperty(name='素材编号',default='')
    filter_visible:BoolProperty(name='只看可见件',default=False)
    filter_radius:FloatProperty(name='游标周围半径',subtype='DISTANCE',unit='LENGTH',min=0.,default=0.)
    proposal_page:IntProperty(name='明细页',min=1,default=1)
    mode:EnumProperty(update=_conversion_changed,name="导出方式",items=MODES,default='static_entities')
    only_selected:BoolProperty(update=_conversion_changed,name="只导出选中项",default=False)
    path:StringProperty(name='千星文件',subtype='FILE_PATH',default='',update=_file_changed)
    pack_blocks:BoolProperty(update=_conversion_changed,name='合并紧贴的同部位白模块',default=False,description='同截面、同色、同碰撞且紧贴的板还须有共同部位、父件或专用角色。默认角色 part 的无归属件分开保留')
    grid_keep:BoolProperty(update=_conversion_changed,name='保通孔',description='沿三轴抽查堵孔时改用原表面，件数可能上升')
    previous_scene:StringProperty(name='旧拼装稿',options={'SKIP_SAVE'})
    layout_replace:BoolProperty(name='替换选中批次未手改部分',description='选一个文字搭景生成件，替换它所在的批次。关闭则追加')
    grid_surface:EnumProperty(update=_conversion_changed,name='自由网格拼法',items=[('normal','原拼法','按原曲面拼装'),('boxes','合并色块','只对所选自由网格生效'),('mc','平滑曲面','只对所选自由网格生效'),
        ('triangles','只用直角片','按原程序拆分选中网格'),('both','方片与直角片','配对、合并和拆分后重新配对'),
        ('squares','只用方片（会多铺）','补齐剩余三角，可能盖住孔或花纹')],default='normal')
    grid_size:FloatProperty(update=_conversion_changed,name='格子大小（米）',default=.1,min=.0001,max=50,precision=4)
    grid_tolerance:FloatProperty(update=_conversion_changed,name='颜色容差',default=0,min=0,max=442)
    grid_remerge:BoolProperty(update=_conversion_changed,name='再合并同截面色块',default=False,description='只在同一个部件内合并紧贴的小块，不启用跨件合并')
    grid_second_tolerance:FloatProperty(update=_conversion_changed,name='二次颜色容差',default=0,min=0,max=442,description='0 只合并同色，调高可能损失色差')
    grid_cull:BoolProperty(update=_conversion_changed,name='去内壳',default=True)
    grid_offset:FloatProperty(update=_conversion_changed,name='偏移',default=0,min=-.9,max=.9)
    grid_smooth:IntProperty(update=_conversion_changed,name='平滑次数',default=1,min=0,max=4)
    anti_z:BoolProperty(update=_conversion_changed,name='防闪烁（仅输出副本）',default=False)
    bottom_auto:BoolProperty(update=_conversion_changed,name='超过 999 件时只简化朝下贴图',default=False,
        description='仅对超限承载组按 2、4、8、16 倍逐档试，首次达标就停。检查损失后再确认导出')
    reduce_mode:EnumProperty(name='省件方式',items=[('duplicate','同色重片',''),('hidden','26 方向遮挡','不包括内部视角'),('merge','合并相邻件',''),('target','目标件数','有损，仅供预演'),('layer','薄片防闪烁','只错层，不去重')])
    reduce_target:IntProperty(name='目标件数',min=1,default=999)
    reduce_tol:IntProperty(name='近色容差',min=0,max=442)
    reduce_resolution:IntProperty(name='观察分辨率',min=128,max=2048,default=512)
    land_mode:EnumProperty(name='笔刷',items=[('raise','抬高',''),('lower','挖低',''),('flatten','平整',''),('slope','斜坡',''),('road','道路',''),('water','水面',''),('paint','涂色',''),('erase','擦除','')])
    land_center:FloatVectorProperty(name='中心',size=2)
    land_radius:FloatProperty(name='半径',default=5,min=0,max=10000)
    land_color:StringProperty(name='颜色',default='#83A557')
    piece_operation:EnumProperty(name='选择操作',items=[('replace','替换',''),('add','加选',''),('remove','减选','')])
    sprite_data:StringProperty(name='图案帧和动作参数',default='{"frames":[{"key":"a"},{"key":"b"}]}')
    piece_kind:EnumProperty(name='指定形状',items=[('any','不限',''),('box','方块',''),('plane','平面',''),('sphere','球',''),('cylinder','圆柱',''),('cone','圆锥',''),('tri_prism','三棱柱',''),('pent_prism','五棱柱',''),('tri_pyramid','三棱锥',''),('pent_pyramid','五棱锥',''),('wire_box','线框盒',''),('wire_cylinder','线框柱',''),('triangle_patch','三角片','')])
    piece_hex:StringProperty(name='指定色值',description='留空不限，或 #RRGGBB')
    piece_box:BoolProperty(name='只筛框内',description='点按条件筛选后拖框，Esc 取消')
    piece_through:BoolProperty(name='穿透',default=False)
    texture_path:StringProperty(name='贴图文件',subtype='FILE_PATH')
    texture_name:StringProperty(name='贴图标识')
    motion_slot:IntProperty(name='动作序号',min=1,max=5,default=1)
    style_preset:EnumProperty(name='光照',items=[('daylight','白天',''),('sunset','黄昏',''),('night','夜晚','')])
    style_outline:BoolProperty(name='描边',default=True)
    style_bloom:BoolProperty(name='泛光',default=True)
    style_wind:BoolProperty(name='风动',default=True)
    layout_text:StringProperty(name='场景描述',default='小型溪流村庄，3栋木屋、4棵树与石路')
    layout_json:StringProperty(name='草案参数',default='{}')
    architect_json:StringProperty(name='原规划或平面图',default='{"pictures":["资料原文/GameArchitect/docs/examples/house_floorplan.png"],"width":13}')
    building_tools_json:StringProperty(name='原版建筑与道路参数',default='{"floorplan":{"type":"H-SHAPED","width":5,"length":2.5,"tw1":1.9,"tw2":1.9,"tw3":1.9,"tw4":1.9,"tl1":2,"tl2":2,"tl3":2,"tl4":2},"floors":{"floor_count":2,"floor_height":2.8},"roof":{"type":"HIP","height":1.45,"outset":0.18}}')
    anchor_mate_json:StringProperty(name='锚点',default='{"parent_anchor":"TOP","child_anchor":"BOTTOM"}')
    atrium_json:StringProperty(name='楼内参数',default='{"config":{"algorithm":"HALLWAY_HOUSE","floor_count":2,"grid_size":[3,3],"critical_path_min":3,"critical_path_max":3,"room_size":[4,3,4]}}')
    motion_path:StringProperty(name='动作源文件',subtype='FILE_PATH')
    split_path:StringProperty(name='拆件副本',subtype='FILE_PATH')
    split_data:StringProperty(name='操作参数',default='{}')
    motion_extra:StringProperty(name='轨迹／重定向',default='{}',description='paths 路径、retarget 重定向、auto_keys 自动插帧')
    motion_file:StringProperty(name='动作工程',subtype='FILE_PATH')
    motion_native:BoolProperty(name='使用原版完整工程',default=False)
    motion_steps:StringProperty(name='时间轴操作',default='[]')
    motion_data:StringProperty(name='骨骼、动作与关键帧',default='{}')
    land_path:StringProperty(name='地形文件',subtype='FILE_PATH')
    grade_key:StringProperty(name='贴图')
    grade_hue:IntProperty(name='色相',min=-180,max=180)
    grade_sat:IntProperty(name='饱和度',default=100,min=0,max=200)
    grade_bri:IntProperty(name='明暗',min=-100,max=100)
    grade_con:IntProperty(name='对比度',min=-100,max=100)
    grade_invert:BoolProperty(name='反色')
    surface_mode:EnumProperty(name='贴图拼法',items=[('classic','原拼法',''),('smart','智能色界','需 Node'),('pixel','像素分层','需 Node')],update=_conversion_changed)
    surface_override:BoolProperty(name='手动精度',default=False,update=_conversion_changed)
    surface_tolerance:IntProperty(name='色差容限',min=0,max=441,default=12,update=_conversion_changed)
    surface_depth:IntProperty(name='细分深度',min=0,max=8,default=4,update=_conversion_changed)
    surface_overdraw:BoolProperty(name='主色铺底',default=True,update=_conversion_changed)
    surface_texels:IntProperty(name='像素预算',default=16384,min=1,max=16777216,update=_conversion_changed)
    cut_alpha:FloatProperty(update=_conversion_changed,name='镂空阈值',description='零只挖掉全透明像素。提高会舍弃更淡的半透明像素',default=0,min=0,max=1,precision=3)
    status:StringProperty(default='',options={'SKIP_SAVE'})
    collision:BoolProperty(name="碰撞",default=False)
    visible:BoolProperty(name='游戏里显示',default=True)
    distant:EnumProperty(name='远处显示',items=[('0','默认','跟随场景'),('1','一直显示','走远时也显示'),('2','最高精度','一直显示且最高精度')],default='0')
    run_far:BoolProperty(name='远处仍运行',default=False)
    group:StringProperty(name='分组',default='主体')
    division:EnumProperty(update=_conversion_changed,name='依据',items=[('group','分组名','在零件设置中标注的组'),('part','部位','按制作部位'),
                    ('name','物体名','按显示名字'),('collection','集合','按第一个所属集合')])
    root:EnumProperty(update=_conversion_changed,name='根件',items=[('EMPTY','空根','在 3D 游标处'),('BOUNDING_BOX','按包围盒','在外框底部中心'),
                    ('SHRINK_HIDE','缩小空根','自动求解倍率'),('OBJECT','指定实物','以活动物体作为根')])
    lamp:EnumProperty(name='灯型',items=[('point','点光','四周照亮'),('spot','聚光','顺灯头方向')])
    radius:FloatProperty(name='范围',default=10,min=.001,unit='LENGTH')
    intensity:FloatProperty(name='亮度',default=3,min=0)
    distance:FloatProperty(name='绘制距离',default=100,min=.001,unit='LENGTH')
    angle:FloatProperty(name='张角',default=60,min=.1,max=180)
    day_more:BoolProperty(name='全天光照')
    day_show:BoolProperty(name='查看整天')
    day_weather:EnumProperty(name='天气',items=[(k,v[0],'') for k,v in WEATHER.items()])
    day_hour:FloatProperty(name='时刻',min=0,max=24,default=12,description='小时，取最近一分钟')
    day_sun:FloatProperty(name='日照',min=0,max=8,default=1)
    day_cloud:FloatProperty(name='云量',min=0,max=1,default=.4)
    day_lamps:FloatProperty(name='关联灯亮度',min=0,max=8,default=1)
    hour:IntProperty(name='小时',default=10,min=0,max=23)
    stars:BoolProperty(name='星空')
    milky:BoolProperty(name='银河')
    clouds:BoolProperty(name='云',default=True)
    star_density:FloatProperty(name='星空密度',min=0.,default=100.)
    star_intensity:FloatProperty(name='星亮度',min=0.,default=.5)
    milky_intensity:FloatProperty(name='银河亮度',min=0.,default=.5)
    cloud_intensity:FloatProperty(name='云浓度',min=0.,default=1.)
    follows_clock:BoolProperty(name='跟随时钟',default=False)
    applies_at_start:BoolProperty(name='开场生效',default=True)
    enabled:BoolProperty(name='灯开关',default=True)
    strength:FloatProperty(name='染色强度',default=100,min=0,max=100)
    metallic:FloatProperty(name='金属度',default=0,min=0,max=100)
    smooth:FloatProperty(name='平滑度',default=47,min=0,max=100)
    blend:EnumProperty(name='混色',items=[('override','覆盖','按强度覆盖'),('multiply','正片叠底','与原本颜色相乘')])
    finish:EnumProperty(name='填充',items=[('0','保留底材','使用原本的材质'),('6710','冰','填充冰材质'),('6711','石化','填充石化材质')])
    use_color:BoolProperty(name='染色',default=True)
    use_finish:BoolProperty(name='质感',default=True)
    finish_mode:EnumProperty(name='质感模式',items=[('override','覆盖','使用指定表面参数'),('add','叠加','叠加在原材质上')])
    override_decor_color:BoolProperty(name='颜色',description='用根件颜色覆盖子件',default=False)
    override_decor_material:BoolProperty(name='填充',description='用根件填充材质覆盖子件',default=False)
    override_decor_finish:BoolProperty(name='质感',description='用根件质感覆盖子件',default=False)
    expanded:BoolProperty(name='零件属性',default=False)
    show_light:BoolProperty(name='灯光和天色',default=False)
    last_picture:StringProperty(default='',options={'SKIP_SAVE'})
    recent_shot:StringProperty(default='',options={'SKIP_SAVE'})
    recent_pair:StringProperty(default='',options={'SKIP_SAVE'})
    view_mode:EnumProperty(name='拍摄光照',items=[('scene','按作品天色和灯','读取当前天色、点灯与聚光灯'),
        ('studio','中性棚灯','核对原色'),('softbox','柔光',''),('daylight','白天',''),('sunset','黄昏',''),
        ('night','夜景',''),('overcast','阴天',''),('interior','室内','')],default='scene')
    climbable:BoolProperty(name="可攀爬",default=False)
    budget:IntProperty(update=_conversion_changed,name="件数预算",min=1,max=1000000,default=999)
    custom:StringProperty(name="命令",default='')
    frame:EnumProperty(name='单件框',items=[(v,v,'一件线框压扁成形，线粗未知') for v in ('窗框','牌框','地面框','圆环','椭圆环')])
    frame_axis:EnumProperty(name='朝向',items=[('XY','直立 · 正面','Blender XZ'),('YZ','直立 · 侧面','Blender YZ'),('XZ','水平','Blender XY')])

def _form_property(name,label):
    # 常用控件和高级文本读写同一份参数。切换按钮不复写用户的高级选项。
    integers={'segments','teeth','mate_teeth','count','bays'}
    kind=bool if name=='handrails' else int if name in integers else float
    def get(self):
        default=STRUCTURE_PARAMS.get(self.form,{}).get(name,0)
        try:return kind(json.loads(self.options).get(name,default))
        except (TypeError,ValueError,AttributeError,OverflowError):return kind(default)
    def set_value(self,value):
        options=json.loads(self.options)
        if name=='mate_teeth' and not value:options.pop(name,None)
        else:options[name]=value if kind!=float else round(value,7)
        self.options=json.dumps(options,separators=(',',':'),ensure_ascii=False)
    kw=dict(name=label,get=get,set=set_value)
    if kind==bool:return BoolProperty(**kw)
    if kind==int:
        lo,hi={'segments':(2,256),'teeth':(17,32),'mate_teeth':(0,100000),'count':(1,128),'bays':(1,256)}[name]
        return IntProperty(**kw,min=lo,max=hi)
    return FloatProperty(**kw,precision=4,min=-10000 if name=='base_z' else 0,max=10000,step=1)

for _key,_label in INPUTS.items():
    QX_Settings.__annotations__['form_'+_key]=_form_property(_key,_label)

def source_ids(ctx):
    ids=[]
    for ob in getattr(ctx,'selected_objects',None) or ():
        if ob.get('qx_sources'):ids.extend(json.loads(ob['qx_sources']))
        elif key:=ob.get('qx_id') or ob.get('qx_shell'):ids.append(key)
    if not ids and 'qx_return' in ctx.scene:
        ids.extend(k for k,v in json.loads(ctx.scene['qx_return'])['objects'].items() if v[1])
    return list(dict.fromkeys(ids))

def input_float(value):
    # Blender 的 RNA 用单精度保存。取可原值回写的最短十进制数，和同值的 JSON 输入一致。
    from numpy import float32
    return float(str(float32(value)))

def advanced_output(ctx):
    p=ctx.scene.qx
    result={}
    if p.surface_mode!='classic':
        opts=dict(mode=p.surface_mode)
        if p.surface_override:
            opts['tolerance']=p.surface_tolerance
            if p.surface_mode=='smart':opts['depth']=p.surface_depth
            else:opts.update(overdraw=p.surface_overdraw,max_texels=p.surface_texels)
        result['surface_options']=opts
    if p.bottom_auto:result['bottom_auto']=True
    if p.pack_blocks:result['pack_blocks']=True
    if p.grid_surface!='normal':
        doc=live.read(ctx.scene)
        chosen=[k for k in source_ids(ctx) if k in doc.parts and doc.parts[k].kind=='manual']
        if not chosen:raise ValueError('请先选中待处理的自由网格，或改回原拼法')
        if p.grid_surface in ('triangles','both','squares'):
            result.setdefault('surface_options',dict(mode='classic')).update(direct=p.grid_surface,parts=chosen)
            return result
        option=dict(parts=chosen,surface=p.grid_surface,size=input_float(p.grid_size))
        if p.grid_surface=='boxes':
            option.update(color_tolerance=input_float(p.grid_tolerance),cull_interior=p.grid_cull)
            if p.grid_remerge:option['safe_merge_color_tolerance']=input_float(p.grid_second_tolerance)
        else:option.update(iso_offset=input_float(p.grid_offset),smooth=p.grid_smooth)
        if p.grid_keep:option['preserve_openings']=True
        result['voxel']=option
    return result

def invoke_button(ctx,action):
    p=ctx.scene.qx
    color=colors.hex_color(p.color)
    if action in ('opening_scene','opening_gia'):
        active=ctx.active_object
        uid=active.get('qx_id') if active else None
        if not uid:raise ValueError('请选中不参与导出的量规')
        if action=='opening_gia':return dict(cmd='opening',source='gia',id=uid,axis=p.hole_axis)
        return dict(invoke_button(ctx,'estimate'),cmd='opening',id=uid,axis=p.hole_axis,source='scene')
    if action=='compare_assembly':
        return dict(cmd='look',source='assembly',paired=True,mode='base',view=p.photo_view,conversion=invoke_button(ctx,'estimate'))
    if action in ('async_sheet','async_estimate','async_photo'):
        request=(dict(cmd='look',mode='base',view=p.photo_view) if action=='async_photo'
                 else invoke_button(ctx,action[6:]))
        return dict(cmd='compute_async',request=request)
    if action=='sheet':
        from .assets.controls import sheet_request
        return sheet_request(ctx)
    if action=='form_load':
        if not ctx.active_object or not ctx.active_object.get('qx_id'):raise ValueError('请选择已有造型')
        return dict(cmd='mesh_read',id=ctx.active_object['qx_id'],load_form=True)
    if action in ('form_add','form_update','form_preview'):
        options=json.loads(p.options)
        if p.form=='floorplan':
            if not p.plan_path or p.plan_width<=0:raise ValueError('请选择平面图并提供外墙实际总宽，不能按像素猜米数')
            options.update(image=bpy.path.abspath(p.plan_path),known_width_m=p.plan_width)
        r=dict(cmd='shape',kind=p.form,options=options)
        if action=='form_update':
            if not ctx.active_object or not ctx.active_object.get('qx_id'):raise ValueError('请选择原造型')
            old=live.read(ctx.scene).parts.get(ctx.active_object['qx_id'])
            if not old or (old.source_meta.get('form') or {}).get('kind')!=p.form:raise ValueError('请先读取选中造型原有的参数')
            r.update(id=ctx.active_object['qx_id'],update=True,preview_only=True)
        else:r.update(position=list(ctx.scene.cursor.location),preview_only=action=='form_preview')
        return r
    if action=='arrange_add':return dict(cmd='arrange',kind=p.arrange,id=ctx.active_object.get('qx_id'),options=json.loads(p.array_options))
    if action=='library_add':
        from .assets import native
        return dict(cmd='library_settings',paths=list(dict.fromkeys(native._settings()['paths']+[bpy.path.abspath(p.library_path)])))
    if action=='create':
        r=dict(cmd='create',kind=p.kind,position=list(ctx.scene.cursor.location),color=color)
        if p.name.strip():r['name']=p.name.strip()
        if p.kind!='empty_host':
            size=list(p.size)
            if p.kind=='plane':size[2]=0
            r['size']=size
            spec=protocol.get_primitive_spec(p.kind,include_extra=True)
            if spec['unit_size_blender'][2]:
                r['position'][2]-=spec['bounds_min_blender'][2]*size[2]/spec['unit_size_blender'][2]
        return r
    if action=='frame':
        return dict(cmd='frame',shape=p.frame,width=p.size[0],height=p.size[0] if p.frame=='圆环' else p.size[1],
                    depth=p.size[2],plane=p.frame_axis,position=list(ctx.scene.cursor.location),color=color)
    if action=='calibration':
        return dict(cmd=action,position=list(ctx.scene.cursor.location))
    if action=='edit':
        return dict(cmd='edit',size=list(p.size))
    if action=='color':
        return dict(cmd='edit',color=color)
    if action=='collision':
        return dict(cmd='edit',collision=p.collision,climbable=p.climbable)
    if action=='distance':
        return dict(cmd='edit',model_visible=p.visible,out_of_range_display_mode=int(p.distant),enable_out_of_range_run=p.run_far)
    if action=='set_group':
        return dict(cmd='edit',group=p.group)
    if action=='finish':
        return dict(cmd='edit',color=color,color_strength=p.strength,blend_mode=p.blend,
                    metallic=p.metallic,smoothness=p.smooth,fill_material=int(p.finish) or None,
                    custom_material_enabled=p.finish!='0',custom_color_enabled=p.use_color,
                    custom_finish_enabled=p.use_finish,finish_mode=p.finish_mode,
                    override_decor_color=p.override_decor_color,override_decor_material=p.override_decor_material,
                    override_decor_finish=p.override_decor_finish)
    if action in ('light','light_update'):
        request=dict(cmd='light' if action=='light' else 'edit',kind=p.lamp,color=color,radius=p.radius,
                     intensity=p.intensity,draw_distance=p.distance,angle=p.angle,enabled=p.enabled)
        if action=='light':
            request['position']=list(ctx.scene.cursor.location)
        elif not ctx.active_object or ctx.active_object.type!='LIGHT':
            raise ValueError("请先选一盏灯")
        return request
    if action in ('environment','sky_update'):
        request=dict(cmd='environment' if action=='environment' else 'edit',hour=p.hour,
                     stars=p.stars,milky_way=p.milky,clouds=p.clouds,star_density=p.star_density,
                     star_intensity=p.star_intensity,milky_intensity=p.milky_intensity,cloud_intensity=p.cloud_intensity,
                     follows_clock=p.follows_clock,applies_at_start=p.applies_at_start)
        if action=='environment':
            request['light_ids']=[o['qx_id'] for o in ctx.scene.objects if o.type=='LIGHT' and o.get('qx_id') and o.data.type in ('POINT','SPOT')]
        elif not ctx.active_object or ctx.active_object.get('qx_role')!='environment':
            raise ValueError("请先选中天色")
        return request
    if action=='import_gia':
        return dict(cmd=action,path=bpy.path.abspath(p.path))
    if action=='catalog_search':
        return dict(cmd=action,query=p.query,limit=12)
    if action=='verify':return dict(cmd='verify',**({'path':bpy.path.abspath(p.path)} if p.path.strip() else {}))
    if action in ('export','preflight','convert','estimate','refresh'):
        r=dict(cmd=action,mode=p.mode,selected=p.only_selected,quality=p.quality,accept_loss=p.accept_loss,
               antiZFight=p.anti_z,alpha_cutoff=input_float(p.cut_alpha),**advanced_output(ctx))
        if p.accept_loss:r['loss_token']=ctx.window_manager.get('qx_checked_loss','')
        if action in ('refresh','convert'):
            r.update(cmd='convert',show=True)
            if action=='refresh':
                r['refresh']=source_ids(ctx)
                if not r['refresh']:raise ValueError('请先选中要重转的部件')
        if p.path.strip() and action in ('preflight','export'):r['path']=bpy.path.abspath(p.path)
        if p.mode in ('grouped_hosts','prefab','dynamic_auto_assemble'):
            r.update(root_kind=p.root,group_by=p.division)
            if p.root=='EMPTY':
                r['pivot']=list(ctx.scene.cursor.location)
            if p.root=='OBJECT':
                if not ctx.active_object or not ctx.active_object.get('qx_id'):
                    raise ValueError("请选择指定的实物根")
                r['root_uid']=ctx.active_object['qx_id']
        r['budget']=p.budget
        return r
    if action=='preview_custom':
        return dict(cmd='preview',request=json.loads(p.custom))
    if action=='query_page':
        request=dict(cmd='query_nodes',query=p.filter_parts,layer=p.filter_group,asset_id=p.filter_asset,
                     visible_only=p.filter_visible,limit=8)
        if p.filter_radius:
            c=ctx.scene.cursor.location
            request['bounds']=dict(min=[x-p.filter_radius for x in c],max=[x+p.filter_radius for x in c])
        return request
    if action=='custom':
        return json.loads(p.custom)
    return {'cmd':action}

class QX_OT_piece_filter(bpy.types.Operator):
    bl_idname='qx.piece_filter'
    bl_label='按条件筛选'
    bl_options={'UNDO'}
    def apply(self,context,rect=None):
        p=context.scene.qx
        r=dict(cmd='piece_select',operation=p.piece_operation,through=p.piece_through,by='custom',
               shape=p.piece_kind,tolerance=p.reduce_tol)
        if p.piece_hex.strip():r['color']=p.piece_hex.strip()
        if rect:r['rect']=rect
        try:p.status=command(r)['message']
        except Exception as e:
            p.status=str(e)
            self.report({'ERROR'},p.status)
            return {'CANCELLED'}
        return {'FINISHED'}
    def invoke(self,context,event):
        if not context.scene.qx.piece_box:return self.apply(context)
        self.start=None
        self.view=next(region for region in context.area.regions if region.type=='WINDOW')
        context.window.cursor_modal_set('CROSSHAIR')
        context.area.header_text_set('在视图中按住左键拖框，松开筛选，Esc 取消')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def cancel(self,context):
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)
    def modal(self,context,event):
        if event.type in ('ESC','RIGHTMOUSE','WINDOW_DEACTIVATE'):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type=='LEFTMOUSE':
            region=self.view
            x=(event.mouse_x-region.x)/region.width
            y=1-(event.mouse_y-region.y)/region.height
            if event.value=='PRESS' and 0<=x<=1 and 0<=y<=1:self.start=x,y
            if event.value=='RELEASE' and self.start:
                self.cancel(context)
                a,b=self.start
                x,y=(max(0,min(1,s)) for s in (x,y))
                if abs(a-x)*region.width<1 or abs(b-y)*region.height<1:return {'CANCELLED'}
                return self.apply(context,[min(a,x),min(b,y),max(a,x),max(b,y)])
        return {'RUNNING_MODAL'}

class QX_OT_execute(bpy.types.Operator):
    bl_idname='qx.execute'
    bl_label='千星工坊'
    bl_options={'REGISTER','UNDO'}
    action:StringProperty(options={'SKIP_SAVE'})
    payload:StringProperty(options={'SKIP_SAVE'})
    def execute(self,context):
        p=context.scene.qx
        try:
            r=json.loads(self.payload) if self.payload else invoke_button(context,self.action)
            if self.payload and r.get('proposal') and r['cmd'] in ('source_select','estimate','look'):
                from . import desk
                desk.assert_current(context,r['proposal'])
            if r.get('cmd')=='form_example':
                options=json.loads(p.options)
                if p.form=='facade' and 'pattern' in r:
                    for k in ('openings','reflow','pattern','layout'):options.pop(k,None)
                    options['pattern']=r['pattern']
                elif p.form=='roof' and 'roof_type' in r:options['roof_type']=r['roof_type']
                else:raise ValueError('请先选带洞墙或屋面')
                p.options=json.dumps(options,ensure_ascii=False)
                p.more=True
                return {'FINISHED'}
            if r.get('cmd')=='merge_ui':
                from .extra_panel import merge_action
                return merge_action(context,p,r)
            if r.get('cmd')=='sprite':
                from .io.sprite_contract import PARAMS
                from .bridge.mcp_server import validate_tool
                args=json.loads(p.sprite_data)
                if not isinstance(args,dict) or set(args)-(set(PARAMS)-{'write'}):raise ValueError('请核对图案帧和动作参数')
                r.update(args)
                validate_tool('qx_output',dict(action='sprite',params={k:v for k,v in r.items() if k!='cmd'}))
            if r.get('cmd')=='split_asset':
                from .extra_panel import split_action
                return split_action(context,p,r)
            if r.get('cmd')=='animation':
                from .bridge.animation_contract import EDITABLE
                opening=r.pop('open_motion',False)
                if p.motion_path and not (p.motion_native and p.motion_file):r['path']=bpy.path.abspath(p.motion_path)
                if opening:
                    r['project_path']=bpy.path.abspath(p.motion_file)
                    if p.motion_native:r['project_format']='animator'
                elif p.motion_native and p.motion_file:
                    r.update(project_format='animator',project_path=bpy.path.abspath(p.motion_file),timeline=json.loads(p.motion_steps))
                else:
                    args=json.loads(p.motion_data)
                    if not isinstance(args,dict) or set(args)-(EDITABLE|{'times'}):raise ValueError('请核对动画参数')
                    extra=json.loads(p.motion_extra)
                    if not isinstance(extra,dict) or set(extra)-{'paths','retarget','auto_keys'} or set(extra)&set(args):
                        raise ValueError('轨迹／重定向请填写 paths、retarget 或 auto_keys，不要与上栏重复')
                    r.update(args)
                    r.update(extra)
                    r['initial']=p.motion_slot-1
                    if p.motion_native:r.update(project_format='animator',timeline=json.loads(p.motion_steps))
                from .bridge.mcp_server import validate_tool
                validate_tool('qx_files',dict(action='animation',params={k:v for k,v in r.items() if k!='cmd'}))
            if r.get('cmd')=='day_cycle':
                if not context.active_object or context.active_object.get('qx_role')!='environment':raise ValueError('请先选中天色')
                sky=context.active_object['qx_id']
                h=float(p.day_hour)
                if r['action']=='shoot':r=dict(cmd='look',mode='atmosphere',view=p.photo_view,hour=h,sky=sky)
                else:
                    result=command(dict(r,id=sky,hour=h,sun=p.day_sun,cloud=p.day_cloud,weather=p.day_weather,lamps=p.day_lamps))
                    if result['operations']:command(result['operations'][0])
                    else:p.day_show=not p.day_show
                    p.status=result['message']
                    return {'FINISHED'}
            if r.get('cmd')=='read_grade':
                item=command(dict(cmd='texture_info'))['textures'][r['key']]
                p.grade_key=r['key']
                for k,v in item['settings'].items():setattr(p,'grade_'+k,v)
                p.status='已读入 '+p.grade_key
                return {'FINISHED'}
            if r.get('cmd') in ('atrium_plan','architect_plan','building_tools','anchor_mate'):
                from .bridge.api import call_tool
                from .bridge import panel as tool_panel
                from .bridge.routes import CONTRACTS
                key=r['cmd']
                fields={'atrium_plan':'atrium_json','architect_plan':'architect_json','building_tools':'building_tools_json',
                        'anchor_mate':'anchor_mate_json'}
                payload=json.loads(getattr(p,fields[key]))
                if key=='anchor_mate':
                    current=context.active_object
                    parent=payload.setdefault('parent',{})
                    if not parent.get('id') and not parent.get('geom'):
                        if not current or not current.get('qx_id'):raise ValueError('最后选中作为底座的工坊件')
                        parent['id']=current['qx_id']
                    if r.get('trial'):
                        child=payload.setdefault('child',{})
                        if not child.get('id'):
                            others=[o['qx_id'] for o in context.selected_objects if o.get('qx_id') and o['qx_id']!=parent.get('id')]
                            if len(others)!=1:raise ValueError('先选要移动的件，再按住 Shift 选底座')
                            child['id']=others[0]
                    else:payload.update(mode='inspect',all_anchors=True)
                if key=='architect_plan':
                    payload['mode']='build' if r.get('trial') else 'check'
                    if not r.get('trial'):payload.pop('blend',None)
                plan=call_tool(CONTRACTS[key]['tool'],dict(action=key,params=payload),'user')
                tool_panel.remember(key,plan)
                p.status=plan['message']
                if not r.get('trial'):return {'FINISHED'}
                if not plan.get('operations'):raise ValueError(p.status)
                r=dict(cmd='batch',operations=plan['operations'],preview_only=True)
            if r.get('cmd')=='reduce_plan':
                plan=command(r)
                if not plan['operations']:
                    p.status='无可省件 · '+str(plan.get('notes',[]))
                    return {'FINISHED'}
                r=dict(cmd='batch',operations=plan['operations'],preview_only=True)
            if r.get('cmd') in ('scene_plan','terrain_plan','terrain_brush'):
                preview=r.pop('trial',False)
                if r['cmd']=='scene_plan':
                    r.update(idea=p.layout_text,options=json.loads(p.layout_json))
                    if p.layout_replace:
                        doc=live.read(context.scene)
                        part=doc.parts.get(context.active_object.get('qx_id')) if context.active_object else None
                        tag=part and part.params.get('qx_scene',{}).get('layout')
                        if not tag:raise ValueError('请选中原来文字搭景生成的任一件')
                        r['options']['replace_ids']=[o.uid for o in doc.active_parts() if o.params.get('qx_scene',{}).get('layout')==tag]
                elif r['cmd']=='terrain_plan':r['path']=bpy.path.abspath(p.land_path)
                plan=command(r)
                if not preview:
                    saved=dict(r['options'],plan=plan['plan'])
                    if p.layout_replace:saved.pop('replace_ids',None)
                    p.layout_json=json.dumps(saved,ensure_ascii=False)
                    p.status=str(plan.get('counts',{}))+' '+str(plan.get('notes',[]))
                    return {'FINISHED'}
                if not plan['operations']:raise ValueError(str(plan.get('notes','草案没有可用件')))
                r=dict(cmd='batch',operations=plan['operations'],preview_only=True)
            if r.get('cmd')=='compare_relief':
                from . import desk
                opts=invoke_button(context,'estimate')
                target=dict(cmd='look',source='assembly',mode='base',view=p.photo_view)
                if r.get('proposal'):
                    desk.assert_current(context,r['proposal'])
                    target['proposal']=r['proposal']
                first=command(dict(target,conversion=dict(opts,antiZFight=False)))
                r=dict(target,conversion=dict(opts,antiZFight=True),before=first['picture'])
            result=command(r)
            if r['cmd']=='animation':
                if result.get('project_format')=='animator':
                    p.motion_native=True
                    if result.get('project_path') or opening:p.motion_steps='[]'
                if 'edits' in result:
                    p.motion_native=False
                    if result.get('source_path'):p.motion_path=result['source_path']
                    edits=dict(result['edits'])
                    p.motion_slot=edits.pop('initial',0)+1
                    p.motion_extra=json.dumps({k:edits.pop(k) for k in ('paths','retarget','auto_keys') if k in edits},ensure_ascii=False)
                    p.motion_data=json.dumps(edits,ensure_ascii=False)
                if result.get('project_path'):p.motion_file=result['project_path']
            if r['cmd']=='sprite':
                result.setdefault('message',str(result.get('count'))+' 件 · '+str(result.get('path',result.get('warnings',[]))))
            if r['cmd']=='editable_assembly':
                context.scene.qx.status=result['message']
                return {'FINISHED'}
            if r['cmd']=='batch' and 'plan' in locals() and result.get('proposal'):
                command(dict(cmd='show_trial',proposal=result['proposal']))
                result['message']='正在试摆 '+str(len(plan['operations']))+' 步 · '+str(plan.get('notes',[]))
                if 'saved' in plan:
                    result['message']=f"省 {plan['saved']} 件 · {plan['before']} → {plan['after']} · "+str(plan['removed'])[:100]
                    context.window_manager['qx_reduction']=json.dumps(dict(proposal=result['proposal'],removed=plan['removed'],changes=plan['changes'],notes=plan['notes']),ensure_ascii=False)
            if r['cmd'] in ('scene_glb','scene_style'):result['message']='已另存 '+result['path']
            from . import desk
            desk.remember(context,r,result)
            cmd=r['cmd']
            if cmd=='fit_space':
                p.fit_result=result['message']
            if cmd=='adjust_assembly' and r.get('reset') and result.get('proposal'):
                command(dict(cmd='show_trial',proposal=result['proposal']))
            if cmd in ('regenerate','adjust_assembly'):
                context.window_manager['qx_rebuild_conflict']=json.dumps(
                    [r,result.get('revision'),result.get('conflicts')] if result.get('conflicts') else [],ensure_ascii=False)
            if cmd=='query_nodes':
                context.window_manager['qx_matches']=json.dumps([r,result],ensure_ascii=False)
            if cmd=='rebase':
                context.window_manager['qx_conflicts']=json.dumps([r['proposal'],result['conflicts']] if result.get('conflicts') else [],ensure_ascii=False)
            if cmd in ('preview','accept','discard'):
                context.window_manager['qx_conflicts']='[]'
            if result.get('message'):
                msg=result['message']
                if cmd=='light_report':
                    context.window_manager['qx_lamps']=json.dumps([context.scene.get('qx_revision'),result],ensure_ascii=False)
                if cmd in ('collision_report','route','bearings'):
                    issues=[dict(label='、'.join(i.get('names') or []) or i.get('message',''),ids=i['ids'])
                            for i in result.get('issues',result.get('overlaps',[]))]
                    if cmd=='bearings':
                        issues.extend(dict(label=context.scene.get(live.LINKS,{})[k].name,ids=[k])
                                      for k,rows in result['items'].items() if any(not a['ok'] for a in rows))
                    if cmd=='collision_report':
                        for key,reason in [('missing_support','漏铺'),('wall_warnings','墙高或攀爬'),('unknown','缺模型')]:
                            issues.extend(dict(label=reason+' · '+context.scene.get(live.LINKS,{})[k].name,ids=[k]) for k in result[key])
                    context.window_manager['qx_collision_issues']=json.dumps(
                        [context.scene.get('qx_revision'),issues],ensure_ascii=False)
            elif cmd=='catalog_search':
                context.window_manager['qx_results']=json.dumps(result,ensure_ascii=False)
                msg=f"找到 {result['totalMatched']} 件"
            elif cmd=='import_gia':
                p.mode='preserve'
                p.only_selected=False
                p.path=''
                msg=f"读入 {result['count']} 件，原始记录已保留"
            elif cmd in ('export','preflight'):
                msg=f"{result['count']} 件 · {result['groups']} 根 · {result['colors']} 色 · {result['size_bytes']:,} 字节"
                if result['lights'] or result['environments']:
                    msg+=f" · {result['lights']} 盏灯 · {result['environments']} 套天色"
                if result['warnings']:
                    msg+=' · '+result['warnings'][0]
                if cmd=='export':
                    p.path=result['path']
                    msg=f"已导出 {msg}"
            elif cmd=='verify':
                msg=(f"原模型最大偏差 {result['geometry']['max_vertex_error_mm']:.5f} 毫米"
                     if result.get('checked') else result.get('reason','缺少原件，未核对完整'))
                if result.get('antiZFight',{}).get('checked') and 'after' in result['antiZFight']:msg+=f" · 回读异色重叠 {result['antiZFight']['after']} 处"
                elif result.get('antiZFight',{}).get('warning'):msg+=' · '+result['antiZFight']['warning']
            elif cmd=='sync':
                msg=f"版本 {result['revision']} · 识别 {len(result['changes'])} 处变化"
            elif cmd=='info':
                q=result['part']
                p.size=q['size']
                p.color=colors.rgba(q['appearance'].get('color') or '#FFFFFF')[:3]
                p.collision=q['collision']
                p.climbable=q['climbable']
                p.group=q['export_group']
                p.visible=q['model_visible']
                p.distant=str(q['out_of_range_display_mode'])
                p.run_far=q['enable_out_of_range_run']
                app=q['appearance']
                p.strength,p.metallic,p.smooth=app['color_strength'],app['metallic'],app['smoothness']
                p.finish=str(app['fill_material']) if app['fill_material'] in (6710,6711) else '0'
                p.blend='multiply' if app['blend_mode']==6701 else 'override'
                p.finish_mode='add' if app['finish_mode']==6721 else 'override'
                p.use_color=app['custom_color_enabled']
                p.use_finish=app['custom_finish_enabled']
                for key in ('override_decor_color','override_decor_material','override_decor_finish'):
                    setattr(p,key,app[key])
                val=q['params']
                if q['kind']=='light' or context.active_object and context.active_object.type=='LIGHT':
                    if val.get('kind') not in ('point','spot'):raise ValueError('千星只有点灯和聚光灯')
                    p.enabled=val.get('enabled',True)
                    p.lamp,p.radius,p.intensity=val['kind'],val['radius'],val['intensity']
                    p.distance,p.angle=val['draw_distance'],val.get('angle',60.)
                if q['kind']=='environment':
                    p.hour,p.stars,p.milky,p.clouds=val['hour'],val['stars'],val['milky_way'],val['clouds']
                    for k in ('star_density','star_intensity','milky_intensity','cloud_intensity','follows_clock','applies_at_start'):
                        setattr(p,k,val[k])
                msg=q['name']
            elif cmd in ('connect','disconnect'):
                msg="已开启本机连接" if result['connected'] else "已断开本机连接"
            else:
                msg=f"已更新 {result.get('count',0)} 件" if 'count' in result else "已执行"
            p.status=msg
            self.report({'INFO'},msg)
            return {'FINISHED'}
        except Exception as e:
            p.status=str(e)
            if 'r' in locals() and isinstance(r,dict) and r.get('cmd')=='fit_space':p.fit_result=p.status
            self.report({'ERROR'},p.status)
            return {'CANCELLED'}

def button(layout,text,action,icon='NONE'):
    op=layout.operator('qx.execute',text=text,icon=icon)
    if isinstance(action,dict):
        op.payload=json.dumps(action,ensure_ascii=False)
    else:
        op.action=action
    return op

class QX_OT_picture(bpy.types.Operator):
    bl_idname='qx.picture'
    bl_label='在新窗口查看渲染'
    path:StringProperty(options={'SKIP_SAVE'})

    def execute(self,context):
        from .config import checked_path
        try:
            if self.path.startswith('art://'):
                from .workart.archive import source_path,RASTER
                path=source_path(self.path[6:])
                if path is None:
                    self.report({'INFO'},'本机未找到这份旧作品，已跳过')
                    return {'CANCELLED'}
                if path.suffix.lower() not in RASTER:raise ValueError('请选择本地配图')
            else:
                path=checked_path(self.path,{'.png','.jpg','.jpeg','.webp'})
            if bpy.app.background or not context.window:
                raise ValueError('打开图片需要 Blender 窗口')
            original={x.as_pointer() for x in context.window_manager.windows}
            bpy.ops.wm.window_new()
            created=next((x for x in context.window_manager.windows if x.as_pointer() not in original),None)
            if not created:raise ValueError('无法新建看图窗口')
            area=max(created.screen.areas,key=lambda a:a.width*a.height)
            with context.temp_override(window=created,area=area):
                area.type='IMAGE_EDITOR'
                area.spaces.active.image=bpy.data.images.load(str(path),check_existing=True)
            return {'FINISHED'}
        except (ValueError,RuntimeError) as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


class QX_PT_workbench(bpy.types.Panel):
    bl_label="千星工坊"
    bl_idname="QX_PT_workbench"
    bl_space_type="VIEW_3D"
    bl_region_type="UI"
    bl_category="千星工坊"
    bl_order=0
    def draw(self,context):
        layout=self.layout
        p=context.scene.qx
        from . import desk
        desk.top(context,layout,p,button,dependency_status['issues'])
        from .bridge import jobs
        tasks=[j for j in jobs.recent(120) if j.get('tool')=='compute_async']
        for job in [j for j in tasks if j['state']=='running'] or tasks[:1]:
            if job.get('kind')=='physics' and (job['state']=='completed' or
                    job['state']=='running' and p.page=='LIB' and context.scene.qx_assets.layout_options
                    and context.scene.qx_assets.kind=='physics'):continue
            row=layout.row(align=True)
            row.label(text=str(round(job['progress']*100))+'% · '+job['message'][:18])
            if job['state']=='running':button(row,'取消',dict(cmd='job_cancel',job=job['job']))
            elif job['state']=='completed':button(row,'查看结果',dict(cmd='job_status',job=job['job'],includeImage=False))
        offers=proposals.all_for(context.scene)
        if offers:
            from .project import editorial
            if len(offers)>1:
                layout.label(text=f'有 {len(offers)} 份提案 · 当前 {offers[0].token[-6:]}')
            for pending in offers:
                if getattr(pending,'action','') in ('asset_place','asset_layout'):
                    showing=context.scene.get('qx_trial_token')==pending.token
                    title=('画面中 · ' if showing else '切换试摆 · ')+pending.token[-6:]
                    button(layout,title,dict(cmd='show_trial',proposal=pending.token))
                elif len(offers)>1:
                    title=pending.token[-6:]+' · '+pending.summary[:12]
                    if pending is offers[0]:layout.label(text='当前 · '+title)
                    else:button(layout,'切换到 · '+title,dict(cmd='choose_proposal',proposal=pending.token))
            editorial.panel(layout,context,offers[0],button)
            try:
                estimate=invoke_button(context,'estimate')
                row=layout.row(align=True)
                button(row,'估这份',dict(estimate,proposal=offers[0].token))
                button(row,'看这份拼装',dict(cmd='look',source='assembly',proposal=offers[0].token,
                       mode='base',view=p.photo_view,paired=True,conversion=estimate))
            except ValueError as exc:layout.label(text=str(exc),icon='INFO')
            if offers[0].actor!='user':
                button(layout,'仅授权助手采用这次试改',dict(cmd='allow_adopt',proposal=offers[0].token,digest=offers[0].request_hash))
            if context.scene.get('qx_trial_token') is None and getattr(offers[0],'action','') not in ('asset_place','asset_layout'):
                button(layout,'看试改效果',dict(cmd='look',source='proposal',proposal=offers[0].token,mode='base',view=p.photo_view))
        if p.page=='EDIT':pass
        elif p.page=='FORM':
            layout.prop(p,'kind')
            layout.prop(p,'name')
            layout.prop(p,'size')
            layout.prop(p,'color')
            row=layout.row()
            row.scale_y=1.35
            button(row,'在光标处添加','create','ADD')
            col=layout.box()
            col.label(text='修改选中零件',icon='RESTRICT_SELECT_OFF')
            button(col,'读入当前尺寸和颜色','info','EYEDROPPER')
            row=col.row(align=True)
            button(row,'改尺寸','edit')
            button(row,'上色','color')
            if p.kind.startswith('wire_'):
                col.label(text="线粗未知，只核对外框",icon='INFO')
                col.prop(p,'frame')
                col.prop(p,'frame_axis')
                col.label(text='尺寸为宽、高、框前后间距')
                button(col,'在光标处压扁成框','frame')
            from .project import linked,assembly,variants,limits
            limits.draw(layout,context,button)
            linked.draw(layout,context,button)
            assembly.draw(layout,context,button)
            from .modeling import recipes
            recipes.draw(layout,context,button)
            variants.draw(layout,context,button)
            blender_groups.draw(layout,context)
            picking.draw(layout,context)
        elif p.page=='LIB':pass
        elif p.page=='ART':
            layout.prop(p,'color')
            button(layout,'给选中件上色','color','COLOR')
            button(layout,'读入选中件属性','info','EYEDROPPER')
            row=layout.row(align=True)
            row.prop(p,'use_color')
            row.prop(p,'blend',text='')
            row.prop(p,'strength',text='')
            layout.prop(p,'finish')
            row=layout.row(align=True)
            row.prop(p,'use_finish')
            row.prop(p,'finish_mode',text='')
            row=layout.row(align=True)
            row.prop(p,'metallic')
            row.prop(p,'smooth')
            box=layout.box()
            box.label(text='根件覆盖子件')
            row=box.row(align=True)
            for key in ('override_decor_color','override_decor_material','override_decor_finish'):
                row.prop(p,key)
            button(layout,'应用颜色和表面','finish','MATERIAL')
            layout.prop(p,'show_light',icon='TRIA_DOWN' if p.show_light else 'TRIA_RIGHT',emboss=False)
            if p.show_light:
                box=layout.box()
                box.prop(p,'lamp',expand=True)
                row=box.row(align=True)
                row.prop(p,'radius')
                row.prop(p,'intensity')
                if p.lamp=='spot':box.prop(p,'angle')
                row=box.row(align=True)
                row.prop(p,'enabled')
                row.prop(p,'distance')
                row=box.row(align=True)
                button(row,'光标处加灯','light','LIGHT')
                button(row,'改选中灯','light_update')
                box.prop(p,'hour',slider=True)
                row=box.row(align=True)
                for key in ('stars','milky','clouds'): row.prop(p,key)
                if p.stars:
                    row=box.row(align=True)
                    row.prop(p,'star_density')
                    row.prop(p,'star_intensity')
                if p.milky:box.prop(p,'milky_intensity')
                if p.clouds:box.prop(p,'cloud_intensity')
                row=box.row(align=True)
                row.prop(p,'follows_clock')
                row.prop(p,'applies_at_start')
                row=box.row(align=True)
                button(row,'新天色挂全灯','environment','WORLD')
                button(row,'改选中天色','sky_update')
                box.label(text='选中灯，再选天色')
                row=box.row(align=True)
                for key,title in (('add','挂入'),('remove','移出'),('set','替换')):
                    button(row,title,dict(cmd='light_links',mode=key))
                button(box,'检查灯具和天色','light_report','VIEWZOOM')
                box.prop(p,'day_more',emboss=False,icon='TRIA_DOWN' if p.day_more else 'TRIA_RIGHT')
                if p.day_more:
                    from .extra_panel import draw_day
                    draw_day(context,box.box(),p,button)
                rev,data=json.loads(context.window_manager.get('qx_lamps','[0,{}]'))
                if rev==context.scene.get('qx_revision'):
                    rows={(i['id'],i['name']):i['reason'] for i in data.get('warnings',[])}
                    for sky in data.get('environments',[]):
                        button(box,sky['name']+' · '+str(len(sky['light_ids']))+' 盏',dict(cmd='select',ids=[sky['id']]),'WORLD')
                    for item in data.get('luminous',[]):
                        button(box,item['name']+' · '+item['status'],dict(cmd='select',ids=[item['id']]+item['nearby']),'LIGHT')
                        if item['nearby']:box.label(text=item['message'],icon='ERROR')
                    for reason in dict.fromkeys(rows.values()):
                        box.label(text=reason,icon='INFO')
            layout.prop(p,'view_mode')
            row=layout.row(align=True)
            button(row,'拍原稿',dict(cmd='render_views',mode=p.view_mode),'RENDER_STILL')
            button(row,'拍千星文件',dict(cmd='render_views',source='gia',mode=p.view_mode),'FILE_REFRESH')
            from .preview.recent import latest
            if path:=latest(p):
                op=layout.operator('qx.picture',text='打开本次看图',icon='IMAGE_DATA')
                op.path=path
        elif p.page=='CHECK':
            layout.prop(p,'budget')
            layout.prop(p,'only_selected')
            button(layout,'检查件数和原模型','preflight','VIEWZOOM')
            button(layout,'识别手改','sync','FILE_REFRESH')
            button(layout,'在光标处建校准场','calibration','ORIENTATION_GLOBAL')
            overlay.draw(layout,context,button)
            rev,issues=json.loads(context.window_manager.get('qx_collision_issues','[0, []]'))
            if issues and rev==context.scene.get('qx_revision'):
                for i in issues[:12]:
                    if i['ids']:button(layout,i['label'][:32],dict(cmd='select',ids=i['ids']),'RESTRICT_SELECT_OFF')
                    else:layout.label(text=i['label'][:32],icon='ERROR')
        else:
            layout.prop(p,'mode',text='')
            layout.prop(p,'only_selected')
            layout.prop(p,'path',text='')
            if not p.path:
                layout.label(text='默认存入千星工坊的「导出」')
            button(layout,'读入 GIA 或 ZIP','import_gia','IMPORT')
            migrate.draw(layout,context)
            file_tools.draw(layout,context)
            if p.mode in ('grouped_hosts','prefab','dynamic_auto_assemble'):
                if p.mode!='prefab':layout.prop(p,'division')
                layout.prop(p,'root')
            layout.prop(p,'expanded',icon='TRIA_DOWN' if p.expanded else 'TRIA_RIGHT',emboss=False)
            if p.expanded:
                box=layout.box()
                button(box,'读入选中件属性','info','EYEDROPPER')
                row=box.row(align=True)
                row.prop(p,'group',text='')
                button(row,'改组','set_group')
                row=box.row()
                row.prop(p,'collision')
                row.prop(p,'climbable')
                button(box,'应用碰撞和攀爬','collision')
                box.prop(p,'visible')
                box.prop(p,'distant')
                box.prop(p,'run_far')
                button(box,'应用显示和运行','distance')
            row=layout.row()
            row.scale_y=1.4
            button(row,'导出千星文件','export','EXPORT')
            button(layout,'读回来核对原模型','verify','FILE_REFRESH')
            layout.label(text='没在游戏里看过',icon='INFO')
        from .extra_panel import draw
        draw(context,layout,p,button)
        from .desk import expire_scope,file_result
        stale_status='回读异色重叠' in p.status and not file_result(context)
        if p.status and not stale_status and not expire_scope(context,True):
            layout.separator()
            for i in range(0,min(160,len(p.status)),20):
                layout.label(text=p.status[i:i+20])
        row=layout.row(align=True)
        button(row,'撤一步','undo','LOOP_BACK')
        button(row,'重做','redo','LOOP_FORWARDS')
        recovery.draw(layout,context)

class QX_PT_history(bpy.types.Panel):
    bl_idname="QX_PT_history"
    bl_label="只撤某一步"
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='千星工坊'
    bl_options={'DEFAULT_CLOSED'}
    def draw(self,context):
        for op,label,who,undone in reversed(json.loads(context.scene.get('qx_steps','[]'))):
            row=self.layout.row(align=True)
            button(row,('我 · ' if who=='user' else 'AI · ')+label,dict(cmd='history_select',op_id=op),'RESTRICT_SELECT_OFF')
            button(row,"重做" if undone else "撤回",{'cmd':'redo' if undone else 'undo','op_id':op})

class QX_PT_ai(bpy.types.Panel):
    bl_idname='QX_PT_ai'
    bl_label='和 AI 一起改'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='千星工坊'
    bl_options={'DEFAULT_CLOSED'}
    def draw(self,context):
        layout=self.layout
        button(layout,'断开本机连接' if bridge._bridge else '开启本机连接',
               'disconnect' if bridge._bridge else 'connect','LINKED')
        bridge.draw(layout,context)
        from .project import editorial
        editorial.draw(layout,context,button)

from .io.sprite_engine import QX_OT_frame_import
classes=(QX_OT_frame_import,QX_MT_review,QX_Settings,QX_OT_piece_filter,QX_OT_execute,QX_OT_picture,QX_PT_workbench,QX_PT_history,QX_PT_ai)
def register():
    if hasattr(bpy.types.Scene,'qx'):
        if 'bl_rna' in QX_Settings.__dict__:return
        raise RuntimeError('发现已启用的旧工坊，请先停用旧插件再启用新工坊，旧工程不用删除')
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.qx=PointerProperty(type=QX_Settings)
    from .workart import panel as art_panel
    from .assets import controls,tumblify
    controls.register()
    tumblify.register()
    art_panel.register()
    overlay.register()
    blender_groups.register()
    file_tools.register()
    recovery.register()
    migrate.register()
    picking.register()
    from .preview import assembly as display
    from . import workshop
    from .modeling import recipes
    recipes.register()
    display.register()
    global dependency_status
    dependency_status=workshop.dependencies()
    bridge.register()

def unregister():
    from .modeling import variant_geometry
    variant_geometry.RUNNER.close()
    from .preview import assembly as display
    from .modeling import recipes
    recipes.unregister()
    display.unregister()
    bridge.unregister()
    proposals.clear()
    if hasattr(bpy.types.Scene,'qx'):
        from .workart import panel as art_panel
        from .assets import controls,tumblify
        tumblify.unregister()
        controls.unregister()
        art_panel.unregister()
        picking.unregister()
        migrate.unregister()
        recovery.unregister()
        file_tools.unregister()
        blender_groups.unregister()
        overlay.unregister()
        del bpy.types.Scene.qx
        for cls in reversed(classes):
            bpy.utils.unregister_class(cls)

def show():
    if bpy.app.background:
        return
    pref=bpy.context.preferences
    pref.view.language='zh_HANS'
    pref.view.use_translate_interface=True
    pref.view.use_translate_tooltips=True
    pref.view.show_splash=False
    attempts=0
    def focus():
        # Opening a .blend can leave bpy.context.window unset until the first event loop.
        # Changing region visibility in that state crashes ED_area_init in Blender 5.3.
        nonlocal attempts
        attempts+=1
        ready=False
        for win in bpy.context.window_manager.windows:
            if win.screen is None or win.workspace is None:
                continue
            for area in win.screen.areas:
                if area.type!='VIEW_3D':continue
                space=area.spaces.active
                viewport=next((r for r in area.regions if r.type=='WINDOW'),None)
                if not viewport or viewport.width<2:continue
                with bpy.context.temp_override(window=win,area=area,region=viewport):
                    if not space.show_region_ui:
                        space.show_region_ui=True
                    space.shading.color_type='MATERIAL'
                    space.shading.show_cavity=True
                    region=next((r for r in area.regions if r.type=='UI'),None)
                    if region and region.width>1 and hasattr(region,'active_panel_category'):
                        try:
                            region.active_panel_category='千星工坊'
                            ready=region.active_panel_category=='千星工坊'
                        except (AttributeError,RuntimeError,TypeError):pass
                    area.tag_redraw()
        return .2 if attempts<12 and not ready else None
    bpy.app.timers.register(focus,first_interval=.15)
