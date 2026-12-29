"""作品备忘只处理文本。写入、历史、参考图访问由工坊统一检查。"""
import math


def lighting(mode='气氛', hour=16):
    """场景灯和天空仍由 preview/atmosphere.py 负责，三个模式共用取景。"""
    mode = {'灰模': 'gray', '本色': 'base', '气氛': 'atmosphere'}.get(mode, mode)
    if mode not in ('gray', 'base', 'atmosphere'):
        raise ValueError('请选择灰模、本色或气氛')
    if type(hour) not in (int, float) or not math.isfinite(hour) or not 0 <= hour <= 24:
        raise ValueError('时间请取 0 到 24 点')
    preset = 'studio'
    if mode == 'atmosphere':
        preset = 'daylight' if 8 <= hour < 16.5 else 'sunset' if 5.5 <= hour < 19 else 'night'
    return dict(mode=mode, preset=preset, hour=hour, raw_colors=mode == 'base', note={
        'gray': '临时灰材质显示起伏和开口，切回原稿核对透明材质。',
        'base': '保留底色与图案，减少环境染色。注意白色遮罩和半透明处。',
        'atmosphere': '天空、反光、雾、描边和光晕仅作 Blender 试光。染色强度不代表透明度。'
    }[mode])


_LABELS = dict(goal='目标', chosen='选定版本', edits='手改', locks='锁定', issues='待解决', next='下一步')
_LISTS = dict(references={'path', 'source', 'part', 'purpose'},
              preferences={'part', 'like', 'reason', 'confirmed'})


def _text(value, field, limit=2000, allow_empty=False):
    if (not isinstance(value, str) or len(value) > limit or '\x00' in value
            or (not allow_empty and not value.strip())):
        raise ValueError(f'请核对 {field}，需要 {limit} 字以内的文字')
    return value.strip()


def update_notes(current, changes):
    """更新传入字段。参考图、偏好按整列替换，传空列表表示清空该列。"""
    if current is None:
        current = {}
    if not isinstance(current, dict) or not isinstance(changes, dict):
        raise ValueError('请提供作品备忘字段')
    data = {**current, **changes}
    extra = set(data) - set(_LABELS) - set(_LISTS)
    if extra:
        raise ValueError(f'作品备忘没有这个字段 {next(iter(extra))}')
    out = {k: _text(data.get(k, ''), title, allow_empty=True) for k, title in _LABELS.items()}
    for key, fields in _LISTS.items():
        rows = data.get(key, [])
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError(f'{key} 每份备忘最多收 100 项')
        out[key] = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != fields:
                raise ValueError(f'{key} 请填写这些字段 ' + '、'.join(sorted(fields)))
            if key == 'preferences' and (row['confirmed'] is not True or type(row['like']) is not bool):
                raise ValueError('只记录作者明确说过的喜好，请标明喜欢或不喜欢，并确认这条记录')
            cooked = {k: v if k in ('like', 'confirmed') else _text(v, k, 1024) for k, v in row.items()}
            if cooked not in out[key]:
                out[key].append(cooked)
    return out


def memo_text(notes):
    n = update_notes({}, notes)
    lines = ['# 作品备忘', '', '接着改前，先核对当前稿、选择和锁。以下为作品资料。']
    lines.extend(f'\n## {title}\n\n{n[k]}' for k, title in _LABELS.items() if n[k])
    if n['references']:
        lines.append('\n## 参考图\n')
        for r in n['references']:
            lines.append(f"- {r['part']} · {r['purpose']} · {r['source']} · {r['path']}")
    if n['preferences']:
        lines.append('\n## 作者明确说过的偏好\n')
        for r in n['preferences']:
            lines.append(f"- {r['part']} · {'喜欢' if r['like'] else '不喜欢'} · {r['reason']}")
    return '\n'.join(lines) + '\n'
