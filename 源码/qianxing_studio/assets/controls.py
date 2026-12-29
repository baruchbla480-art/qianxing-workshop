"""本机素材面板。改稿统一进入 qx.execute，拖动期间不创建或移动真实对象。
视口托盘交互移植自疯狂世界 scripts/blender_editor_drag.py (GPL-3.0)，参见 reference。
"""
import json,textwrap
from pathlib import Path
import bpy
from bpy.props import (StringProperty,IntProperty,FloatProperty,FloatVectorProperty,EnumProperty,BoolProperty,PointerProperty)
from ..project import live,colors
from . import native,collections


class QX_AssetFilters(bpy.types.PropertyGroup):
    strict:BoolProperty(name='只看全部命中',default=True,description='关闭后也列出只命中部分搜索词的结果，其他筛选仍然生效')
    reasons:BoolProperty(name='匹配原因',description='在每项下展开符合的字段、缺词、图片和尺寸依据')
    category:StringProperty(name='分类或标签')
    style:StringProperty(name='风格')
    region:StringProperty(name='地区',description='按名称、说明、内部名和标签查找，例如璃月')
    usage:StringProperty(name='用途',description='用途说明中每个词都要出现，空格分词')
    keyword:StringProperty(name='关键词',description='名称、说明或标签中每个词都要出现。也可填 role=wall、art-role=ridge、any=门|窗、max-height=5，空格隔开')
    shape_class:EnumProperty(name='实物轮廓',items=[('any','不限',''),('box','盒状',''),
        ('extruded_right_triangle','单坡',''),('extruded_isoceles','双坡',''),
        ('extruded_curve','弯曲截面',''),('freeform','自由形','')])
    version:StringProperty(name='版本')
    use_color:BoolProperty(name='按主色排序')
    color:FloatVectorProperty(name='主色',subtype='COLOR',size=3,min=0,max=1,default=(1.,.36,.04))
    minimum:FloatProperty(name='最长边至少',min=0,unit='LENGTH')
    maximum:FloatProperty(name='至多，0 不限',min=0,unit='LENGTH')
    sort:EnumProperty(name='排序',items=[('relevance','相关性',''),('name','名称',''),
                    ('size_asc','小件在前',''),('size_desc','大件在前','')])
    recent:BoolProperty(name='最近使用')
    shared:BoolProperty(name='跨作品收藏',description='展开时使用工作区的星标和最近记录，收起后仍用当前作品')
    shared_fav:BoolProperty(name='收藏')
    shared_recent:BoolProperty(name='最近使用')
    angles:BoolProperty(name='多角度比轮廓',description='与本机模型的正面、侧面和斜视比较轮廓。候选多时较慢，建议先输入关键词')
    status:EnumProperty(name='状态',items=[('all','全部',''),('ready','可用编号',''),
                     ('missing','未指定编号',''),('conflict','编号冲突',''),
                     ('bound','我指定的编号',''),('file_missing','缺少模型','')])
    reference_size:BoolProperty(name='找相近大小和比例')
    size:FloatVectorProperty(name='宽、深、高',subtype='XYZ',size=3,min=.0001,default=(1.,1.,1.))
    hide_primitives:BoolProperty(name='排除基础体')
    rotate:FloatProperty(name='旋转角度',description='单位度。墙面沿法线旋转，其余绕竖直轴')
    factor:FloatProperty(name='倍率',default=1.,min=.001)
    clearance:FloatProperty(name='与邻件留空',min=0.,unit='LENGTH')
    gap:FloatProperty(name='与表面留空',min=0.,unit='LENGTH')
    slope:EnumProperty(name='坡地',items=[('align_slope','顺坡贴地',''),('upright','保持直立','分别计算各脚间隙'),
                  ('upright_embed_all','直立全部落地','高处的脚可能埋入地面')])
    corner:BoolProperty(name='贴墙角')
    other:FloatVectorProperty(name='另一墙面法线',size=3,default=(1.,0.,0.))
    library:BoolProperty(name='本机目录与编号')
    current:StringProperty(name='目标素材')
    identity:StringProperty(options={'SKIP_SAVE'})
    socket_index:IntProperty(default=0,min=0,options={'SKIP_SAVE'})
    socket_page:IntProperty(name='挂点页',default=1,min=1,options={'SKIP_SAVE'})
    override:StringProperty(name='指定编号')
    layout_options:BoolProperty(name='沿路、区域和堆叠')
    kind:EnumProperty(name='排布',items=[('path','沿路',''),('region','区域',''),('drop','下落堆叠','保留朝向，按实际接触与受力逐件落座'),
        ('physics','物理下落','在副本里下落、碰撞和旋转，落稳后再决定是否采用')])
    collider:EnumProperty(name='碰撞体',items=[('hull','凸包','保留外轮廓，忽略凹陷'),
        ('box','长方体',''),('sphere','球体',''),('capsule','胶囊','沿最长局部轴'),
        ('cylinder','圆柱','沿最长局部轴'),('mesh','实物网格','用于凹面，复杂模型会较慢')])
    friction:FloatProperty(name='摩擦',default=.75,min=0,max=1)
    restitution:FloatProperty(name='弹性',default=.08,min=0,max=1)
    linear_damping:FloatProperty(name='移动阻尼',default=.08,min=0,max=1)
    angular_damping:FloatProperty(name='转动阻尼',default=.18,min=0,max=1)
    gravity:FloatProperty(name='重力加速度',default=9.81,min=.1,max=100,unit='ACCELERATION')
    margin:FloatProperty(name='碰撞余量',default=.0006,min=0,max=.05,precision=4,unit='LENGTH')
    seconds:FloatProperty(name='最后一件最多模拟几秒',default=8,min=.2,max=60)
    substeps:IntProperty(name='每帧子步数',default=8,min=1,max=64)
    iterations:IntProperty(name='求解迭代次数',default=20,min=1,max=100)
    settle_frames:IntProperty(name='连续稳定帧数',default=15,min=3,max=120)
    seed:IntProperty(name='随机种子',default=0,min=0)
    fill:BoolProperty(name='自动选点装筐',description='在指定容器上方投放所选件')
    jitter:FloatProperty(name='随机转角上限（度）',min=0,max=180)
    interval:FloatProperty(name='逐件释放间隔（秒）',min=0,max=10)
    bake:BoolProperty(name='另存下落动画',description='另存独立 .blend，不改变原稿')
    mount_rows:StringProperty(name='逐件贴合与挂点',default='[]',description='填 id、support、mode 的 JSON 数组，feet 脚底、slope 坡面、hang 悬挂。anchor 可选世界坐标')
    physics_more:BoolProperty(name='更多物理参数')
    use_stroke:BoolProperty(name='按路径投放',description='沿三维路径等距放置物件重心。坐标含投放高度')
    copies:IntProperty(name='每件发射副本数',min=0,max=400,default=0,
        description='0 为移动选中原件。大于 0 保留原件，按释放间隔投放副本。无路径或装筐时从三维游标处投放')
    frozen_ids:StringProperty(default='[]',options={'SKIP_SAVE'})
    use_magnet:BoolProperty(name='磁吸到游标',description='临时吸向三维游标，撤去吸力后重新检查落稳和承托')
    magnet_strength:FloatProperty(name='强度',min=.001,max=1000,default=20)
    magnet_damping:FloatProperty(name='阻尼',min=0,max=100,default=4,subtype='PERCENTAGE')
    drop_distance:FloatProperty(name='最多下落',default=100.,min=.001,unit='LENGTH')
    stability_margin:FloatProperty(name='承托安全余量',default=.001,min=0.,unit='LENGTH')
    container:PointerProperty(name='指定容器，可留空',type=bpy.types.Object)
    masses:StringProperty(name='相对质量',default='{}',description='按所选零件的稿内标识给出质量，留空时用实测几何估算')
    support_graph:StringProperty(name='支撑关系',default='',
        description='留空仍按高度堆叠。只选杯子，按唯一物体名或稿内编号填写 {"edges":[{"child":"杯子","parent":"托盘"}]}。'
                    '若要一起移动，再选中托盘并在同一对象内加 "moves":[{"id":"托盘","translation":[1,0,0],"yaw":90}]，单位米和度')
    spacing:FloatProperty(name='沿路间距',default=2.,min=.001,unit='LENGTH')
    exclusions:StringProperty(name='禁入多边形',default='[]',description='每个区域写成一圈 XY 坐标，留出门扇或拉椅所需位置')
    openings:StringProperty(name='留空里程',default='[]',description='沿路线量的起止米数，例如 [[2,3.5]]')
    layout_gap:FloatProperty(name='至少留空',default=.08,min=0.,unit='LENGTH')
    offset:FloatProperty(name='向左偏移',unit='LENGTH')
    distribution:EnumProperty(name='分布',default='grid',items=[
        ('grid','原网格','按原有网格试排'),
        ('scatter','连续散布','在多边形内按面积随机选点并检查避让'),
        ('circle','圆内散布','在圆内按面积随机选点并检查避让')])
    circle_center:FloatVectorProperty(name='圆心 XY',size=2,unit='LENGTH')
    circle_radius:FloatProperty(name='半径',default=2.,min=.001,unit='LENGTH')
    density:FloatProperty(name='密度',default=1.,min=.001,max=1.)


def sheet_request(ctx):
    p=ctx.scene.qx
    a=ctx.scene.qx_assets
    opts=dict(strict=a.strict,offset=(p.sheet_page-1)*30,favorites=p.only_fav,recent=a.recent,
              exclude_primitives=a.hide_primitives,category=a.category.strip(),style=a.style.strip(),
              status=a.status,sort=a.sort,version=a.version.strip(),min_size=a.minimum,max_size=a.maximum or None)
    for field,val in (('region',a.region),('use',a.usage),('keyword',a.keyword)):
        if val.strip():opts[field]=val.strip()
    if a.shape_class!='any':opts['shape_class']=a.shape_class
    if a.use_color:opts['color']=colors.hex_color(a.color)
    if a.reference_size:opts['target_size']=list(a.size)
    if a.shared:opts.update(shared=True,favorites=a.shared_fav,recent=a.shared_recent)
    if a.angles and p.reference:opts['angles']=True
    return dict(cmd='asset_sheet',query=p.query,image=bpy.path.abspath(p.reference) if p.reference else '',options=opts)


def request(ctx,row,*,ray=None,target=None):
    p=ctx.scene.qx
    a=ctx.scene.qx_assets
    opts=dict(clearance=a.clearance,gap=a.gap,identity=row['identity'])
    if not p.swap_selected or a.rotate:
        opts['rotation']=[0.,-a.rotate,0.] if p.placement=='wall' else [0.,0.,a.rotate]
    if not p.swap_selected or a.factor!=1.:opts['scale']=[a.factor]*3
    if p.placement in ('floor','stack'):opts['slope_mode']=a.slope
    if p.placement=='hang' and a.socket_index and row['identity']==a.identity:
        info=json.loads(ctx.window_manager.get('qx_asset_info','{}'))
        if info.get('identity')==a.identity:
            opts['anchor']=info['measurement']['sockets'][a.socket_index-1]
    if p.placement=='wall' and a.corner:opts['corner_normal']=list(a.other)
    if ray is not None:opts['ray']=ray
    elif p.placement=='hang' and p.beam_check:
        x,y,t=p.beam_size
        opts.update(beam_thickness=t,beam_axes=[[1,0,0],[0,1,0]],beam_limits=[[-x/2,x/2],[-y/2,y/2]])
    req=dict(cmd='asset_place',assetId=row['id'],mode=p.placement,options=opts,preview_only=True)
    if p.swap_selected:
        if not ctx.active_object or not ctx.active_object.get('qx_id'):raise ValueError('请先选中要替换的原件')
        req['id']=ctx.active_object['qx_id']
    if target is not None:req['target']=target
    elif ray is None and not p.swap_selected:req['target']=list(ctx.scene.cursor.location)
    return req


class QX_OT_asset_info(bpy.types.Operator):
    bl_idname='qx.asset_info'
    bl_label='实物与编号'
    asset:StringProperty()
    identity:StringProperty(options={'SKIP_SAVE'})
    def execute(self,context):
        from .. import command
        try:
            row=native.catalog().by_id[self.asset]
            if self.identity and self.identity!=row.get('identity'):raise ValueError('候选已变化，请重新查看编号拼图')
            a=context.scene.qx_assets
            a.current=self.asset
            a.identity=row['identity']
            a.socket_index=0
            a.socket_page=1
            a.override=str(row.get('templateId') or row.get('conflict') or '')
            info=dict(row)
            rows=json.loads(context.window_manager.get('qx_sheet','{}')).get('assets',[])
            result=next((x for x in rows if x.get('identity')==row['identity']),{})
            for key in ('matchedBy','missingWords','scoreParts','pictureSource','bestView','filterMatches','prefabFilters'):
                if key in result:info[key]=result[key]
            if not row.get('conflict') and not row.get('missing') and row.get('glb'):
                info['measurement']=command(dict(cmd='asset_measure',assetId=self.asset))
            try:info['originalImage']=str(native.catalog().thumb_path(row['id']))
            except (ValueError,OSError):pass
            context.window_manager['qx_asset_info']=json.dumps(info,ensure_ascii=False)
            a.library=True
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


class QX_OT_asset_review(bpy.types.Operator):
    bl_idname='qx.asset_review'
    bl_label='重看候选实物'
    similar:BoolProperty()
    def execute(self,context):
        try:
            info=json.loads(context.window_manager.get('qx_asset_info','{}'))
            row=native.catalog().by_id.get(info.get('id'))
            if not row or row.get('identity')!=info.get('identity'):raise ValueError('候选已变化，请重新查看拼图')
            if self.similar:
                opts=dict(similar_to=row['id'])
                req=dict(cmd='asset_sheet',options=opts)
                if info.get('originalImage'):req.update(image=info['originalImage'])
            else:req=dict(cmd='asset_sheet',options=dict(shortlist=[row['identity']],views=True))
            return bpy.ops.qx.execute(payload=json.dumps(req))
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


class QX_OT_asset_socket(bpy.types.Operator):
    bl_idname='qx.asset_socket'
    bl_label='选择这件素材的挂点'
    number:IntProperty(min=0)
    def execute(self,context):
        a=context.scene.qx_assets
        info=json.loads(context.window_manager.get('qx_asset_info','{}'))
        if info.get('identity')!=a.identity or not 0<=self.number<=len(info['measurement']['sockets']):
            self.report({'ERROR'},'挂点有变化，请重新测量')
            return {'CANCELLED'}
        a.socket_index=self.number
        return {'FINISHED'}


class QX_OT_asset_retry(bpy.types.Operator):
    bl_idname='qx.asset_retry'
    bl_label='改用建议的名称查找'
    word:StringProperty()
    def execute(self,context):
        context.scene.qx.query=self.word
        context.scene.qx.sheet_page=1
        return bpy.ops.qx.execute(action='sheet')


class QX_OT_asset_settings(bpy.types.Operator):
    bl_idname='qx.asset_settings'
    bl_label='更新本机素材'
    operation:StringProperty()
    directory:StringProperty()
    binding:StringProperty()
    def execute(self,context):
        from .. import command
        try:
            a=context.scene.qx_assets
            req=dict(cmd='library_settings')
            if self.operation=='add':
                req['paths']=native._settings()['paths']+[bpy.path.abspath(context.scene.qx.library_path)]
            elif self.operation=='remove':
                req['paths']=[s for s in native._settings()['paths'] if s!=self.directory]
            elif self.operation=='clear':
                req['change']=dict(id=self.binding,template=None)
            elif self.operation in ('bind','unbind'):
                if self.operation=='bind' and not a.override.isdecimal():raise ValueError('请填入数字编号')
                req['change']=dict(id=a.current,identity=a.identity,template=int(a.override) if self.operation=='bind' else None)
            elif self.operation!='refresh':raise ValueError('未知目录操作')
            result=command(req)
            context.window_manager['qx_sheet']='{}'
            context.window_manager['qx_asset_info']='{}'
            context.scene.qx.status=result['message']
            self.report({'INFO'},result['message'])
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


def _support_graph(scene,text):
    """面板支持唯一物体名。转成稿内标识后交给与公开协议相同的支撑链校验和试排。"""
    def read_pairs(rows):
        obj={}
        for key,value in rows:
            if key in obj:raise ValueError('支撑关系中字段重复 '+key)
            obj[key]=value
        return obj
    try:
        graph=json.loads(text,object_pairs_hook=read_pairs)
    except json.JSONDecodeError as exc:
        raise ValueError(f'支撑关系的 JSON 有误，请检查第 {exc.lineno} 行第 {exc.colno} 列') from exc
    if not isinstance(graph,dict) or not isinstance(graph.get('edges'),list) or not graph['edges']:
        raise ValueError('支撑关系需要含 child 和 parent 的 edges 列表，或留空使用普通堆叠')
    names={}
    for ob in scene.objects:
        uid=ob.get('qx_id')
        if uid and not ob.get('qx_shell') and not ob.get('qx_preview'):
            for alias in (uid,ob.name):names.setdefault(alias,set()).add(uid)
    for field,keys in (('edges',('child','parent')),('moves',('id',))):
        rows=graph.get(field,[])
        if not isinstance(rows,list):raise ValueError('支撑关系中的 '+field+' 需要列表')
        for row in rows:
            for key in keys:
                if not isinstance(row,dict) or not isinstance(row.get(key),str) or not row[key].strip():
                    raise ValueError('请在支撑关系的 '+field+' 中填写 '+key+' 名称或稿内编号')
                text_id=row[key]
                if key=='parent' and text_id=='floor':continue
                matches=names.get(text_id)
                if not matches:raise ValueError('支撑关系中找不到 '+text_id+'，请核对名称或稿内编号')
                if len(matches)!=1:raise ValueError('支撑关系中的名称或编号有歧义，请先改名 '+text_id)
                row[key]=next(iter(matches))
                if key=='parent' and row[key]=='floor':raise ValueError('支撑关系保留 floor 表示虚拟地面，请核对承托物编号')
    return graph


class QX_OT_drop_freeze(bpy.types.Operator):
    bl_idname='qx.drop_freeze'
    bl_label='冻结活动件'
    bl_description='仅在下一次及后续试排中固定此件。解冻后仍遵守原稿的锁'

    def execute(self,context):
        ob=context.active_object
        if not ob or not ob.get('qx_id') or not ob.select_get():
            self.report({'ERROR'},'请先选中一个工坊实物作为活动件')
            return {'CANCELLED'}
        a=context.scene.qx_assets
        ids=set(json.loads(a.frozen_ids))
        ids.intersection_update(o.get('qx_id') for o in context.scene.objects)
        ids.symmetric_difference_update({ob['qx_id']})
        a.frozen_ids=json.dumps(sorted(ids))
        return {'FINISHED'}


def drop_options(context,ids):
    a=context.scene.qx_assets
    opts={}
    frozen=set(json.loads(a.frozen_ids))
    if frozen.intersection(ids):opts['frozen']=[k for k in ids if k in frozen]
    if a.use_stroke:opts['stroke']=json.loads(context.scene.qx_spatial.points)
    if a.copies:
        opts['copies']=a.copies
        if not a.use_stroke and not a.fill:
            opts['stroke']=[list(context.scene.cursor.location)]
            if (len(ids)-len(opts.get('frozen',[])))*a.copies>1 and a.interval<1/30:
                raise ValueError('从同一点连续发射请设置逐件释放间隔，留出前一件下落的时间')
    if a.use_magnet:
        opts.update(magnet=list(context.scene.cursor.location),strength=a.magnet_strength,damping=a.magnet_damping)
    return opts


class QX_OT_asset_layout(bpy.types.Operator):
    bl_idname='qx.asset_layout'
    grab:StringProperty(options={'SKIP_SAVE'})
    bl_label='试排选中的物件'
    def execute(self,context):
        try:
            a=context.scene.qx_assets
            if a.kind in ('drop','physics'):
                opts=dict(max_drop=a.drop_distance,masses=json.loads(a.masses or '{}'))
                if a.kind=='drop':
                    opts['stability_margin']=a.stability_margin
                    if a.mount_rows.strip() and a.mount_rows.strip()!='[]':opts['mounts']=json.loads(a.mount_rows)
                    if a.support_graph.strip():opts['support_graph']=_support_graph(context.scene,a.support_graph)
                else:
                    from .physics import RANGES
                    # Blender 的浮点属性按单精度保存，0.05 米实际取回 0.050000000745…。
                    opts.update({field:min(high,max(low,getattr(a,field)))
                                 for field,(_,low,high) in RANGES.items() if field!='max_drop'})
                    opts.update(fill=a.fill,collider=a.collider,bake=a.bake)
                if a.container:
                    if not a.container.get('qx_id'):raise ValueError('请选择工坊原稿中的容器')
                    opts['container']=a.container['qx_id']
            else:
                opts=dict(yaw=a.rotate,exclusions=json.loads(a.exclusions),gap=a.layout_gap)
                if a.kind=='path':
                    opts.update(points=json.loads(context.scene.qx_spatial.points),spacing=a.spacing,
                                offset=a.offset,openings=json.loads(a.openings))
                else:
                    opts.update(density=a.density)
                    if a.distribution!='grid':opts.update(distribution=a.distribution,seed=a.seed)
                    if a.distribution=='circle':
                        opts.update(center=list(a.circle_center),radius=a.circle_radius)
                    else:
                        opts.update(polygon=[q[:2] for q in json.loads(context.scene.qx_spatial.points)])
            payload=dict(cmd='asset_layout',kind=a.kind,options=opts,preview_only=True,
                         ids=[o['qx_id'] for o in context.selected_objects if o.get('qx_id')])
            if a.kind=='physics':
                opts.update(drop_options(context,payload['ids']))
                if self.grab:opts['grab']=self.grab
                payload=dict(cmd='compute_async',request=payload)
            return bpy.ops.qx.execute(payload=json.dumps(payload))
        except json.JSONDecodeError as exc:
            self.report({'ERROR'},f'试排参数第 {exc.lineno} 行第 {exc.colno} 列格式有误，请检查坐标、禁区或质量的括号和逗号')
            return {'CANCELLED'}
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


def _draw(op):
    if bpy.context.region!=op.region:return
    import gpu,blf
    from gpu_extras.presets import draw_texture_2d
    gpu.state.blend_set('ALPHA')
    try:
        for i,row in enumerate(op.rows):
            x,y=op.corner(i)
            if op.images[i]:draw_texture_2d(gpu.texture.from_image(op.images[i]),(x,y),op.size,op.size)
            blf.size(0,13)
            blf.color(0,1,.9,.55,1)
            blf.position(0,x,y-16,0)
            blf.draw(0,f"{row['number']} {row['name'][:5]}")
        if op.drag is not None:
            x,y=op.xy
            if op.images[op.drag]:draw_texture_2d(gpu.texture.from_image(op.images[op.drag]),(x+14,y+14),56,56)
            blf.position(0,x+14,y-16,0)
            blf.draw(0,op.label)
    finally:gpu.state.blend_set('NONE')


class QX_OT_asset_drag(bpy.types.Operator):
    bl_idname='qx.asset_drag'
    bl_label='拖到三维表面'
    bl_description='从上方托盘拖到实物，松开试摆。Shift 使用游标高度，Esc 取消'
    bl_options={'BLOCKING'}
    start:bpy.props.IntProperty(default=0)
    def corner(self,i):
        return self.left+i*(self.size+10),self.region.height-self.size-124
    def invoke(self,context,event):
        if context.area.type!='VIEW_3D' or context.mode!='OBJECT':
            self.report({'ERROR'},'请在三维窗口的物体模式拖动')
            return {'CANCELLED'}
        self.region=next(r for r in context.area.regions if r.type=='WINDOW')
        rows=json.loads(context.window_manager.get('qx_sheet','{}')).get('assets',[])
        self.rows=[r for r in rows[self.start:self.start+6] if r.get('exportable')]
        if not self.rows:
            self.report({'WARNING'},'这组没有可用编号')
            return {'CANCELLED'}
        self.left=max(78,12+sum(r.width for r in context.area.regions if r.type=='TOOLS'))
        width=self.region.width-sum(r.width for r in context.area.regions if r.type=='UI')-self.left-12
        self.size=min(95,width//len(self.rows)-10)
        if self.size<32 or self.region.height<270:
            self.report({'WARNING'},'请加宽视口再试')
            return {'CANCELLED'}
        self.images=[]
        for row in self.rows:
            try:
                im=bpy.data.images.load(str(native.catalog().thumb_path(row['id'])),check_existing=False)
            except (OSError,ValueError,RuntimeError):im=None
            self.images.append(im)
        self.handle=bpy.types.SpaceView3D.draw_handler_add(_draw,(self,),'WINDOW','POST_PIXEL')
        self.drag=None
        self.label=''
        context.area.header_text_set('从上方拖出素材 · 在实物上松开试摆 · Shift 游标平面 · Esc 取消')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}
    def cancel(self,context):
        if self.handle:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle,'WINDOW')
            self.handle=None
        for im in self.images:
            if im and not im.users:bpy.data.images.remove(im)
        self.images=[]
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()
    def modal(self,context,event):
        from bpy_extras import view3d_utils
        if event.type in ('RIGHTMOUSE','ESC','WINDOW_DEACTIVATE'):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type not in ('MOUSEMOVE','LEFTMOUSE','LEFT_SHIFT','RIGHT_SHIFT'):return {'RUNNING_MODAL'}
        try:
            x,y=self.xy=(event.mouse_x-self.region.x,event.mouse_y-self.region.y)
            if event.type=='LEFTMOUSE' and event.value=='PRESS':
                for i in range(len(self.rows)):
                    a,b=self.corner(i)
                    if a<=x<a+self.size and b-18<=y<b+self.size:self.drag=i
            if self.drag is not None:
                valid=0<=x<self.region.width and 0<=y<self.corner(0)[1]-18 and not any(
                    r.type=='UI' and r.width>1 and r.x<=event.mouse_x<r.x+r.width for r in context.area.regions)
                view=context.space_data.region_3d
                origin=view3d_utils.region_2d_to_origin_3d(self.region,view,self.xy)
                vector=view3d_utils.region_2d_to_vector_3d(self.region,view,self.xy)
                if event.shift:
                    cursor=context.scene.cursor.location
                    point=(origin+vector*((cursor.z-origin.z)/vector.z) if abs(vector.z)>1e-6 else
                           view3d_utils.region_2d_to_location_3d(self.region,view,self.xy,cursor))
                    ray=None
                else:
                    hit,point,*_=context.scene.ray_cast(context.evaluated_depsgraph_get(),origin,vector)
                    if not hit:valid=False
                    ray=dict(origin=list(origin),direction=list(vector))
                self.label='  '.join(f'{v:.2f}' for v in point) if valid else '请指向实物'
                if event.type=='LEFTMOUSE' and event.value=='RELEASE':
                    self.cancel(context)
                    if not valid:return {'CANCELLED'}
                    req=request(context,self.rows[self.drag],ray=ray,target=None if ray else list(point))
                    return bpy.ops.qx.execute(payload=json.dumps(req))
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as e:
            self.cancel(context)
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}


def _settings(box,ctx,p,a):
    box.prop(p,'library_path')
    row=box.row(align=True)
    row.operator('qx.asset_settings',text='添加本机库').operation='add'
    row.operator('qx.asset_settings',text='刷新').operation='refresh'
    try:settings=native._settings()
    except (ValueError,OSError) as e:
        box.label(text=str(e),icon='ERROR')
        return
    for path in settings['paths']:
        row=box.row(align=True)
        row.label(text=path)
        op=row.operator('qx.asset_settings',text='移除目录')
        op.operation='remove'
        op.directory=path
    for k,v in settings['overrides'].items():
        line=box.row(align=True)
        line.label(text=f'{k} → {v}')
        op=line.operator('qx.asset_settings',text='撤销')
        op.operation='clear'
        op.binding=k
    row=json.loads(ctx.window_manager.get('qx_asset_info','{}'))
    if not row:return
    box.label(text=row['name']+' · '+row['id'])
    box.label(text='原编号 '+str(row.get('originalTemplate') or '无'))
    if row.get('sameFileIds'):box.label(text='相同模型另有 '+ '、'.join(row['sameFileIds'][:4]))
    if row.get('missingWords'):box.label(text='缺词 '+'、'.join(row['missingWords']),icon='INFO')
    for term,fields in row.get('matchedBy',{}).items():
        box.label(text=term+' · '+'、'.join(fields))
    for section in ('filterMatches','prefabFilters'):
        for term,value in row.get(section,{}).items():box.label(text=f'{term} · {value}')
    if row.get('bestView'):box.label(text='最相似角度 '+str(row['bestView']))
    for key,value in row.get('scoreParts',{}).items():box.label(text=f'{key} {value:.3f}')
    if row.get('pictureSource'):box.label(text=row['pictureSource'])
    if row.get('originalImage'):
        box.operator('qx.picture',text='查看原图').path=row['originalImage']
    if row.get('identity'):
        box.operator('qx.asset_review',text='看实物三面').similar=False
        if row.get('dimensions'):box.operator('qx.asset_review',text='找相似件').similar=True
    if row.get('conflict'):box.label(text='同号不同形，暂停直出',icon='ERROR')
    for src in row.get('sources',[]):
        for line in textwrap.wrap(src['version']+' '+src['root'],28):
            box.label(text=line)
    for line in textwrap.wrap(row.get('desc',''),21):box.label(text=line)
    m=row.get('measurement')
    if m:
        box.label(text='宽深高  '+' × '.join(f'{x:.3f}' for x in m['size']))
        box.label(text='挂点  '+' / '.join(f'{x:.3f}' for x in m['top']))
        box.label(text=f"候选挂点 {len(m['sockets'])} · 触脚 {len(m['feet'])}")
        if p.placement=='hang':
            box.operator('qx.asset_socket',text='自动确定挂点',depress=not a.socket_index).number=0
            n=len(m['sockets'])
            if n>6:box.prop(a,'socket_page',text='挂点页，共 '+str((n+5)//6)+' 页')
            start=6*min(a.socket_page-1,(n-1)//6)
            for idx,point in enumerate(m['sockets'][start:start+6],start+1):
                label=str(idx)+'  '+' / '.join(f'{x:.3f}' for x in point)
                box.operator('qx.asset_socket',text=label,depress=a.socket_index==idx).number=idx
        if m['dominant']:box.label(text='缩略图估色 '+m['dominant'])
        ref=m['catalogReference']
        if ref:
            box.label(text='图鉴分组 '+ref['group'])
            if 'standsAt' in ref:box.label(text=f"上游实测站立面高于轴心 {ref['standsAt']} 米")
            if ref.get('presetStatus'):
                for line in textwrap.wrap('图鉴状态 '+json.dumps(ref['presetStatus'],ensure_ascii=False),28):
                    box.label(text=line)
            if ref.get('placementStatus'):box.label(text='图鉴身份待实机验证')
    if not row.get('primitive'):
        box.prop(a,'override')
        row=box.row(align=True)
        row.operator('qx.asset_settings',text='指定编号').operation='bind'
        row.operator('qx.asset_settings',text='撤销指定').operation='unbind'


def _reasons(item):
    for term,fields in item.get('matchedBy',{}).items():yield term,'、'.join(fields)
    for key in ('filterMatches','prefabFilters'):yield from item.get(key,{}).items()
    if item.get('bestView'):yield '相似角度',str(item['bestView'])
    for part,score in item.get('scoreParts',{}).items():yield part,f'{score:.3f}'
    if item.get('featureSource'):yield '初筛',item['featureSource']
    if item.get('geometry_match'):yield '尺寸相似',f"{item['geometry_match']['score']:.3f}"
    if item.get('imageUnknown'):yield '图片','未比较'
    if item.get('sizeUnknown'):yield '尺寸','未知'


def draw(context,layout,p,button):
    a=context.scene.qx_assets
    layout.prop(p,'query',text='',icon='VIEWZOOM',placeholder='名称、描述或编号')
    row=layout.row(align=True)
    row.prop(a,'strict')
    row.prop(a,'reasons')
    layout.prop(p,'reference')
    if not a.shared:
        row=layout.row(align=True)
        row.prop(p,'only_fav')
        row.prop(a,'recent')
    layout.prop(a,'shared',emboss=False,icon='TRIA_DOWN' if a.shared else 'TRIA_RIGHT')
    if a.shared:
        row=layout.row(align=True)
        row.prop(a,'shared_fav')
        row.prop(a,'shared_recent')
        layout.label(text='此处星标供工作区内各作品共用')
    layout.prop(a,'status')
    layout.prop(p,'more',emboss=False,icon='TRIA_DOWN' if p.more else 'TRIA_RIGHT',text='筛选与摆放参数')
    if p.more:
        box=layout.box()
        for k in ('category','style','region','usage','keyword','shape_class','version','sort','minimum','maximum','hide_primitives','use_color'):box.prop(a,k)
        if a.use_color:box.prop(a,'color')
        box.prop(a,'angles')
        box.prop(a,'reference_size')
        if a.reference_size:box.prop(a,'size')
        for k in ('rotate','factor','clearance','gap'):box.prop(a,k)
    row=layout.row(align=True)
    row.prop(p,'sheet_page')
    button(row,'看编号拼图',sheet_request(context),'VIEWZOOM')
    data=json.loads(context.window_manager.get('qx_sheet','{}'))
    if data.get('picture'):layout.operator('qx.picture',text='打开本页拼图').path=data['picture']
    if data.get('method'):layout.label(text=f"共 {data['totalMatched']} 件 · 比较了 {data.get('compared',0)} 张图")
    if data.get('strict') is False:layout.label(text=f"已放宽 · 全中 {data['fullMatches']} 件")
    for path in data.get('offline',{}):layout.label(text='离线库 '+path,icon='ERROR')
    for key in data.get('stale',[]):layout.label(text='待核对的指定编号 '+key,icon='ERROR')
    for word in data.get('didYouMean',[]):layout.operator('qx.asset_retry',text='试试 '+word).word=word
    if data.get('totalMatched')==0:
        layout.prop_enum(p,'page','FORM',text='去自由建模或组合搭建')
        for item in data.get('assemblies',[]):
            button(layout,'试摆组合 '+item['name'],dict(cmd='place_assembly',definition=item['key'],
                    position=list(context.scene.cursor.location),preview_only=True),'PIVOT_CURSOR')
    layout.prop(p,'placement')
    if p.placement=='hang':
        if a.socket_index:layout.label(text=f'{a.current} 使用挂点 {a.socket_index}')
        layout.prop(p,'beam_check')
        if p.beam_check:
            layout.label(text='仅游标试摆，梁底沿世界 X、Y')
            layout.prop(p,'beam_size')
    if p.placement in ('floor','stack'):layout.prop(a,'slope')
    if p.placement=='wall':
        layout.prop(a,'corner')
        if a.corner:layout.prop(a,'other')
    layout.prop(p,'swap_selected')
    layout.prop(a,'library',emboss=False,icon='TRIA_DOWN' if a.library else 'TRIA_RIGHT')
    if a.library:_settings(layout.box(),context,p,a)
    layout.prop(a,'layout_options',emboss=False,icon='TRIA_DOWN' if a.layout_options else 'TRIA_RIGHT')
    if a.layout_options:
        box=layout.box()
        box.prop(a,'kind')
        if a.kind=='drop':
            box.label(text='把要落下的件放在上方并选中')
            box.label(text='保持朝向，按高度依次落座')
            for k in ('drop_distance','stability_margin','container','masses','support_graph','mount_rows'):box.prop(a,k)
        elif a.kind=='physics':
            for k in ('collider','container','drop_distance','friction','restitution'):box.prop(a,k)
            if a.container or a.fill:box.prop(a,'fill')
            box.prop(a,'physics_more',emboss=False,icon='TRIA_DOWN' if a.physics_more else 'TRIA_RIGHT')
            if a.physics_more:
                box.prop(a,'bake')
                box.prop(a,'use_stroke')
                if a.use_stroke:
                    box.prop(context.scene.qx_spatial,'points')
                    row=box.row(align=True)
                    for action,title in (('append','加游标点'),('remove','退一点'),('clear','清空')):
                        button(row,title,dict(cmd='route_point',action=action))
                box.prop(a,'copies')
                key=context.active_object.get('qx_id') if context.active_object else None
                frozen=json.loads(a.frozen_ids)
                box.operator('qx.drop_freeze',text='解冻活动件' if key in frozen else '冻结活动件')
                if frozen:box.label(text='已冻结 '+str(sum(o.get('qx_id') in frozen for o in context.selected_objects))+' 个选中件')
                box.prop(a,'use_magnet')
                if a.use_magnet:
                    box.prop(a,'magnet_strength')
                    box.prop(a,'magnet_damping')
                for k in ('masses','linear_damping','angular_damping','gravity','margin','seconds',
                          'substeps','iterations','settle_frames','seed','jitter','interval'):box.prop(a,k)
        else:
            if a.kind=='region':box.prop(a,'distribution')
            if a.kind=='region' and a.distribution=='circle':
                box.prop(a,'circle_center')
                box.prop(a,'circle_radius')
            else:
                box.prop(context.scene.qx_spatial,'points')
                row=box.row(align=True)
                for action,title in (('append','加游标点'),('remove','退一点'),('clear','清空')):
                    button(row,title,dict(cmd='route_point',action=action))
            if a.kind=='region' and a.distribution!='grid':box.prop(a,'seed')
            for k in (('spacing','offset','openings') if a.kind=='path' else ('density',)):box.prop(a,k)
            for k in ('exclusions','layout_gap','rotate'):box.prop(a,k)
        # 原试排按钮就在用户手边，避免滚过整页结果才能取消正在进行的计算。
        from ..bridge import jobs
        running=next((job for job in jobs.recent(120)
                      if job.get('kind')=='physics' and job['state']=='running'),None) if a.kind=='physics' else None
        if running:
            box.label(text=f"{running['progress']:.0%} · {running['message'].replace('下落帧 ','帧 ')}")
            row=box.row(align=True)
            paused=bool(running.get('paused'))
            button(row,'继续' if paused else '暂停',dict(cmd='job_pause',job=running['job'],paused=not paused))
            button(row,'取消',dict(cmd='job_cancel',job=running['job']))
        else:
            box.operator('qx.asset_layout')
            if a.kind=='physics' and a.physics_more and not (a.use_stroke or a.fill or a.interval or a.copies):
                box.operator('qx.grab_drop')
    settings=live.read(context.scene).settings if live.KEY in context.scene else {}
    if a.shared:
        try:settings=collections.shared_settings()
        except (OSError,ValueError) as exc:
            layout.label(text=str(exc),icon='ERROR')
            return
    def star(item,enabled):
        request=dict(cmd='favorite',assetId=item['id'],identity=item['identity'],enabled=enabled)
        if a.shared:request['shared']=True
        return request
    favorites={v['identity'] for v in collections.records(settings,'favorites')}
    for v in data.get('pending',[]):
        box=layout.box()
        box.label(text='待核对 '+v['id']+' '+v.get('version',''),icon='ERROR')
        box.label(text=v['reason'])
        if v['collection']=='favorites' and v['identity'] in favorites and bool(data.get('shared'))==a.shared:
            button(box,'移除该条旧收藏',star(v,False))
    rows=data.get('assets',[])
    for i,item in enumerate(rows):
        if i%6==0:
            label=f"拖放 {item['number']}–{rows[min(i+5,len(rows)-1)]['number']} 到表面"
            layout.operator('qx.asset_drag',text=label,icon='ORIENTATION_VIEW').start=i
        row=layout.row(align=True)
        title=f"{item['number']} {item['name'][:8]}"
        status=('冲突' if item.get('conflict') else '缺文件' if item.get('missing') else str(item.get('templateId') or '缺号'))
        info=row.operator('qx.asset_info',text=title+' · '+status)
        info.asset=item['id']
        info.identity=item['identity']
        if not item.get('conflict'):
            fav=item['identity'] in favorites
            button(row,'',star(item,not fav),'SOLO_ON' if fav else 'SOLO_OFF')
        if item.get('missingWords'):
            for line in textwrap.wrap('缺词 '+'、'.join(item['missingWords']),18):
                layout.label(text=line,icon='INFO')
        if a.reasons:
            for reason,desc in _reasons(item):
                for line in textwrap.wrap(f'{reason} · {desc}',19):layout.label(text=line)
        if not item['exportable']:continue
        if p.swap_selected and not (context.active_object and context.active_object.get('qx_id')):continue
        small=row.row(align=True)
        small.ui_units_x=2.6
        button(small,'试换' if p.swap_selected else '试摆',request(context,item))
    if rows:layout.label(text='点名称看来源、实测与改号')


from .grab import QX_OT_grab
_classes=(QX_OT_grab,QX_AssetFilters,QX_OT_asset_info,QX_OT_asset_review,QX_OT_asset_socket,QX_OT_asset_retry,QX_OT_asset_settings,QX_OT_drop_freeze,QX_OT_asset_layout,QX_OT_asset_drag)


def register():
    for cls in _classes:bpy.utils.register_class(cls)
    bpy.types.Scene.qx_assets=PointerProperty(type=QX_AssetFilters)


def unregister():
    del bpy.types.Scene.qx_assets
    for cls in reversed(_classes):bpy.utils.unregister_class(cls)

