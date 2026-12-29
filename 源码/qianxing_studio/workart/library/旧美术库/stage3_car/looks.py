"""在新生成的车上应用一套候选用材。不会直接给用户活稿换色。"""
from .geom import linear

PALETTES={
 'bay':{},
 'ember':{
  'paint':('9E3426',.34,.237),'roof':('9E3426',.34,.237),
  'leather':('E2C28F',.02,.46),'piping':('976342',.035,.48),
  'brass':('DCAE66',.68,.245),'wood':('754329',.08,.23),
 },
 'midnight':{
  'paint':('243D5D',.39,.265),'roof':('162636',.25,.37),
  'trim':('B89A67',.69,.30),'bright':('EBCC8F',.73,.24),
  'brass':('E2AC58',.69,.25),'leather':('8F4927',.05,.44),
  'piping':('F1C67A',.09,.42),'wood':('483023',.12,.34),
 },
}


def apply(parts,key):
    if key not in PALETTES:raise ValueError(key)
    used=set()
    for o in parts.values():
        role=o.get('s3_finish')
        m=o.active_material
        if role not in PALETTES[key] or m in used:continue
        used.add(m)
        color,metal,rough=PALETTES[key][role]
        rgb=(*linear(color),1.)
        m.diffuse_color=rgb
        m.metallic=metal
        m.roughness=rough
        bs=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
        bs.inputs['Base Color'].default_value=rgb
        bs.inputs['Metallic'].default_value=metal
        bs.inputs['Roughness'].default_value=rough
