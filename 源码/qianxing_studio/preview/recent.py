"""界面最近拍摄和原稿对照分别登记。素材拼图仍供旧的显式读图协议使用。"""
import json
from pathlib import Path
import bpy

def stamp(path):
    st=Path(path).stat()
    return [st.st_size,st.st_mtime_ns]

def visible_view(sc):
    return json.loads(sc.get('qx_return','{}')).get('view','')

def keep(doc,picture,source,path=None,*,paired=False,proposal=None):
    sc=bpy.context.scene
    p=sc.qx
    gia=str(path) if source=='gia' and path else ''
    info=json.dumps(dict(proposal=proposal,scene=sc.session_uid,project=doc.project_uid,revision=doc.revision,
                         path=picture,stamp=stamp(picture),source=source,gia=gia,view=visible_view(sc) if source=="visible" else None,
                         file_stamp=stamp(gia) if gia else None))
    p.last_picture=picture
    p.recent_shot=info
    if paired:p.recent_pair=info

def latest(p,paired=False):
    raw=p.recent_pair if paired else p.recent_shot
    if not raw:return ''
    sc=p.id_data
    try:
        rec=json.loads(raw)
        if rec.get('source')=='visible' and visible_view(sc)!=rec.get('view'):return ''
        if rec.get('proposal'):
            from ..project import proposals
            pending=proposals.all_for(sc)
            if not pending or pending[0].token!=rec['proposal']:return ''
        if sc.session_uid!=rec['scene'] or sc.get('qx_revision')!=rec['revision']:return ''
        if rec['gia'] and (sc.get('qx_review_file')!=rec['gia'] or stamp(rec['gia'])!=rec['file_stamp']):return ''
        if stamp(rec['path'])!=rec['stamp']:return ''
        from ..project import live
        if live.read(sc).project_uid!=rec['project']:return ''
        return rec['path']
    except (OSError,ValueError,KeyError,TypeError):
        return ''
