"""按集合保存导出设置，实物根的外观来自实际根件。"""
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty, FloatProperty, FloatVectorProperty, PointerProperty

class QXG_CollectionExport(bpy.types.PropertyGroup):
    enabled:BoolProperty(name='导出此集合')
    details:BoolProperty(name='展开集合设置')
    label:StringProperty(name='输出名')
    root_kind:EnumProperty(name='根件',items=[('EMPTY','空根','独立设置支点与外观'),('OBJECT','实物根','从集合中选择原件作为根')])
    root:PointerProperty(type=bpy.types.Object,name='实物根')
    dynamic:BoolProperty(name='动态')
    size:FloatProperty(name='尺寸倍率',min=.0001,max=50.,default=1.)
    anchor:EnumProperty(name='支点',items=[('BASE','底部正中','加上偏移量'),('CUSTOM','自定义位置','按绝对坐标')])
    position:FloatVectorProperty(name='位置',size=3,subtype='TRANSLATION')
    collision:BoolProperty(name='碰撞')
    climbable:BoolProperty(name='攀爬')
    dye:BoolProperty(name='染色')
    color:FloatVectorProperty(name='颜色',size=3,subtype='COLOR_GAMMA',min=0,max=1,default=(1.,1.,1.))
    strength:FloatProperty(name='染色强度',min=0,max=100,default=100)
    blend:EnumProperty(name='混合',items=[('6700','覆盖',''),('6701','正片叠底','')])
    use_color:BoolProperty(name='覆盖装饰颜色')
    material:EnumProperty(name='材质',items=[('default','默认',''),('6710','冰',''),('6711','石化','')])
    use_material:BoolProperty(name='覆盖装饰材质')
    finish:BoolProperty(name='自定表面')
    finish_mode:EnumProperty(name='表面模式',items=[('6720','覆盖',''),('6721','叠加','')])
    metallic:FloatProperty(name='金属度',default=0,min=0,max=100)
    smoothness:FloatProperty(name='光滑度',default=0,min=0,max=100)
    use_finish:BoolProperty(name='覆盖装饰表面')

    def options(self,collection):
        data=dict(name=self.label.strip() or collection.name,root_kind=self.root_kind,dynamic=self.dynamic)
        if self.root_kind=='OBJECT':
            if not self.root or self.root.name not in collection.all_objects or not self.root.get('qx_id'):
                raise ValueError(collection.name+' 请选择集合内已登记的实物根')
            return dict(data,root_uid=self.root['qx_id'])
        app={}
        if self.dye:
            app.update(color='#%02X%02X%02X'%tuple(round(x*255) for x in self.color),color_strength=self.strength,
                       blend_mode=int(self.blend),override_decor_color=self.use_color)
        if self.material!='default':app.update(fill_material=int(self.material),override_decor_material=self.use_material)
        if self.finish:
            app.update(metallic=self.metallic,smoothness=self.smoothness,finish_mode=int(self.finish_mode),override_decor_finish=self.use_finish)
        return dict(data,position=list(self.position),size=[self.size]*3,anchor=self.anchor,
                    appearance=app,collision=self.collision,climbable=self.climbable)

def options(scene):
    cols=[c for c in (scene.collection,*scene.collection.children_recursive) if c.qx_export_group.enabled]
    if not cols:raise ValueError('请至少勾选一个集合')
    data={c.name:c.qx_export_group.options(c) for c in cols}
    if len(data)!=len(cols):raise ValueError('多个集合同名，请先区分名称')
    return dict(group_scope='COLLECTION',collections=list(data),collection_settings=data)

def draw(layout,scene):
    for c in (scene.collection,*scene.collection.children_recursive):
        p=c.qx_export_group
        row=layout.row(align=True)
        row.prop(p,'enabled',text=c.name)
        if not p.enabled:continue
        row.prop(p,'details',text='展开' if not p.details else '收起',icon='TRIA_DOWN' if p.details else 'TRIA_RIGHT',emboss=False)
        if not p.details:continue
        box=layout.box()
        box.prop(p,'label')
        box.prop(p,'root_kind',expand=True)
        box.prop(p,'dynamic')
        if p.root_kind=='OBJECT':
            box.prop_search(p,'root',c,'all_objects')
            box.label(text='使用实物根本身的尺寸、支点和外观')
            continue
        box.prop(p,'size')
        box.prop(p,'anchor')
        box.prop(p,'position',text='偏移' if p.anchor=='BASE' else '位置')
        row=box.row()
        row.prop(p,'collision')
        row.prop(p,'climbable')
        box.prop(p,'dye')
        if p.dye:
            for k in ('color','strength','blend','use_color'):box.prop(p,k)
        box.prop(p,'material')
        if p.material!='default':box.prop(p,'use_material')
        box.prop(p,'finish')
        if p.finish:
            for k in ('finish_mode','metallic','smoothness','use_finish'):box.prop(p,k)
