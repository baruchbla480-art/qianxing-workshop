"""GIA 对比、模式另存和保留原结构的整体转向。GPL-3.0。"""
from .difference import files


def handles(cmd):
    return cmd in {'gia_diff', 'gia_mode', 'gia_repack_source', 'model_preview', 'model_cancel', 'model_commit'}


def dispatch(doc, obs, r, actor='user'):
    cmd = r['cmd']
    if cmd in {'gia_diff', 'gia_mode'}:
        return files(r)
    from . import pose
    if cmd == 'model_preview':
        return pose.preview(doc, obs, r, actor)
    if cmd == 'model_commit':
        return pose.commit(doc, obs, r, actor)
    if cmd == 'model_cancel':
        preview = pose.current()
        if preview and preview.get('owner') == 'user' and actor != 'user':
            raise ValueError('这是手动预览，只有用户能取消')
        if preview and r.get('token', preview['token']) != preview['token']:
            raise ValueError('这条预览已经失效')
        return dict(cancelled=pose.discard() is not None, revision=doc.revision)
    if cmd == 'gia_repack_source':
        from .. import exchange
        from ...config import EXPORT, filename
        key = r.get('source') or pose.source_key(doc, obs)
        source = doc.gia_mapping.get('imports', {}).get(key)
        if not source:
            raise ValueError('没有这份旧稿，请选中原文件中的一个零件')
        out = r.get('path') or EXPORT / (filename(source['name'] + ' · 回编') + '.gia')
        return exchange.export(doc, obs, dict(cmd='export', mode='preserve', source=key, path=out))
    raise ValueError(f'不认识的文件操作 {cmd}')


def register():
    from . import panel
    panel.register()


def unregister():
    from . import panel
    panel.unregister()


def draw(layout, context):
    from . import panel
    panel.draw(layout, context)
