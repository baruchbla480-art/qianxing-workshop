"""自有进程的新建 / 续改 / 只读。不会查找已有窗口。"""
from __future__ import annotations
import json
from pathlib import Path
from .safe import check_path,DRAFT,WORK,write_new,digest,temp_dir,run_blender

HERE=Path(__file__).parent


def job(op,path=None,**kwargs):
    tmp=temp_dir('活稿核对')
    payload=dict(op=op,**kwargs)
    if path is not None:
        path=check_path(path,file=True,roots=(WORK/'小店',DRAFT))
        payload['guard']=[str(path),digest(path.read_bytes())]
    if 'to' in payload:
        payload['to']=str(check_path(payload['to'],new=True,roots=(WORK/'小店',DRAFT)))
    write_new(tmp/'输入.json',payload)
    run_blender(HERE/'worker.py',tmp/'输入.json',blend=path,folder=tmp,
                timeout=1800 if op=='render' else 480)
    result=json.loads(check_path(tmp/'核对.json',file=True).read_bytes())
    if op in ('new','edit','undo','copy') and not result.get('operation',{}).get('replayed'):
        if digest(check_path(result['saved']['path'],file=True).read_bytes())!=result['saved']['sha256']:
            raise ValueError('刚保存的实物有变动')
    result['evidence']=str(tmp)
    return result
