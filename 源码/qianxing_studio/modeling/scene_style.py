"""自包含纳西妲预览。只序列化当前可见实物，不启动浏览器或服务。"""
import base64
import json
from pathlib import Path
import hashlib
from ..config import checked_path
from ..protocol.files import available,atomic_write
from .scene_contract import STYLE

ROOT=Path(__file__).with_name('nahida_preview')
MODULES={'gs-three-core':'three.core','three':'three.module','gs-orbit':'OrbitControls','gs-utils':'BufferGeometryUtils',
         'gs-loader':'GLTFLoader','gs-sky':'genshinSky','gs-post':'genshinPost','gs-rock':'rockMaterials','gs-fill':'fillMaterials','gs-effects':'scene-effects'}


def _base64(data):
    return base64.b64encode(data).decode('ascii')


def _lighting():
    """沿用工坊渲染器的启动天色、关联、隐藏和导出规则。位置和光轴转到 GLB 的 Y 向上。"""
    import bpy
    from mathutils import Euler,Vector
    from ..preview.atmosphere import current
    from ..project.day_cycle import sample
    def turn(vec):
        x,y,z=vec
        return (x,z,-y)
    env,lamps=current(bpy.context.visible_objects)
    key=sample(env.get('day_curve'),env.get('hour',12))
    level=key['lamps'] if key else 1.
    source=[]
    for lamp in lamps:
        if lamp['kind'] not in ('POINT','SPOT'):continue
        axis=Euler(lamp['rotation']).to_matrix()@Vector((0,0,-1))
        source.append(dict(kind=lamp['kind'],position=turn(lamp['location']),direction=turn(axis),
                           energy=lamp['energy']*level,color=lamp['color'],distance=lamp['radius'] if lamp['limit'] else 0.,
                           angle=lamp['angle']/2))
    return dict(sky=env.get('uid'),hour=env.get('hour'),factor=level,lights=source)


def _html(blob,flags,options,lighting=None):
    # Limit import specifiers to fixed local sources. No file path, name or document text becomes script.
    modules={}
    for alias,name in MODULES.items():
        js=(ROOT/(name+'.js')).read_bytes()
        js=js.replace(b"'./three.core.js'",b"'gs-three-core'").replace(b"'../utils/BufferGeometryUtils.js'",b"'gs-utils'")
        modules[alias]=_base64(js)
    flags64=_base64(json.dumps(dict(flags=flags,options=options,lighting=lighting or {}),ensure_ascii=False).encode())
    license_text=(ROOT/'three-LICENSE').read_text(encoding='utf8')+'\n'+(ROOT.parents[1]/'licenses/Nahida.txt').read_text(encoding='utf8')
    return ((ROOT/'view.html').read_text(encoding='utf8')
            .replace('__QX_MODULES__',json.dumps(modules))
            .replace('__QX_SCRIPT__',(ROOT/'view.mjs').read_text(encoding='utf8'))
            .replace('__QX_SOURCE_LICENSE__',license_text.replace('--','- -'))
            .replace('__QX_FLAGS__',flags64).replace('__QX_MODEL__',_base64(blob))).encode()


def export_html(path='场景预览.html',preset='daylight',outline=True,bloom=True,wind=True,shadows=True,mode='toon',
                lookdev='studio',color='object',xray=False,cavity=True,view='home'):
    from .terrain_plan import _capture
    from .scene_layout import _check
    options=dict(preset=preset,outline=outline,bloom=bloom,wind=wind,shadows=shadows,mode=mode,
                 lookdev=lookdev,color=color,xray=xray,cavity=cavity,view=view)
    for name,value in dict(path=path,**options).items():
        _check(value,STYLE[name],name)
    target=available(checked_path(path,{'.html'},write=True))
    import bpy
    from ..project import live
    doc=live.read(bpy.context.scene)
    def more(ob,name):
        p=doc.parts.get(ob.get('qx_id'))
        a=p.appearance if p else None
        if not a or not a.get('custom_material_enabled'):return {}
        return {name:dict(fill={k:a[k] for k in ('fill_material','custom_color_enabled','color','color_strength',
                                'blend_mode','custom_finish_enabled','metallic','smoothness','finish_mode') if k in a})}
    lighting=_lighting()
    blob,flags,details=_capture(str(target.with_suffix('.glb')),as_bytes=True,capture_flags=more)
    details.update(special_materials=sum('fill' in row for row in flags.values()),lighting=lighting)
    page=_html(blob,flags,options,lighting)
    atomic_write(target,page,replace=False)
    return dict(path=str(target),sha256=hashlib.sha256(page).hexdigest(),options=options,**details)
