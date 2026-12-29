"""预演和现场检查用同一套按钮。绘制不触发同步、改稿或选择。"""
import json
import math
from . import live,proposals

LABELS={'name':'名字','location':'位置','size':'尺寸','scale':'倍率','rotation_euler':'旋转',
        'locks':'保护','state':'状态','appearance':'外观','color':'颜色','climbable':'可攀爬',
        'collision':'碰撞','model_visible':'显示模型','material_slot':'材质槽','params':'参数',
        'parent_uid':'上级','export_group':'分组','position':'位置','structure':'结构',
        'style':'风格','material':'材质','metallic':'金属度','smoothness':'光滑度'}


def describe(path,value):
    if isinstance(value,bool):return '开' if value else '关'
    if value is None:return '无'
    if isinstance(value,(float,int)):
        if path.startswith('rotation_euler.'):return f'{math.degrees(value):.3g}°'
        unit='m' if path.split('.')[0] in ('location','size') else ''
        return f'{value:.5g}'+unit
    return str(value)[:25]


def field(path):
    parts=path.split('.')
    if parts[0] in ('location','rotation_euler','scale','size') and len(parts)>1:
        return LABELS[parts[0]]+' XYZ'[int(parts[1])+1]
    return ' · '.join(LABELS.get(x,x) for x in parts)


def panel(layout,context,p,button):
    sc=context.scene
    box=layout.box()
    box.label(text=f'第 {p.revision} 版 · {p.summary}',icon='LIGHT')
    box.label(text=f'共 {p.before} 件 → {p.after} 件 · {len(p.changes)} 处改动')
    refs=sc.get(live.LINKS,{})
    page=min(sc.qx.proposal_page,max(1,math.ceil(len(p.changes)/7)))
    if len(p.changes)>7:
        box.prop(sc.qx,'proposal_page',text=f"明细页（共 {math.ceil(len(p.changes)/7)} 页）")
    for item in p.changes[(page-1)*7:page*7]:
        k=item['uid']
        ob=refs.get(k)
        if item['change_kind']=='add_part':
            value=item['after_part']
            box.label(text='新增 · '+value['name']+' · '+str(value.get('shape') or value['kind']),icon='ADD')
        elif item['change_kind']=='delete_part':
            box.label(text='移除 · '+item['before_part']['name'],icon='REMOVE')
        else:
            path=item['path']
            line=(ob.name if ob else k)+' · '+field(path)
            if ob:button(box,line,dict(cmd='select',ids=[k]),'RESTRICT_SELECT_OFF')
            else:box.label(text=line)
            box.label(text='    '+describe(path,item.get('before'))+' → '+describe(path,item.get('after')))
    row=box.row(align=True)
    if sc.get('qx_revision')==p.revision:
        button(row,'采用',dict(cmd='accept',proposal=p.token,digest=p.request_hash),'CHECKMARK')
    else:
        button(row,'与手改合并',dict(cmd='rebase',proposal=p.token),'FILE_REFRESH')
    button(row,'放弃',dict(cmd='discard',proposal=p.token),'X')
    state=json.loads(context.window_manager.get('qx_conflicts','[]'))
    if not state or state[0]!=p.token:return
    conflicts=state[1]
    prefer={}
    for item in conflicts:
        box.label(text=item.get('name',item['uid'])+' · '+field(item['path']),icon='ERROR')
        if 'reason' in item:box.label(text=item['reason'])
        else:
            path=item['path']
            box.label(text='我的 '+describe(path,item['current'])+'     提案 '+describe(path,item['proposed']))
            prefer.setdefault(item['uid'],{})[path]='current'
    if prefer:
        button(box,'冲突处保留我的改动',dict(cmd='rebase',proposal=p.token,decisions=prefer))
        planned={k:{key:'proposal' for key in v} for k,v in prefer.items()}
        button(box,'冲突处改用提案',dict(cmd='rebase',proposal=p.token,decisions=planned))


def draw(layout,context,button):
    sc=context.scene
    s=sc.qx
    if proposals.all_for(sc):layout.label(text='待确认的改动在工坊顶部')
    layout.prop(s,'custom',text='')
    row=layout.row(align=True)
    button(row,'先预演','preview_custom','PREVIEW_RANGE')
    button(row,'执行命令','custom','PLAY')
    box=layout.box()
    box.label(text='稿内查找',icon='VIEWZOOM')
    box.prop(s,'filter_parts',text='关键词')
    row=box.row(align=True)
    row.prop(s,'filter_group')
    row.prop(s,'filter_asset')
    box.prop(s,'filter_radius',text='游标周围方框半宽（0 为不限）')
    row=box.row(align=True)
    row.prop(s,'filter_visible')
    button(row,'查找','query_page','VIEWZOOM')
    page=json.loads(context.window_manager.get('qx_matches','null'))
    if not page:return
    r,found=page
    if found['revision']!=sc.get('qx_revision'):return
    box.label(text=found['message'])
    for node in found['nodes']:
        button(box,node['name']+' · '+node['layer'],dict(cmd='select',ids=[node['id']]),'RESTRICT_SELECT_OFF')
    row=box.row(align=True)
    for key,step in (('上一页',-1),('下一页',1)):
        offset=found['offset']+step*found['limit']
        if 0<=offset<found['totalMatched']:
            button(row,key,dict(r,offset=offset,project=found['project'],revision=found['revision']))
