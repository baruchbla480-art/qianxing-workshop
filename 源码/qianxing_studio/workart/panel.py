"""资料页、作者偏好、机位复用、画面检查。本模块不执行参考程序。"""
import bpy
import json
import textwrap
from bpy.props import StringProperty, BoolProperty, IntProperty, PointerProperty, FloatProperty, FloatVectorProperty, EnumProperty
from . import archive
from ..project import live

class QX_Art(bpy.types.PropertyGroup):
    page: IntProperty(name='资料页',default=1,min=1)
    start: IntProperty(name='起始行',default=1,min=1)
    loss_page: IntProperty(name='变化点页',default=1,min=1)
    part: StringProperty(name='部位')
    reason: StringProperty(name='作者原话')
    like: BoolProperty(name='喜欢',default=True)
    confirm: BoolProperty(name='作者已明确表达')
    use_camera: BoolProperty(name='沿用记录的相机')
    use_before: BoolProperty(name='对照上次拍摄')
    source: EnumProperty(name='取景范围',items=[
        ('scene','原稿','排除隐藏件、量规和临时物体'),('visible','当前可见','看当前显示的试摆或拼装，不含辅助物'),
        ('export','导出范围','包括仅临时隐藏的导出件'),('assembly','原稿和拼装','对照实际转换结果'),
        ('proposal','当前试改','仅在临时场景拍摄当前提案')])
    location: FloatVectorProperty(name='相机位置',subtype='TRANSLATION',default=(0.,-6.,2.))
    rotation: FloatVectorProperty(name='相机角度',subtype='EULER',default=(1.35,0.,0.))
    lens: FloatProperty(name='横向焦距 mm',default=50.,min=1.,max=5000.)
    ortho: BoolProperty(name='正交相机')
    frame_width: FloatProperty(name='正交宽度',default=5.,min=.00001)
    width: IntProperty(name='图宽',default=640,min=256,max=4096)
    height: IntProperty(name='图高',default=640,min=4,max=4096)
    near: FloatProperty(name='近裁切',default=.0001,min=.000001,precision=6)
    far: FloatProperty(name='远裁切',default=1000.,min=.000001)
    fspy: StringProperty(name='选择工程',subtype='FILE_PATH',description='原始 fSpy 工程或相机参数 JSON')
    splat_guide: BoolProperty(name='软边拟合引导（需 Node）',default=False,description='为细节重新分配图元，保留二维拟合图对照。三维输出仍是实色片')
    splat_iterations: IntProperty(name='迭代次数',default=3000,min=1)
    splat_resolution: IntProperty(name='拟合分辨率',default=512,min=32)
    splat_redistribute: IntProperty(name='重新分配间隔',default=50,min=0)
    splat_reuse: StringProperty(name='续训旧稿 JSON',subtype='FILE_PATH',description='可留空。使用原图和已有 mw_splat 图元继续拟合，保留旧稿')
    fit_quality: EnumProperty(name='拟合质量',items=[('polish','精修','按可见色差细调一轮'),('fast','快速','跳过细调，沿用原方案')],default='polish')
    paint_collision: EnumProperty(name='碰撞',items=[('off','关闭','画片无碰撞'),('native','碰撞','独立静态件开启碰撞'),
        ('native_and_climb','碰撞和攀爬','独立静态件开启碰撞与攀爬')])
    from ..protocol.specs import PRIMITIVE_SPECS as _specs
    paint_primitive: EnumProperty(name='基础体',items=[(k,s['zh'],'按边界放置，非矩形会改变画面') for k,s in _specs.items()])
    raster_pixels: IntProperty(name='像素上限',min=1,max=4194304,default=4096)
    raster_filter: EnumProperty(name='缩图',items=[('nearest','最近邻',''),('box','区域平均',''),('bilinear','双线性',''),
        ('bicubic','双三次',''),('lanczos','兰索斯','')],default='lanczos')
    raster_palette: BoolProperty(name='限制颜色数')
    raster_colors: IntProperty(name='颜色上限',min=2,max=256,default=64)
    raster_merge: BoolProperty(name='合并近色矩形',default=True)
    raster_distance: IntProperty(name='颜色容差',min=0,max=255,default=0)
    raster_auto: BoolProperty(name='自动去边缘底色',description='从四边可见的最常见颜色开始，只清除四连通背景')
    raster_tolerance: IntProperty(name='去底容差',min=0,max=255)
    raster_alpha: IntProperty(name='透明阈值',min=1,max=256,default=1,description='透明度低于阈值留空，其余转为实色')
    candidates: IntProperty(name='拟合精度',default=96,min=1,description='每步比较的候选数。越大越慢')
    seed: IntProperty(name='随机种子',default=1,min=0)
    fit: StringProperty(name='模型点与图上点',description='JSON。landmarks_3d、landmarks_2d、image_size、init_pos，可加 init_rot_mat、init_focal_px 及复核点')
    context: StringProperty(name='适用条件',description='JSON，可填墙厚 wall_thickness_m 等')
    focus: BoolProperty(name='以活动件检查遮挡')
    ref_source: StringProperty(name='参考图出处')
    purpose: StringProperty(name='参考用途')
    painting: EnumProperty(name='按图创作',items=[('sign','分层招牌','独立平面逐色分层'),('flat','原色平铺','每块保留实际边界'),
        ('lines','线稿转细条','用骨架转成可编辑的条'),('fold','图片折画','立起上半幅、下半幅铺地'),
        ('ellipses','椭圆折画','按 type 16 折画清单和裁切坐标还原椭圆图层'),
        ('raster','像素栅格','用 MiliastraTools 缩图、调色和合并像素')])
    pattern_width: FloatProperty(name='画幅宽度（米）',default=4.,min=.0001,max=10000.)
    pattern_height: FloatProperty(name='画幅高度（0 随比例）',default=0.,min=0.,max=10000.)
    pattern_rotation: FloatVectorProperty(name='整体旋转（度）',size=3)
    pattern_root: BoolProperty(name='整体空根')
    pattern_grid: BoolProperty(name='像素尺寸对齐厘米')
    pattern_cache: BoolProperty(name='保存和复用栅格计划')
    pattern_block: EnumProperty(name='图案来源',items=[('image','普通图片',''),('front','方块正面首帧',''),('cube','方块六面（居中空根）','')])
    pattern_manifest: StringProperty(name='方块染色清单',subtype='FILE_PATH')
    pattern_bottom: BoolProperty(name='超预算只简化底面')
    pattern_mix: BoolProperty(name='混合椭圆、矩形和三角形')
    pattern_paper: BoolProperty(name='白板单独碰撞')
    picture_options: StringProperty(name='图画参数',default='{}',description='JSON。可填 canvas_width、thickness、crop、long_edge、fold_y、elevation_deg、stroke、color、protect、ink')

class QX_OT_art_argument(bpy.types.Operator):
    bl_idname='qx.art_argument'
    bl_label='读取对齐点或条件'
    action:StringProperty()
    def execute(self,ctx):
        a=ctx.scene.qx_art
        try:
            if self.action in ('cw_trial','cw_compare'):
                from .cw_panel import action
                return action(ctx,self.action)
            if self.action=='paint':
                p=ctx.scene.qx
                settings=json.loads(a.picture_options)
                if not isinstance(settings,dict):raise ValueError('更多参数请填写 JSON 对象')
                if a.paint_collision!='off':settings.setdefault('collision_mode',a.paint_collision)
                if a.pattern_width!=4.:settings.setdefault('canvas_width',a.pattern_width)
                if any(a.pattern_rotation):settings.setdefault('rotation',list(a.pattern_rotation))
                if a.pattern_root:settings.setdefault('empty_root',True)
                if a.painting=='lines' and a.pattern_paper:
                    settings.setdefault('backing',True)
                    settings.setdefault('backing_collision','native')
                if a.painting=='raster' and a.pattern_block!='image':settings.setdefault('block',a.pattern_block)
                if a.painting=='raster' and 'block' in settings:
                    if a.pattern_manifest:settings.setdefault('block_manifest',bpy.path.abspath(a.pattern_manifest))
                    if a.pattern_bottom and settings['block']=='cube':settings.setdefault('bottom_step','auto')
                if a.painting in ('raster','lines') and 'block' not in settings:settings.setdefault('primitive',a.paint_primitive)
                if a.painting=='raster' and 'block' not in settings:
                    if a.pattern_height:settings.setdefault('canvas_height',a.pattern_height)
                    if a.pattern_grid:settings.setdefault('grid_cm',True)
                    if a.pattern_cache:settings.setdefault('cache_plan',True)
                    raster=settings.setdefault('raster',{})
                    if not isinstance(raster,dict):raise ValueError('raster 需要 JSON 对象')
                    for key,value in dict(max_pixels=a.raster_pixels,resample_mode=a.raster_filter,
                            palette_enabled=a.raster_palette,palette_colors=a.raster_colors,
                            merge_rectangles=a.raster_merge,color_tolerance=a.raster_distance,
                            alpha_threshold=a.raster_alpha).items():
                        raster.setdefault(key,value)
                    if a.raster_auto and 'background_rgb' not in raster:
                        raster.setdefault('auto_background',True)
                        if raster['auto_background']:raster.setdefault('background_tolerance',a.raster_tolerance)
                if a.painting=='ellipses' and not p.reference.lower().endswith('.json'):
                    if a.pattern_mix:settings.setdefault('allowed_shapes',['circle','rect','triangle'])
                    settings.setdefault('candidates',a.candidates)
                    resume_guide=settings.get('splat',{})
                    resume=isinstance(resume_guide,dict) and (resume_guide.get('reuse') or a.splat_guide and a.splat_reuse)
                    if not resume or a.is_property_set('seed'):settings.setdefault('seed',a.seed)
                    settings.setdefault('refine_passes',1 if a.fit_quality=='polish' else 0)
                    if a.splat_guide:
                        guide=settings.setdefault('splat',{})
                        if not isinstance(guide,dict):raise ValueError('splat 需要 JSON 对象')
                        for key,field in [('iterations','splat_iterations'),('resolution','splat_resolution'),
                                          ('redistribute_every','splat_redistribute')]:
                            if not resume or a.is_property_set(field):guide.setdefault(key,getattr(a,field))
                        if a.splat_reuse:guide.setdefault('reuse',bpy.path.abspath(a.splat_reuse))
                request=dict(cmd='painting',mode=a.painting,options=settings,
                             position=list(ctx.scene.cursor.location),path=bpy.path.abspath(p.reference),
                             budget=p.budget,preview_only=True)
                return bpy.ops.qx.execute(payload=json.dumps(request,ensure_ascii=False))
            if self.action=='camera':
                if a.near>=a.far:raise ValueError('远裁切应大于近裁切')
                camera=dict(location=list(a.location),rotation=list(a.rotation),lens=a.lens,
                            width=a.width,height=a.height,clip_start=a.near,clip_end=a.far,
                            ortho_scale=a.frame_width if a.ortho else None)
                project=live.sync()[0].project_uid
                previous=_json(ctx.window_manager,'qx_art_camera',live.read(ctx.scene)).get('camera',{})
                if a.use_camera and not a.ortho:
                    for key in ('shift_x','shift_y'):
                        if key in previous:camera[key]=previous[key]
                ctx.window_manager['qx_art_camera']=json.dumps(dict(project=project,camera=camera,message='手调机位'))
                a.use_camera=True
                a.use_before=False
                return {'FINISHED'}
            if self.action=='fspy':
                if not a.fspy.strip():raise ValueError('请先选择 fSpy 工程')
                payload=dict(cmd='align_reference',options=dict(fspy=bpy.path.abspath(a.fspy)))
            elif self.action=='fit':
                payload=dict(cmd='align_reference',options=json.loads(a.fit))
            else:
                payload=dict(cmd='art_query',question=ctx.scene.qx.question,context=json.loads(a.context or '{}'),
                             limit=5,offset=(a.page-1)*5)
            return bpy.ops.qx.execute(payload=json.dumps(payload,ensure_ascii=False))
        except (ValueError,RuntimeError,TypeError) as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}

def register():
    bpy.utils.register_class(QX_Art)
    bpy.utils.register_class(QX_OT_art_argument)
    bpy.types.Scene.qx_art=PointerProperty(type=QX_Art)

def unregister():
    del bpy.types.Scene.qx_art
    bpy.utils.unregister_class(QX_OT_art_argument)
    bpy.utils.unregister_class(QX_Art)

def _lines(layout,text):
    for row in str(text).splitlines():
        for s in textwrap.wrap(row,20):
            layout.label(text=s,translate=False)

def _link(layout,button,key,line=1,label=''):
    item=archive.describe(key)
    if item['kind']=='missing':return
    if item['kind']=='image':
        op=layout.operator('qx.picture',text=label or key.split('/')[-1],icon='IMAGE_DATA')
        op.path='art://'+key
    else:
        button(layout,label or key.split('/')[-1],dict(cmd='art_query',document=key,start=line,lines=15),'TEXT')

def _json(wm,key,doc):
    item=json.loads(wm.get(key,'{}'))
    if not doc or item.get('project')!=doc.project_uid:return {}
    sc=bpy.context.scene
    if item.get('scene',sc.session_uid)!=sc.session_uid:return {}
    if item.get('proposal'):
        from ..project import proposals
        queue=proposals.all_for(sc)
        if not queue or queue[0].token!=item['proposal'] or item['revision']!=doc.revision:return {}
    if item.get('gia'):
        from ..io.receipts import chosen
        from ..preview.recent import stamp
        if chosen(doc)!=item['gia'] or item['revision']!=doc.revision:return {}
        try:
            if stamp(item['gia'])!=item['file_stamp']:return {}
        except OSError:return {}
    if item.get('view'):
        from ..preview.recent import visible_view
        if visible_view(sc)!=item['view']:return {}
    return item

def _adopt_camera(a,shot):
    from mathutils import Matrix,Vector
    a.location=shot['location']
    if 'rotation' in shot:a.rotation=shot['rotation']
    elif 'rotation_matrix' in shot:a.rotation=Matrix(shot['rotation_matrix']).to_euler()
    else:a.rotation=(Vector(shot['target'])-Vector(shot['location'])).to_track_quat('-Z','Y').to_euler()
    a.lens=shot['lens']
    a.ortho=bool(shot.get('ortho_scale'))
    if a.ortho:a.frame_width=shot['ortho_scale']
    a.near=shot.get('clip_start',.0001)
    a.far=shot.get('clip_end',1000.)
    a.width=shot['width']
    a.height=round(a.width*shot['height']/shot['width'])

def draw(context,layout,p,button):
    a=context.scene.qx_art
    wm=context.window_manager
    doc=live.read(context.scene) if live.KEY in context.scene else None
    memo=doc.settings.get('qx_notes',{}) if doc else {}
    advice=_json(wm,'qx_art_results',doc)
    shot=_json(wm,'qx_art_camera',doc)
    prior=_json(wm,'qx_art_photo',doc)
    section=_json(wm,'qx_art_page',doc)
    layout.prop(p,'reference')
    layout.prop(p,'photo_view')
    layout.prop(p,'hour')
    layout.prop(p,'compare_gia')
    if not p.compare_gia:layout.prop(a,'source')
    layout.prop(a,'focus')
    source='gia' if p.compare_gia else a.source
    if (prior.get('proposal') and source!='proposal') or (prior.get('gia') and source!='gia'):
        prior={}
    if shot:
        layout.prop(a,'use_camera')
        if a.use_camera and prior:
            layout.prop(a,'use_before')
    opts={}
    issue=''
    if a.context.strip():
        try:
            args=json.loads(a.context)
            if not isinstance(args,dict):raise ValueError()
            if 'crazyworld' not in args:opts['context']=args
        except ValueError:issue='检查适用条件需填 JSON 对象'
    if source=='proposal':
        from ..project import proposals
        queue=proposals.all_for(context.scene)
        if queue:
            opts['proposal']=queue[0].token
            _lines(layout,queue[0].summary+' · '+queue[0].token[-6:])
        else:issue='当前没有可拍的试改'
    if source=='assembly':
        from ..ui import invoke_button
        try:opts['conversion']=invoke_button(context,'estimate')
        except ValueError as exc:issue=str(exc)
    if issue:_lines(layout,issue)
    row=layout.row(align=True)
    row.enabled=not issue
    for mode,title in [('gray','灰模'),('base','本色'),('atmosphere','气氛')]:
        req=dict(cmd='look',mode=mode,view=p.photo_view,hour=p.hour,paired=source in ('gia','assembly'),
                 source=source,reference=bpy.path.abspath(p.reference) if p.reference and not p.reference.lower().endswith('.json') else '',**opts)
        if a.use_camera and shot:
            req['camera']=shot['camera']
            if a.use_before and prior:req['before']=prior['path']
        if a.focus and context.active_object:req['focus']=context.active_object.get('qx_id')
        button(row,title,req)
    from ..preview.recent import latest
    if path:=latest(p):layout.operator('qx.picture',text='查看本次拍摄').path=path
    h,b=layout.panel('QX_ART_PAINT',default_closed=True)
    h.label(text='把参考图做成招牌、线稿或折画')
    if b:
        b.prop(a,'painting')
        from_image=a.painting=='ellipses' and bool(p.reference) and not p.reference.lower().endswith('.json')
        if from_image:
            b.prop(p,'budget',text='图元数')
            b.prop(a,'fit_quality')
            b.prop(a,'candidates')
            b.prop(a,'seed')
        else:b.prop(p,'budget')
        if a.painting=='raster':
            b.prop(a,'raster_pixels')
            b.prop(a,'raster_filter')
            b.prop(a,'raster_palette')
            if a.raster_palette:b.prop(a,'raster_colors')
            b.prop(a,'raster_merge')
            if a.raster_merge:b.prop(a,'raster_distance')
            b.prop(a,'raster_auto')
            if a.raster_auto:b.prop(a,'raster_tolerance')
            b.prop(a,'raster_alpha')
        if a.painting in ('raster','lines'):b.prop(a,'paint_primitive')
        b.prop(a,'paint_collision')
        if a.paint_collision!='off':_lines(b,'请导出独立静态件。分组装饰物无法按单件保证碰撞。')
        _lines(b,'默认原图宽 4 米，画面沿 X 向右，Z 向上。折画以光标为折线中心。高级选项用 JSON。')
        if a.painting=='raster':_lines(b,'例如 {"raster":{"scan_strategy":"vertical_first"}}。要折画可另加 "fit_plane":"fold"。')
        elif a.painting=='lines':_lines(b,'例如 {"ink":"edge","operator":"Canny","stroke":0.01,"epsilon":0.5}')
        elif a.painting=='fold':_lines(b,'例如 {"fold_y":16,"elevation_deg":30}，行号从上往下。')
        else:_lines(b,'例如 {"canvas_width":2,"thickness":0.002}。椭圆折画可选图片或旧清单 JSON。')
        if from_image:
            h,extra=b.panel('QX_ART_EXTRA',default_closed=True)
            h.label(text='更多参数')
            if extra:
                extra.prop(a,'splat_guide')
                if a.splat_guide:
                    extra.prop(a,'splat_reuse')
                    extra.prop(a,'splat_iterations')
                    extra.prop(a,'splat_resolution')
                    extra.prop(a,'splat_redistribute')
                extra.prop(a,'picture_options')
                _lines(extra,'JSON 同名参数优先。可填 mask、refine_passes、allowed_shapes、fit_plane。')
        else:b.prop(a,'picture_options')
        if from_image or a.painting=='raster':
            tab,resume=b.panel('QX_ART_RESUME',default_closed=True)
            tab.label(text='续编旧稿')
            if resume:
                if from_image:
                    resume.prop(a,'splat_guide')
                    if a.splat_guide:
                        resume.prop(a,'splat_reuse',text='旧稿 JSON / CBOR')
                        resume.prop(a,'splat_iterations')
                        _lines(resume,'原工程选 current.cbor，参考图选同目录的 reference.png。工坊工程选生成的 JSON，用同一原图。')
                else:
                    resume.prop(a,'pattern_cache')
                    _lines(resume,'同一原图和参数可复用。更改原图或算法后重新算。')
        tab,params=b.panel('QX_ART_PATTERN',default_closed=True)
        tab.label(text='图案参数')
        if params:
            params.prop(a,'pattern_width')
            params.prop(a,'pattern_rotation')
            params.prop(a,'pattern_root')
            if from_image:params.prop(a,'pattern_mix')
            if a.painting=='lines':params.prop(a,'pattern_paper')
            if a.painting=='raster':
                params.prop(a,'pattern_block')
                if a.pattern_block=='image':
                    params.prop(a,'pattern_height')
                    params.prop(a,'pattern_grid')
                else:
                    params.prop(a,'pattern_manifest')
                    if a.pattern_block=='cube':params.prop(a,'pattern_bottom')
                    _lines(params,'参考图改选本机资源的 models 下的 JSON。方块按原图逐色生成，普通栅格参数不参与。')
        b.operator('qx.art_argument',text='在光标处试做 · 自动记住机位').action='paint'
        created=_json(wm,'qx_art_painting',doc)
        if created:
            info=created['result']
            soft=info.get('fit',{}).get('splat',{})
            if soft.get('project_path'):
                _lines(b,'可续编工程 '+soft['project_path'])
                _lines(b,'实际采用软边候选 '+str(soft['winners'])+' 件')
                b.operator('qx.picture',text='查看柔和叠色原稿').path=soft['picture']
            if info.get('block'):
                for face in info['block']['faces']:
                    _lines(b,f"{face['face']} · {face['pieces']} 件，改色或漏点 {face['changed']} 像素")
            _lines(b,f"上次试做 {info['count']} 件，画幅 {info['size']} · "+info['note'])
            for key in ('sampled','partial_alpha','changed_pixels','protected_pixels','changed_protected','planes','linework'):
                if info.get(key):_lines(b,key+' · '+json.dumps(info[key],ensure_ascii=False))
    head,body=layout.panel('QX_ART_FIT',default_closed=True)
    head.label(text='按图对齐与复看')
    if body:
        _lines(body,'填写 landmarks_3d、landmarks_2d、image_size、init_pos 的 JSON。图上点从左上角数像素，模型点用世界坐标。')
        body.prop(a,'fit')
        body.operator('qx.art_argument',text='按参考点算镜头').action='fit'
        body.prop(a,'fspy')
        body.operator('qx.art_argument',text='载入 fSpy 机位').action='fspy'
        if shot:_lines(body,shot.get('message','')+' · 焦距 '+str(round(shot['camera']['lens'],3))+' mm')
        _lines(body,'点不够时直接调机位。位置和角度是 Blender 世界坐标。确认后沿用到下一次拍摄。')
        for name in ('location','rotation','ortho','frame_width' if a.ortho else 'lens'):body.prop(a,name)
        row=body.row(align=True)
        row.prop(a,'width')
        row.prop(a,'height')
        row=body.row(align=True)
        row.prop(a,'near')
        row.prop(a,'far')
        body.operator('qx.art_argument',text='使用手调机位').action='camera'
    if prior:
        head,body=layout.panel('QX_ART_AUDIT',default_closed=True)
        head.label(text='上次拍摄的画面检查')
        if body:
            _lines(body,prior['note'])
            _lines(body,prior.get('message',''))
            audit=prior.get('audit',{})
            for line in audit.get('warnings',[]):_lines(body,line)
            for key,label in (('silhouette','轮廓'),('values','灰阶'),('visibility','遮挡'),('repetition','重复'),
                              ('cohesion','混搭'),('structure','结构'),('preferences','与作者偏好核对'),('limitations','适用范围'),('comparison','图像差异')):
                if key in audit:
                    h,b=body.panel('QX_ART_AUDIT_'+key,default_closed=True)
                    h.label(text=label)
                    if b:_lines(b,json.dumps(audit[key],ensure_ascii=False))
    layout.prop(p,'question')
    row=layout.row(align=True)
    row.prop(a,'page')
    row.operator('qx.art_argument',text='查美术做法').action='query'
    head,body=layout.panel('QX_ART_COND',default_closed=True)
    head.label(text='检查适用条件')
    if body:body.prop(a,'context')
    if section:
        item=section['document']
        box=layout.box()
        _lines(box,item['key'])
        if item.get('kind')=='missing':
            _lines(box,item['title'])
        elif 'content' in item:
            _lines(box,f"从第 {item['start']} 行起 · 共 {item['total_lines']} 行")
            _lines(box,item['content'])
            row=box.row(align=True)
            if item['start']>1:_link(row,button,item['key'],max(1,item['start']-15),'上页')
            if item.get('next_start'):_link(row,button,item['key'],item['next_start'],f"下页 · 余 {item['remaining_lines']} 行")
            row=box.row(align=True)
            row.prop(a,'start')
            _link(row,button,item['key'],a.start,'跳到')
        elif 'picture' in item:_link(box,button,item['key'])
        else:_lines(box,item['path'])
        if item['related']:
            h,b=layout.panel('QX_ART_LINKS',default_closed=False)
            h.label(text='配图、案例与相关原文')
            if b:
                for key in item['related']:_link(b,button,key,label='/'.join(key.split('/')[-2:]))
    if advice:
        _lines(layout,advice['message'])
        for item in advice.get('preferences',[]):_lines(layout,item['part']+(' 喜欢 ' if item['like'] else ' 不喜欢 ')+item['reason'])
        for item in advice.get('references',[]):
            _lines(layout,item['part']+' · '+item['purpose'])
            if item['path'] not in (advice.get('files',{}).get('foreground'),advice.get('files',{}).get('background')):
                layout.operator('qx.picture',text='查看参考图').path=item['path']
        for i,item in enumerate(advice['results']+advice.get('cases',[])):
            title=next((item[k] for k in ('name','title','topic','id') if k in item),'参考做法')
            h,b=layout.panel('QX_ART_CARD_'+str(i),default_closed=True)
            h.label(text=title)
            if b:
                for key,value in item.items():
                    _lines(b,key+' · '+(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)))
        for item in advice['sources']:
            _lines(layout,item['key'])
            _link(layout,button,item['key'],max(1,item.get('line',1)-3),'看原文或图 · '+item['title'][:10])
    layout.prop(p,'goal')
    button(layout,'写入作品备忘',dict(cmd='notes',changes={'goal':p.goal}))
    head,body=layout.panel('QX_ART_PREF',default_closed=True)
    head.label(text='作者偏好与作品参考图')
    if body:
        body.prop(a,'part')
        body.prop(a,'like')
        body.prop(a,'reason')
        body.prop(a,'confirm')
        prefs=memo.get('preferences',[])
        new=dict(part=a.part,like=a.like,reason=a.reason,confirmed=a.confirm)
        if a.confirm and a.part and a.reason:
            button(body,'添加偏好',dict(cmd='notes',changes={'preferences':prefs+[new]}))
        for i,row in enumerate(prefs):
            _lines(body,row['part']+(' 喜欢 ' if row['like'] else ' 不喜欢 ')+row['reason'])
            cell=body.row()
            button(cell,'移除',dict(cmd='notes',changes={'preferences':prefs[:i]+prefs[i+1:]}))
            if a.confirm and a.part and a.reason:
                button(cell,'替换此条',dict(cmd='notes',changes={'preferences':prefs[:i]+[new]+prefs[i+1:]}))
        refs=memo.get('references',[])
        body.prop(a,'ref_source')
        body.prop(a,'purpose')
        if a.part and p.reference and a.ref_source and a.purpose:
            ref=dict(part=a.part,source=a.ref_source,path=bpy.path.abspath(p.reference),purpose=a.purpose)
            button(body,'关联上方参考图',dict(cmd='notes',changes={'references':refs+[ref]}))
        for i,row in enumerate(refs):
            _lines(body,row['part']+' · '+row['source']+' · '+row['purpose'])
            body.operator('qx.picture',text='查看参考图').path=row['path']
            button(body,'移除关联',dict(cmd='notes',changes={'references':refs[:i]+refs[i+1:]}))

def draw_loss(layout,a,key,items):
    for i,item in enumerate(items):
        for line in item.get('notes',[]):_lines(layout,line)
        loss=item.get('loss')
        if not loss:
            if item.get('faces'):_lines(layout,'面序号 '+str(item['faces']))
            continue
        title=item.get('texture','贴图')
        points=loss.get('locations',[])
        _lines(layout,f"{title} · 合色 {loss['changed_pixels']} 像素 · 透明 {loss['alpha_pixels']} · 已保护 {loss.get('protected_pixels',0)}")
        head,body=layout.panel(f'QX_ART_LOSS_{key}_{i}',default_closed=True)
        head.label(text=f'实际变化位置 · {len(points)} 处')
        if not body:continue
        if 'original' in loss:
            info=loss['original']
            _lines(body,f"原图 {info['pixels']} 像素，模型用到 {loss['used_pixels']}，留空 {loss['cutout_pixels']}，转成实片 {loss['converted_pixels']}。")
            _lines(body,f"变化 {loss['loss_pixels']} 像素，涉及表面 {loss['lost_surface_area']:.6g} 平方米。")
            if item.get('uv_layer'):_lines(body,'贴图坐标层 '+item['uv_layer'])
        for note in loss.get('notes',[]):_lines(body,note)
        _lines(body,f"最大色差 {loss['max_rgb_error']} · 细线加权均差 {loss.get('weighted_rgb_error','—')}")
        for title,n in loss.get('issue_pixels',{}).items():
            if n:_lines(body,title+' · '+str(n))
        if points:
            pages=(len(points)+4)//5
            j=(min(a.loss_page,pages)-1)*5
            body.prop(a,'loss_page',text='变化点页 / '+str(pages))
            for point in points[j:j+5]:
                box=body.box()
                _lines(box,f"面 {point.get('polygon',point['face'])} · "+'，'.join(point.get('issues',['颜色变化'])))
                _lines(box,f"{point.get('before','')} → {point.get('after') or '留空'} · 像素 {point['pixel']}")
                if 'before_alpha' in point and point['before_alpha']!=point['after_alpha']:
                    _lines(box,f"不透明度 {point['before_alpha']:.3f} → {point['after_alpha']:.0f}")
                _lines(box,'输出坐标（米） '+str([round(x,5) for x in point['point']]))
                if point.get('outputs'):_lines(box,'对应输出件 '+'、'.join(point['outputs']))
                if point.get('file_outputs'):
                    _lines(box,'文件编号 '+'、'.join(str(r['guid']) for r in point['file_outputs']))
                _lines(box,'UV '+str([round(x,5) for x in point.get('uv',[])]))

def remember(ctx,r,result):
    cmd=r['cmd']
    if cmd in ('accept','discard') and ctx.scene.qx_art.source=='proposal':
        from ..project import proposals
        if not proposals.all_for(ctx.scene):
            ctx.scene.qx_art.source='scene'
    if cmd not in ('look','art_query','align_reference','notes','painting'):return
    project=live.read(ctx.scene).project_uid
    def remember_as(k,**kw):
        ctx.window_manager['qx_art_'+k]=json.dumps(dict(kw,project=project,scene=ctx.scene.session_uid),ensure_ascii=False)
    if cmd=='art_query':
        if 'document' in result:remember_as('page',document=result['document'])
        elif 'qx_art_page' in ctx.window_manager:del ctx.window_manager['qx_art_page']
        if 'document' not in r:
            values={k:result[k] for k in ('message','results','cases','preferences','references','sources','files') if k in result}
            if result.get('operations') and r.get('context',{}).get('crazyworld',{}).get('mode') in ('build','voxel'):
                values.update(operations=result['operations'],revision=result['revision'],cw_context=r['context'])
            remember_as('results',**values)
    if cmd=='align_reference':
        _adopt_camera(ctx.scene.qx_art,result['camera'])
        if result.get('project_type')=='fSpy':
            if result.get('reference'):ctx.scene.qx.reference=result['reference']
            remember_as('camera',camera=result['camera'],message=result['note'])
        else:remember_as('camera',camera=result['camera'],message=f"点误差 {result['final_rms_px']} px · "+result['note'])
        ctx.scene.qx_art.use_camera=result['ok']
        ctx.scene.qx_art.use_before=False
    if cmd=='painting':
        a=ctx.scene.qx_art
        shot=result['painting']['camera']
        _adopt_camera(a,shot)
        identity=dict(proposal=result.get('proposal'),revision=live.read(ctx.scene).revision)
        if identity['proposal']:
            from ..project import proposals
            proposals.choose(ctx.scene,identity['proposal'])
        remember_as('painting',result=result['painting'],**identity)
        remember_as('camera',camera=shot,message='图画主机位',**identity)
        a.use_camera=True
        a.use_before=False
        a.source='proposal' if result.get('proposal') else 'scene'
        ctx.scene.qx.compare_gia=False
    if cmd=='look':
        _adopt_camera(ctx.scene.qx_art,next(iter(result['cameras'].values())))
        from ..preview.recent import stamp,visible_view
        source=result.get('source',r.get('source','scene'))
        file=result.get('checked_file')
        identity=dict(proposal=result.get('proposal'),revision=result['revision'],gia=file,
                      file_stamp=stamp(file) if file else None,source=source,
                      view=visible_view(ctx.scene) if source=='visible' else None)
        remember_as('camera',camera=next(iter(result['cameras'].values())),message='上次拍摄机位',**identity)
        remember_as('photo',path=result.get('single_image') or result['images'][0],note=result['note'],message=result.get('message',''),audit=result.get('audit',{}),**identity)
    if cmd=='notes' and 'preferences' in r.get('changes',{}):
        ctx.scene.qx_art.confirm=False
