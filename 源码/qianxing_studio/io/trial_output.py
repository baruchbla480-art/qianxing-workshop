"""仅在原提案的隔离求值场景内做转换，不生成新提案或写入用户作品。"""
import bpy

def run(doc,obs,request):
    from ..project import proposals,trials,transaction
    from ..commands import factory
    from .. import workshop
    from ..preview import assembly
    from . import exchange
    p=trials.get(doc,request['proposal'])
    work,changes,conflicts=proposals.merge(doc,p,{})
    if conflicts:raise ValueError('试改与当前稿冲突，请重新预演')
    action=request['cmd']
    if action=='opening' and request.get('source')=='gia':
        raise ValueError('未采用的提案没有已导出的文件，请检查拼装')
    with trials.sandbox(doc,obs) as copies:
        result=transaction.apply(doc,work,copies,changes,factory)
        bpy.context.view_layer.update()
        params=dict(request,show=False)
        params.pop('proposal')
        if action in ('estimate','convert'):
            value=assembly.report(work,result,dict(params,cmd='convert'))
        elif action=='preflight':
            value=exchange.export(work,result,dict(params,cmd='preflight'))
        elif action=='look' and params.get('source')=='assembly':
            value=workshop.look(work,result,dict(params,proposal=p.token),trial=True)
        elif action=='opening':
            from ..spatial.opening import check
            value=check(work,result,params)
        else:raise ValueError('提案只提供估件、预检、通孔和拼装拍摄')
    if value.get('picture'):
        from ..preview.recent import keep
        keep(doc,value['picture'],'assembly',paired=bool(request.get('paired') or request.get('before')),proposal=p.token)
    return dict(value,proposal=p.token,project=doc.project_uid,revision=doc.revision,
                preview_only=True,written=False)

def attach(doc,obs,result):
    if all(c.get('uid')=='@project' for c in result['changes']):return
    try:
        estimate=run(doc,obs,dict(cmd='estimate',proposal=result['proposal']))
    except (ValueError,FileNotFoundError,PermissionError,RuntimeError) as exc:
        result.update(estimate=None,estimate_error=str(exc))
        result['message']+=' · 暂不能拼装：'+str(exc)
        return
    result.update(estimate=estimate['count'],conversion=estimate)
    result['message']+=f" · 整稿实际拼装 {estimate['count']} 件"

