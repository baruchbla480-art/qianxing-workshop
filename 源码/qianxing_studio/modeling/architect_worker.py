"""在全新后台里调用 Game Architect 0.74.4 原程序，绝不载入用户的 .blend。
Copyright (c) 2026 Ivica Sršan，GPL-3.0-or-later。原文见 ../licenses/GameArchitect.txt。
"""
from pathlib import Path
import importlib
import importlib.util
import json
import math
import sys

sys.dont_write_bytecode=True


def _source():
    package=Path(__file__).resolve().parents[1]/'vendor/game_level_architect'
    name='_qx_game_level_architect'
    spec=importlib.util.spec_from_file_location(name,package/'__init__.py',submodule_search_locations=[str(package)])
    ga=importlib.util.module_from_spec(spec)
    sys.modules[name]=ga
    spec.loader.exec_module(ga)
    return ga,*(importlib.import_module(name+'.'+module) for module in ('plan_format','floor_plan','plan_build'))


def _color(linear):
    def channel(x):
        x=min(max(float(x),0.),1.)
        return round(255*(12.92*x if x<=.0031308 else 1.055*x**(1/2.4)-.055))
    return '#' + ''.join('%02X'%channel(n) for n in linear[:3])


def _mesh(obj,graph):
    evaluated=obj.evaluated_get(graph)
    data=evaluated.to_mesh(preserve_all_data_layers=True,depsgraph=graph)
    try:
        if not data.polygons:raise ValueError(obj.name+' 没有可转换的面')
        mats=[dict(name=m.name,color=_color(m.diffuse_color),metallic=m.metallic,roughness=m.roughness)
              if m else '#CCCCCC' for m in data.materials] or ['#CCCCCC']
        transform=evaluated.matrix_world.to_3x3()
        result=dict(vertices=[list(transform@v.co) for v in data.vertices],
                    faces=[list(f.vertices) for f in data.polygons],materials=mats,
                    indices=[f.material_index for f in data.polygons])
        layers={layer.name:[[list(layer.data[i].uv) for i in p.loop_indices] for p in data.polygons]
                for layer in data.uv_layers}
        if layers:result.update(uv_layers=layers,active_uv=data.uv_layers.active.name)
        return result
    finally:evaluated.to_mesh_clear()


def _operations(context,prefix):
    graph=context.evaluated_depsgraph_get()
    operations=[]
    for obj in context.scene.objects:
        if obj.type=='EMPTY':continue
        position=list(obj.matrix_world.translation)
        op=dict(id=f'{prefix}_{len(operations):05d}',name=obj.name,position=position,
                group=obj.parent.name if obj.parent else prefix)
        if obj.type=='MESH':
            op.update(cmd='mesh',mesh=_mesh(obj,graph))
        elif obj.type=='LIGHT' and obj.data.type in {'POINT','SPOT'}:
            light=obj.data
            op.update(cmd='light',kind=light.type.lower(),color=_color(light.color),
                      intensity=light.energy/100.,radius=light.cutoff_distance if light.use_custom_distance else 10.,
                      rotation=[math.degrees(a) for a in obj.matrix_world.to_euler()])
            if light.type=='SPOT':op['angle']=math.degrees(light.spot_size)
        else:raise ValueError('工坊不能原样表达 '+obj.type+'，请使用原生工程')
        operations.append(op)
    return operations


def _run(job,folder):
    import bpy
    if not bpy.app.background or bpy.data.filepath:
        raise ValueError('仅在独立的空白后台运行建楼')
    # 由外层启动的新进程，空场景中没有用户对象，原插件的注册只活到进程退出。
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ga,fmt,fp,builder=_source()
    ga.register()
    scene=bpy.context.scene
    if 'pictures' in job:
        paths=job['pictures']
        root=fp.plan_from_floorplan_picture(paths[0],plan_id=job.get('plan_id','house'),
            mpp=job.get('mpp'),width=job.get('width',12.0),extra=paths[1:],heights=job.get('heights',[2.7]))
    else:
        source=job['plan']
        root=fmt.plan_from_json(json.dumps(source) if 'format' in source else fmt.plan_to_json(source))
    if 'params' in job:root['params'].update(job['params'])
    for k in ('style','seed'):
        if k in job:root[k]=job[k]
    errors,warnings=fmt.plan_validate(root)
    result=dict(plan=json.loads(fmt.plan_to_json(root,revision=root.get('revision',1))),errors=errors,warnings=warnings,walk={},built=[],
                skipped=[],operations=[],success=not errors,source='Game Architect 0.74.4')
    if errors:
        result['message']='规划有误。'+' / '.join(errors)
        return result

    def walk(path,layout):
        result['walk'][path]=fp.floor_plan_walk_check(layout,cell=job.get('cell',.1),margin=job.get('margin',.22))

    if job.get('mode','check')=='check':
        expanded,more=fmt.plan_expand_layout(root)
        result['warnings'].extend(more)
        resolved=fmt.plan_resolve(expanded)
        for node,path in fmt.plan_iter(expanded):
            if node.get('kind')=='floor_plan':
                _,layout=fp._build_floor_plan({**fp.PLAN_FLOOR_DEFAULTS,**node['params']},resolved[path]['seed'])
                walk('/'.join(path),layout)
        result['message']='已检查规划。可达比例见 walk，未到达处按原结果报告。'
        return result
    fmt.plan_write_to_blend(scene,root,revision=root.get('revision'))
    result.update(builder.plan_build(bpy.context,root))
    bpy.context.view_layer.update()
    count={}
    for obj in scene.objects:
        count[obj.type]=count.get(obj.type,0)+1
        if obj.get('gla_walk_layout'):
            walk(obj.name,json.loads(obj['gla_walk_layout']))
    result.update(counts=count,success=bool(result['built']) and not result['skipped'])
    if job['native']:
        bpy.ops.wm.save_as_mainfile(filepath=str(folder/'building.blend'),relative_remap=False,
                                   check_existing=False,compress=False)
    if job.get('operations',True):
        try:
            result['operations']=_operations(bpy.context,job.get('prefix','gla'))
            result['mapping']='试摆保留实体网格、面材质、UV、门扇枢轴和灯。原程序的节点、层级和控制参数请用 blend 原生工程。'
        except (RuntimeError,ValueError,TypeError) as exc:
            result['warnings'].append(str(exc))
    result['message']=f"原程序生成 {len(result['built'])} 处，跳过 {len(result['skipped'])} 处。"+str(count)
    return result


def main():
    folder=Path(sys.argv[sys.argv.index('--')+1]).resolve()
    if not folder.name.startswith('architect_') or folder!=Path.cwd().resolve():
        raise ValueError('需要工坊创建的本次建楼目录')
    job=json.loads(sys.stdin.buffer.read())
    try:
        result=_run(job,folder)
        data=json.dumps(result,ensure_ascii=False,allow_nan=False,default=lambda x:x.tolist())
    except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
        data=json.dumps(dict(error=type(exc).__name__+' · '+str(exc)))
    (folder/'result.json').write_text(data,encoding='utf-8')


if __name__=='__main__':main()
