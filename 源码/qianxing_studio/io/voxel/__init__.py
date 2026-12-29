"""Explicitly requested voxel approximation in metre coordinates. See SOURCE.md."""
import math

def validate_scope(request,doc):
    opts=request['voxel']
    if not isinstance(opts,dict):raise ValueError('体素转换需要参数和部件清单')
    parts=opts.get('parts')
    if not isinstance(parts,list) or not parts or any(not isinstance(k,str) or not k for k in parts) or len(set(parts))!=len(parts):
        raise ValueError('请明确列出要体素转换的自由网格编号，不可重复')
    if request.get('mode')=='preserve':raise ValueError('原样回编不能改用体素副本')
    for key in parts:
        if key not in doc.parts or doc.parts[key].kind!='manual':
            raise ValueError(f'{key} 不是当前稿件的自由网格')
    mode=opts.get('surface','boxes')
    if mode not in ('boxes','mc'):raise ValueError('体素输出请选择 boxes 或 mc')
    allowed={'parts','surface','size','resolution','preserve_openings'}
    allowed|={'max_box_edge','cull_interior','color_tolerance','safe_merge_color_tolerance'} if mode=='boxes' else {'smooth','iso_offset'}
    if set(opts)-allowed:raise ValueError('当前体素方式不支持参数 '+str(sorted(set(opts)-allowed)))
    if 'size' in opts and 'resolution' in opts:raise ValueError('格长和最长边格数只能指定一项')
    for name,low,high in [('size',.0001,50),('max_box_edge',.0001,50),('color_tolerance',0,442),('safe_merge_color_tolerance',0,442),('iso_offset',-.9,.9)]:
        if name in opts and (type(opts[name]) not in (float,int) or not low<=opts[name]<=high):
            raise ValueError(f'{name} 需要在 {low} 至 {high} 之间')
    for name,low,high in [('smooth',0,4),('resolution',2,math.inf)]:
        if name in opts and (type(opts[name]) is not int or not low<=opts[name]<=high):
            raise ValueError('smooth 需为 0 至 4 的整数，resolution 需为至少 2 的整数')
    if type(opts.get('cull_interior',True)) is not bool:raise ValueError('去内壳开关需要布尔值')
    if type(opts.get('preserve_openings',False)) is not bool:raise ValueError('保通孔开关需要布尔值')

def check_scope(request,rows):
    pending=set(request['voxel']['parts'])
    for row in rows:
        if any('voxel' in detail for detail in row.get('loss',())):pending.discard(row['part_id'])
    if pending:raise ValueError('体素目标未进入转换范围，请核对隐藏、选区和分组。'+', '.join(sorted(pending)))
