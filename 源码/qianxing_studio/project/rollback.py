"""只记录本次可能被触碰的 RNA 属性。直接还原局部通道，避免分解带负号的矩阵。"""
from __future__ import annotations
import bpy

DATA=('objects','meshes','curves','materials','images','lights','cameras','node_groups','collections','armatures')
PROPS=('qx_group','qx_prefab','qx_role','qx_invisible','qx_draw_distance','qx_light_enabled','qx_id')
VECTORS=('location','rotation_euler','rotation_quaternion','rotation_axis_angle','scale','color')
LAMP=('type','color','energy','use_custom_distance','cutoff_distance','spot_size','spot_blend','shadow_soft_size')


def ids():
    return {item.as_pointer() for attr in DATA for item in getattr(bpy.data,attr)}


def remove_new_owned(original):
    # We never invoke orphans_purge. Assets that already belonged to the user, including unlinked copies, are not ours.
    for name in DATA:
        items=[item for item in getattr(bpy.data,name) if item.as_pointer() not in original and not item.users]
        if items:bpy.data.batch_remove(ids=items)


class Original:
    def __init__(self,ob,*,paint=False):
        self.ob=ob
        self.name=ob.name
        self.parent=ob.parent
        self.inverse=ob.matrix_parent_inverse.copy()
        self.vectors={k:tuple(getattr(ob,k)) for k in VECTORS}
        self.hidden=ob.hide_get()
        self.hide_render=ob.hide_render
        self.display_type=ob.display_type
        self.properties={k:ob[k] for k in PROPS if k in ob}
        self.data=ob.data
        self.slots=[]
        for s in ob.material_slots:
            link,mat=s.link,s.material
            # Blender keeps an inactive OBJECT override even while the slot uses DATA.
            # Remember both bindings before a paint operation can replace the override.
            hidden=None
            if paint and link=='DATA':
                try:
                    s.link='OBJECT'
                    hidden=s.material
                finally:s.link=link
            self.slots.append((link,mat,hidden))
        self.active_slot=ob.active_material_index
        self.lamp={}
        if ob.type=='LIGHT':
            self.lamp={k:tuple(ob.data.color) if k=='color' else getattr(ob.data,k)
                       for k in LAMP if hasattr(ob.data,k)}

    def restore(self):
        ob=self.ob
        if self.data!=ob.data and not (self.lamp and self.data.as_pointer()==ob.data.as_pointer()):
            ob.data=self.data
        ob.name=self.name
        ob.parent=self.parent
        ob.matrix_parent_inverse=self.inverse
        for k,v in self.vectors.items():
            if tuple(getattr(ob,k))!=v:setattr(ob,k,v)
        if ob.hide_get()!=self.hidden:ob.hide_set(self.hidden)
        ob.hide_render=self.hide_render
        ob.display_type=self.display_type
        if hasattr(ob.data,'materials'):
            while len(ob.material_slots)>len(self.slots):
                ob.data.materials.pop(index=len(ob.material_slots)-1)
            for sl,(link,mat,override) in zip(ob.material_slots,self.slots):
                if sl.link=='OBJECT' and link=='DATA':sl.material=override
                if sl.link!=link:sl.link=link
                if sl.material!=mat:sl.material=mat
            if self.slots:ob.active_material_index=self.active_slot
        for k,v in self.lamp.items():
            # Blender changes the Python subtype of a light on changing its type.
            if k=='type' and ob.data.type==v:continue
            setattr(ob.data,k,v)
        for key in PROPS:
            if key in self.properties:ob[key]=self.properties[key]
            elif key in ob:del ob[key]
