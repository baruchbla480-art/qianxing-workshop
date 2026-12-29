"""作品内收藏、最近使用。保留历史标识，只有目录实物身份匹配才用于检索和显示。"""
import json
from . import native
from ..config import WORK,checked_path,atomic_write


def _keys(field):
    return ('qx_favorites','qx_favorite_origins') if field=='favorites' else ('qx_recent','qx_recent_origins')


def records(settings,field):
    keys,origins=_keys(field)
    refs=settings.get(origins,[])
    entries=[]
    for i,key in enumerate(settings.get(keys,[])):
        item=refs[i] if i<len(refs) else None
        if not isinstance(item,dict) or item.get('id')!=str(key):
            item=dict(id=str(key),identity='')
        entries.append(item)
    return entries


def resolve(cat,entries):
    valid=[]
    pending=[]
    by_identity=None
    for item in entries:
        key=item['id']
        identity=item['identity']
        row=cat.by_id.get(key)
        if not identity:reason='旧记录缺少版本，待核对'
        else:
            if not row or row.get('identity')!=identity:
                if by_identity is None:by_identity={a['identity']:a for a in cat.assets}
                row=by_identity.get(identity)
            if not row:reason='该版本未找到'
            elif row.get('missing'):reason='模型文件缺失'
            elif row.get('conflict'):reason='编号冲突'
            else:
                try:
                    if row.get('glb'):native.checked_model(row['id'])
                except (ValueError,OSError) as e:reason=str(e)
                else:
                    valid.append(row['id'])
                    continue
        pending.append(dict(item,reason=reason))
    return valid,pending


def save(settings,field,key,*,enabled=True,identity=None):
    keys,origins=_keys(field)
    entries=records(settings,field)
    key=str(key)
    if enabled:
        row=native.entry(key)
        if identity is not None and identity!=row['identity']:raise ValueError('候选已变化，请重新搜索')
        if row.get('glb'):native.checked_model(row['id'])
        item={k:row.get(k) for k in ('id','identity','version','name','sha256')}
        found=next((i for i,e in enumerate(entries) if e['identity']==item['identity']),None)
        if field=='recent':
            if found is not None:entries.pop(found)
            entries=[item]+entries[:47]
        elif found is None:entries.append(item)
        else:entries[found]=item
    else:
        matches=[i for i,e in enumerate(entries) if e['id']==key and (identity is None or identity==e['identity'])]
        if not matches:
            row=native.catalog().by_id.get(key)
            if row and row.get('identity') and identity in (None,row['identity']):
                matches=[i for i,e in enumerate(entries) if e['identity']==row['identity']]
        if len(matches)>1:raise ValueError('多个版本都曾收藏，请指定需要取消的 identity')
        if matches:entries.pop(matches[0])
    settings[keys]=[item['id'] for item in entries]
    settings[origins]=entries


def report(cat,settings,*,shared=False):
    if type(shared)!=bool:raise ValueError('跨作品选项需要布尔值')
    if shared:settings=shared_settings()
    result=dict(pending=[],missing=[],version=cat.game_version,stale=cat.stale,conflicts=cat.conflicts,offline=cat.offline)
    for field in ('favorites','recent'):
        entries=records(settings,field)
        result[field],pending=resolve(cat,entries)
        result[field+'_origins']=entries
        result['pending']+= [dict(e,collection=field) for e in pending]
    result['missing']=list(dict.fromkeys(e['id'] for e in result['pending']))
    result['shared']=shared
    return result


def _shared_file():
    target=WORK/'跨作品素材.json'
    path=checked_path(target,{'.json'},write=True)
    if target!=path:raise ValueError('跨作品记录不能重定向')
    return path


def shared_settings():
    path=_shared_file()
    if not path.exists():return {}
    try:
        db=json.loads(path.read_bytes())
        if not isinstance(db,dict) or db.get('format')!='qx-collections-1':raise ValueError
        for field in ('favorites','recent'):
            keys,origins=_keys(field)
            ids,rows=db.get(keys,[]),db.get(origins,[])
            if not isinstance(ids,list) or not isinstance(rows,list) or len(ids)!=len(rows):raise ValueError
            for uid,item in zip(ids,rows):
                if (not isinstance(item,dict) or not isinstance(uid,str) or uid!=item.get('id')
                        or not isinstance(item.get('identity'),str) or not item['identity']):raise ValueError
        return db
    except (ValueError,TypeError,RecursionError) as exc:
        raise ValueError('跨作品素材.json 格式错误，已保留原文件') from exc


def _update(field,key,identity,enabled):
    # 并行打开多个 Blender 时，锁覆盖读、修改和原子发布。进程退出后系统释放锁。
    import os
    path=_shared_file()
    path.parent.mkdir(parents=True,exist_ok=True)
    lock=checked_path(path.with_suffix('.lock'),{'.lock'},write=True)
    if lock!=path.with_suffix('.lock'):raise ValueError('收藏锁路径异常')
    with lock.open('a+b') as f:
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX | fcntl.LOCK_NB)
        settings=shared_settings()
        save(settings,field,key,enabled=enabled,identity=identity)
        settings['format']='qx-collections-1'
        atomic_write(path,json.dumps(settings,ensure_ascii=False,allow_nan=False).encode(),replace=True)


def shared_save(key,*,enabled=True,identity=None):
    if type(enabled)!=bool:raise ValueError('收藏开关需要布尔值')
    _update('favorites',key,identity,enabled)
    return dict(shared=True,assetId=str(key),enabled=enabled,
                message='已加入跨作品收藏' if enabled else '已取消跨作品收藏')


def shared_recent(settings):
    entries=records(settings,'recent')
    if entries and entries[0]['identity']:
        _update('recent',entries[0]['id'],entries[0]['identity'],True)

