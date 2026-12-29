"""疯狂世界搭建器只生成受控的试摆清单。用工坊底座换轴，不运行资料里的命令。"""
import math
import uuid
from . import cw_builder as builder
from .cw_schema import METHODS
from ..protocol.math3d import native_to_blender_pos,native_to_blender_rot_rad,native_to_blender_scale


def _voxels(p,b):
    if 'voxels' not in p:raise ValueError('请给出 voxels 整数格')
    grid=builder.parse_voxels(p)
    if len(grid)!=len(p['voxels']):raise ValueError('多个体素占用了同一格，请先确定颜色')
    boxes=builder.merge_voxels_3d(grid)
    size=p.get('voxel_size',.25)
    ox,oy,oz=p.get('origin',[0,0,0])
    xs,ys,zs=zip(*grid)
    cx=(min(xs)+max(xs)+1)/2
    cy=(min(ys)+max(ys)+1)/2
    base=min(zs)
    for i,item in enumerate(boxes):
        x,y,z,r,s,t=item['bounds']
        b.box('voxel',f'vox_{i:04d}',ox+(x-cx)*size,ox+(r-cx)*size,oy+(y-cy)*size,oy+(s-cy)*size,
              oz+(z-base)*size,oz+(t-base)*size,[k/255 for k in item['color']],
              collision=p.get('collision',True),climbable=p.get('climbable',True))
    return dict(raw_voxels=len(grid),compression_ratio=len(grid)/len(boxes),voxel_size_m=size,
                origin=[ox,oy,oz],grid_bounds=[dict(bounds=list(item['bounds']),color=list(item['color'])) for item in boxes])


def _steps(p,b):
    if not p.get('steps'):raise ValueError('搭建场景需要 steps')
    categories=[]
    for i,item in enumerate(p['steps']):
        method=item['method']
        if method not in METHODS:raise ValueError('不支持的搭建方式')
        params=dict(item['args'])
        try:
            if method=='place_assembly':
                block=builder.Assembly()
                for part in params.pop('assembly'):block.add(**part)
                params['assembly']=block
            if method=='scatter_avoid' and any(len(z)==3 and z[2]<0 for z in params.get('avoid',[])):
                raise ValueError('排除圆半径不能为负')
            if method in ('scatter','scatter_avoid') and params.get('smin',.8)>params.get('smax',1.2):
                raise ValueError('最小倍率不能大于最大倍率')
            count=len(b.entities)
            getattr(b,method)(**params)
            diff=len(b.entities)-count
            if method=='scatter_avoid' and diff<params['count']:
                b.warnings.append(f"第 {i+1} 步避让后只放下 {diff}/{params['count']} 件，请调整范围")
            categories.extend([params.get('cat','blockout')]*diff)
        except (KeyError,TypeError,OverflowError,ValueError) as e:
            raise ValueError(f'第 {i+1} 步 {method} 参数无效，{e}') from e
    return categories


def plan(doc,p):
    from ..project.patch import asset
    from ..assets import native
    b=builder.MiliastraSceneBuilder()
    details={}
    if p['mode']=='voxel':
        details=_voxels(p,b)
        categories=['voxel']*len(b.entities)
    else:
        categories=_steps(p,b)
    if p.get('budget') and len(b.entities)>p['budget']:
        raise ValueError(f"本次 {len(b.entities)} 件超过预算 {p['budget']}，未删件或写入")
    operations=[]; expected=[]; cache={}
    prefix='cw_'+uuid.uuid4().hex[:12]+'_'
    for e,category in zip(b.entities,categories):
        pid=e['prefab_id']
        if pid not in cache:
            shape,tid,_=asset(str(pid))
            if tid!=pid:raise ValueError(f'编号 {pid} 与素材实物不一致')
            if not shape:native.checked_model(pid)
            cache[pid]=shape
        rotation=[math.degrees(x) for x in native_to_blender_rot_rad(e['rotation'])]
        scale=list(native_to_blender_scale(e['scale']))
        if min(scale)<=0:raise ValueError(e['name']+' 的一轴倍率为零或负，请检查尺寸和小数精度')
        uid=prefix+str(e['local_id'])
        op=dict(cmd='native',id=uid,assetId=str(pid),name=e['name'],group=category,
                position=list(native_to_blender_pos(e['position'])),rotation=rotation,scale=scale,
                collision=e['collision']['is_active'],climbable=e['collision']['penetrable'])
        app=e.get('appearance',{})
        if app.get('custom_color_enabled'):
            op.update(color=f"#{app['color_rgb']:06X}",color_strength=app['opacity'],blend_mode=app['blend_mode'])
            if app['color'][3]!=1:
                b.warnings.append(e['name']+' 的颜色透明通道不写入 GIA，染色强度另由 opacity 控制')
        if app.get('custom_material_enabled'):op.update(fill_material=app['fill_material'],custom_material_enabled=True)
        if e['local_id'] in b.expected_float:expected.append(uid)
        operations.append(op)
    if len({v['name'] for v in b.vistas})!=len(b.vistas):raise ValueError('机位名称重复')
    summary=dict(count=len(operations),categories=b.categories,vistas=b.vistas,expected_float=expected,
                 notes=b.warnings,**details)
    text=f'规划 {len(operations)} 件，{len(b.vistas)} 个机位。未改原稿。'
    if details:text=f"共 {details['raw_voxels']} 个体素。"+text
    if b.warnings:text+=' '.join(b.warnings)
    return dict(message=text,sources=[],results=[dict(title='搭建清单',**summary)],operations=operations,
                revision=doc.revision,project=doc.project_uid,**summary)
