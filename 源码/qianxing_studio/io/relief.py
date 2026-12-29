"""输出副本的异色共面处理。仅修改独立的安全候选，转换前的稿件和缓存始终只读。"""
import numpy as np
from . import relief_core as core
from ..protocol import math3d as M
from ..assets import native

def _shape(x,rings):
    m=np.asarray(x['matrix'],float)
    tid=x['row']['template_id']
    scale=np.linalg.norm(m[:3,:3],axis=0)
    if np.any(scale<1e-9):raise ValueError('防闪烁无法核对零倍率零件 '+x['uid'])
    # 内核第二轴是物件高度。输入仅交换局部轴，世界坐标保持 Blender 米制。
    axes=(m[:3,:3]/scale)[:,[0,2,1]]
    spec=dict(template_id=tid,axes=axes,position=m[:3,3].tolist(),scale=scale[[0,2,1]].tolist(),
              rotation=x['row'].get('rotation',()),wire_error=x.get('wire_error',0.),
              name=x['row']['name'],color=dict(style=x['row']['appearance'].fingerprint_tuple()),
              active=x.get('extra',{}).get('model_visible',True))
    if tid==10009003:spec['scale'][1]=.000002
    if tid==20001925:
        from .seams import patch
        spec['triangle']=(patch(tid,m)-m[:3,3]).tolist()
    if tid in core.SIDES:
        if tid not in rings:
            v=native.actual(tid)[0]
            ring=np.unique(np.round(v[v[:,2]<=v[:,2].min()+1e-4,:2],5),axis=0)
            if len(ring)!=core.SIDES[tid]:
                raise ValueError('防闪烁需要核对原始棱柱截面 '+str(tid))
            rings[tid]=ring[np.argsort(np.arctan2(ring[:,1],ring[:,0]))].tolist()
        spec['ring']=rings[tid]
    return spec

def _matrix(old,obj):
    m=np.asarray(old,float).copy()
    m[:3,3]=obj['position']
    if obj['template_id']!=10009003:
        m[:3,:3]=(obj['axes']*obj['scale'])[:,[0,2,1]]
    return m

def explain(measured,prior,*,exporting=False):
    """只给文件实读命中的同一对输出件、同一对工作面补充原因，不复用冲突数。"""
    def key(hit):return tuple(sorted(zip(hit['outputs'],hit['faces'])))
    reasons={key(hit):hit['reason'] for hit in prior if hit.get('reason')}
    for hit in measured.get('remaining',()):
        if hit['covered']:continue
        reason=reasons.get(key(hit))
        if not reason and not exporting:continue
        hit['reason']=reason or '编码后仍有异色共面，请核对所列输出件及工作面'
        for uid in hit['outputs']:measured['unresolved'].setdefault(uid,hit['reason'])

def file_result(plan,measured):
    """修正前展示计划的冲突，修正后展示实际编码的面。分组可能改变输出顺序。"""
    if not plan.get('enabled'):return measured
    explain(measured,plan['remaining'],exporting=True)
    result=dict(measured,enabled=True)
    for field in ('before','exposedBefore','changes','adjusted','regions'):
        result[field]=plan[field]
    if 'grid' in measured:
        result['grid']=dict(measured['grid'],before=plan['grid']['before'],exposedBefore=plan['grid']['exposedBefore'])
    return result

def check(rows,r,*,report_only=False):
    enabled=r.get('antiZFight',False)
    if type(enabled)!=bool:raise ValueError('防闪烁必须明确开启或关闭')
    rings={}
    objects=[_shape(x,rings) for x in rows]
    owners=[list(x.get('source_ids') or [x['uid']]) for x in rows]
    boxes=[(np.min(x['world'],axis=0),np.max(x['world'],axis=0)) for x in rows]
    skipped={}
    def accept(k,old,new,backing,first,last):
        row=rows[k]
        def deny(reason):
            skipped[row['uid']]=reason
            return False
        if row.get('converted') or row.get('seam_piece') or len(owners[k])>1 or '~' in row['uid']:
            return deny('拼接片或合并件不能单独调整')
        plan=row.get('group_plan') or {}
        roots=r.get('roots') or {}
        if (plan.get('configured') and plan.get('root_uid')==row['uid'] or r.get('root_uid')==row['uid']
                or isinstance(roots,dict) and row['uid'] in roots.values()):
            return deny('不能改变整组实物根的轴心')
        if max(new['scale'])>50:return deny('倍率将超限')
        # 与任何第三件接触的件保守保留，不能跨过薄层或断开接缝。
        v=np.array([p for face in last for p in face[2]])
        low,high=boxes[k]
        lo=np.minimum(low,v.min(0))-.0005
        hi=np.maximum(high,v.max(0))+.0005
        for t,(a,b) in enumerate(boxes):
            if t not in (k,backing) and np.all(a<=hi) and np.all(b>=lo):
                return deny('邻件或薄层可能受影响')
        if old['template_id']==10009003:
            return deny('独立平面平移会离开底板，保留冲突待核对')
        boxes[k]=(v.min(0),v.max(0))
        return True
    try:
        report=core.optimize(objects,enabled=enabled and not report_only,accept=accept)
    except ValueError as exc:
        if enabled or '过密' not in str(exc):raise
        return dict(enabled=False,checked=False,warning=str(exc),regions=[],changes=[])
    from .mesh_relief import supplement
    failures=supplement(rows,objects,boxes,report)
    tested=[];excluded=[]
    for i,o in enumerate(objects):
        tid=o['template_id']
        row=dict(output=rows[i]['uid'],parts=owners[i],template_id=tid)
        if not o['active']:reason='模型不可见'
        elif rows[i]['row']['appearance'].fill_material==6710:
            reason='已查几何，冰材质透明混合未判'
        elif i in failures:reason=failures[i]
        elif tid in (core.BOX,10009003,20001925) or tid in core.SIDES:
            tested.append(row)
            continue
        else:reason={10009002:'球面',10009010:'镂空框',10009011:'镂空圆框'}.get(tid,'原生复杂网格')+'已查实物，未判厘米取整和透明混合'
        excluded.append(dict(row,reason=reason))
    report.update(checked=not excluded and bool(tested),unresolved=skipped,
                  coverage=dict(tested=tested,excluded=excluded,total=len(objects),
                    scope='输出实物异色面。着色强度不是真透明，不判透明混合顺序'))
    if not report['checked']:
        reasons='、'.join(dict.fromkeys(x['reason'] for x in excluded))
        report['warning']=f'异色共面完整核了 {len(tested)}/{len(objects)} 件。'+(reasons or '没有可核对的实物')

    for item in [*report['regions'],*report['remaining'],*report['grid']['remaining']]:
        item['parts']=list(dict.fromkeys(uid for i in item['indices'] for uid in owners[i-1]))
        item['outputs']=[rows[i-1]['uid'] for i in item['indices']]
    if report['enabled']:
        for item in report['remaining']:
            if item['covered']:continue
            if not item.get('reason'):
                item['reason']=next((skipped[x] for x in item['outputs'] if x in skipped),'未找到不影响邻面和取整结果的调整')
            for uid in item['outputs']:skipped.setdefault(uid,item['reason'])
    for change in report['changes']:
        k=change['index']-1
        x=rows[k]
        mat=_matrix(x['matrix'],objects[k])
        tr=M.blender_matrix_to_native_trs(mat,mirror_symmetric_x=True)
        change.update(output=x['uid'],parts=owners[k],before=np.asarray(x['matrix']).tolist(),after=mat.tolist())
        from .exchange import tx
        rows[k]=dict(x,matrix=mat,row=dict(x['row'],**tr),world=tx(native.actual(x['row']['template_id'])[0],mat),
                     z_adjustment=change,seam_offset=(mat[:3,3]-np.asarray(x['matrix'])[:3,3]).tolist())
    return report

