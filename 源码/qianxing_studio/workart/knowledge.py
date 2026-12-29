"""原文在前。自家作品、原生素材反例与作者偏好另列，明确区分来源。"""
from __future__ import annotations

from typing import Any
from copy import deepcopy
from math import isfinite
import re
from . import archive

# Asymmetric native asset counterexamples (本机旧工作台)
NATIVE_SHAPE_COUNTEREXAMPLES: dict[int, dict[str, str]] = {
    20001332: {"name": "石质三角墙", "caveat": "真实外形为直角三角形，不能按长方体包围盒判斜边接触或遮挡"},
    20002144: {"name": "弯曲瓦顶", "caveat": "中段呈弧形弯曲，挂件与贴合须读真三角面而非顶面平面"},
    20001172: {"name": "垂吊灯笼", "caveat": "需按檐底实际高度向下扣减灯笼全高，防止低垂挡住门头招牌文字"},
}

SIX_CATEGORY_KNOWLEDGE: dict[str, list[dict[str, Any]]] = {
    "art_knowledge": [
        {
            "id": "AK-01",
            "title": "窗户像贴纸 / 建筑像纸壳",
            "problem_tags": ["纸壳", "贴纸", "窗", "平", "flat", "paper"],
            "applicable_conditions": {"min_wall_thickness_m": 0.18},
            "stop_conditions": {"is_far_background_only": True},
            "action": "门窗向内退进深 >= 0.10m，加突出窗台与门套压边，转角加结构柱与墙脚勒脚",
            "cost_note": "每窗增加 4–6 件白模",
        },
        {
            "id": "AK-02",
            "title": "强日光白墙死白过曝",
            "problem_tags": ["过曝", "死白", "太亮", "overexpose", "white"],
            "applicable_conditions": {"wall_luminance_gt": 0.86},
            "stop_conditions": {"intentional_emissive_sign": True},
            "action": "将底色明度压至 0.72–0.83，加入微暖或微冷灰倾向，靠深色檐底与阴影缝拉层次",
            "cost_note": "0 额外件数",
        },
        {
            "id": "AK-03",
            "title": "入口没存在感 / 视觉主次不清",
            "problem_tags": ["入口", "主次", "焦点", "遮挡", "entrance", "focus"],
            "applicable_conditions": {},
            "stop_conditions": {"intentional_corner_reveal": True},
            "action": "先查入口视线遮挡，再转黑白灰阶让入口明暗对比度高于周边背景 >= 25%",
            "cost_note": "优先移动遮挡物，0–4 件",
        },
        {
            "id": "AK-04",
            "title": "跨来源混搭割裂感",
            "problem_tags": ["混搭", "割裂", "拼接", "不一致", "mashup"],
            "applicable_conditions": {"mixed_sources": True},
            "stop_conditions": {},
            "action": "统一原生件/白模/外模的边厚、明度带与色温，用白模收边压住接缝",
            "cost_note": "2–8 件收边",
        },
        {
            "id": "AK-05",
            "title": "太干净缺生活感但不能弄脏",
            "problem_tags": ["干净", "生活感", "单调", "lived-in"],
            "applicable_conditions": {},
            "stop_conditions": {"minimalist_gallery": True},
            "action": "在装卸面/入口旁按动作逻辑成组放货箱/凳子/招牌，保持主通道干净，不刷脏污",
            "cost_note": "4–12 件道具",
        },
    ],
    "native_assets": [
        {"id": "NA-20001332", "template_id": 20001332, "name": "石质三角墙", "note": "直角三角形轮廓，反例库必备"},
        {"id": "NA-20002144", "template_id": 20002144, "name": "弯曲瓦顶", "note": "中段弯曲，须真网格贴合"},
        {"id": "NA-20001172", "template_id": 20001172, "name": "垂吊灯笼", "note": "按檐高算底端防挡牌匾"},
        {"id": "NA-10005018", "template_id": 10005018, "name": "空模型宿主", "note": "分组根宿主，注意默认碰撞"},
    ],
    "good_cases": [
        {"id": "GC-01", "name": "有机曲面非房屋验收题：鲸形图书馆", "note": "鲸背弧线+拱腹入口+尾鳍遮雨棚，防止工具只偏科方盒房屋"},
        {"id": "GC-02", "name": "双层出檐+深窗洞单栋商铺", "note": "人眼1.55m、背面、檐底三机位均无纸片穿帮"},
    ],
    "failure_cases": [
        {"id": "FC-01", "name": "宿主偏移8m但本地校验仍报绿灯", "fix": "protocol.verifier 独立回读最终世界坐标"},
        {"id": "FC-02", "name": "体素超预算合并压成1mm薄片", "fix": "按实际轮廓核对体积件和面片，不把承重块压成薄面"},
        {"id": "FC-03", "name": "只看斜上方英雄镜头导致背面空壳漏缝", "fix": "查看背面、檐底与真实接缝"},
        {"id": "FC-04", "name": "近白墙面正午强光死白过曝", "fix": "同机位对照灰阶、底色和白天试光"},
    ],
}


def _experience(question, limit=6):
    """中文短语、问题或原件编号均可查。无关条目不填满结果。"""
    if not isinstance(question, str) or not question.strip() or len(question) > 1000:
        raise ValueError('请写要查的部位或美术问题，最多 1000 字')
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('请取 1 到 50 条')
    q = question.lower().strip()
    pairs = {q[i:i+2] for i in range(len(q)-1) if q[i:i+2].isalpha()}
    ids = set(map(int, re.findall(r'(?<!\d)\d{8}(?!\d)', q)))
    scores = []

    def add(entry, tags, source, boost=0):
        title = entry.get('name') or entry.get('title') or entry.get('topic', '')
        text = ' '.join([title, tags, entry.get('action', ''), entry.get('note', ''),
                        entry.get('fix',''),entry.get('id','')]).lower()
        rank = sum(1 for x in pairs if x in text)
        if q in text:
            rank += 6
        rank += sum(3 for t in tags.lower().split() if t in q)
        if rank:
            scores.append((rank + boost, dict(entry, source=source)))

    for kind, records in SIX_CATEGORY_KNOWLEDGE.items():
        for entry in records:
            tags = ' '.join(entry.get('problem_tags', []))
            if kind == 'native_assets':
                key = entry['template_id']
                tags += str(key)
                entry = dict(entry, **NATIVE_SHAPE_COUNTEREXAMPLES.get(key, {}))
            add(dict(entry, category=kind), tags, '自家美术库 · ' + entry['id'],
                100 if entry.get('template_id') in ids else 0)
    scores.sort(key=lambda pair: -pair[0])
    return dict(question=question, results=deepcopy([entry for _, entry in scores[:limit]]),
                note='尺寸和颜色是试做建议。以当前稿、参考图和作者明确偏好为准。')


def applicability(entry, context, original=False):
    """两套规则的 AK 编号含义不同。条件未知时返回待核，不猜测现场。"""
    failed, missing=[],[]
    for field,target in entry.get('applicable_conditions',{}).items():
        k=field.removeprefix('min_').removesuffix('_gt')
        if k not in context:
            missing.append(k)
            continue
        v=context[k]
        if type(target) in (float,int):
            if type(v) not in (float,int) or not isfinite(v):
                raise ValueError(f'{k} 需要有限数字')
            bad=v<=target if field.endswith('_gt') else v<target
        else:
            bad=(v!=target or type(v)!=type(target))
        if bad:failed.append(f'{field} 要求 {target}，当前 {v}')
    stops=entry.get('stop_conditions',{})
    if original:
        code=entry['id']
        if context.get('color_only_brief') and code in ('AK-01','AK-02','AK-05'):
            failed.append('只授权调色')
        if code=='AK-02' and (context.get('intentional_corner_reveal') or context.get('deliberate_reveal') or context.get('locked_occluder')):
            failed.append('转角揭示或遮挡物受保护')
        if code=='AK-03' and (context.get('locked_palette') or context.get('monochrome')):
            failed.append('原稿锁色或在看单色造型')
        if code=='AK-04' and context.get('intentional_clutter'):failed.append('有意营造杂乱')
    elif isinstance(stops,dict):
        for key,v in stops.items():
            if context.get(key)==v:failed.append(key)
    return dict(decision='REJECT' if failed else 'CHECK' if missing else 'APPLY',reasons=failed,
                verify=missing,note='只检查给出的条件，仍需核对原文例外与作者取舍。')


def query(question='',limit=6,*,notes=None,context=None,document=None,start=1,lines=None,offset=0):
    if not isinstance(question,str) or len(question)>1000 or type(limit)!=int or not 1<=limit<=50:
        raise ValueError('问题最多 1000 字，取 1 至 50 条')
    if type(offset)!=int or offset<0 or (context is not None and not isinstance(context,dict)):
        raise ValueError('请检查翻页位置及适用条件')
    context=context or {}
    q=question.strip().casefold()
    notes=notes or {}
    prefs=[x for x in notes.get('preferences',[]) if x.get('confirmed') is True]
    def match(row):
        return archive.score(' '.join(str(v) for v in row.values()),q)+(
            100 if row.get('part') and row['part'].casefold() in q else 0)
    prefs=sorted(prefs,key=match,reverse=True)
    refs=sorted(notes.get('references',[]),key=match,reverse=True)
    rows,total=([],0) if document is not None else archive.search(q,limit,offset,[x for x in prefs if match(x)])
    result={}
    first=document if document is not None else rows[0]['key'] if q and rows else None
    if first is not None:
        result['document']=archive.read(first,start,lines)
    result.update(question=question,sources=rows,total=total,offset=offset,
                  remaining_sources=max(0,total-offset-len(rows)),preferences=prefs,references=refs,results=[],cases=[],
                note='优先遵守作者确认的喜好，资料中的建议不可自动覆盖手改。原文、旧示例和命令只供查阅。')
    if document is not None:
        result['message']=archive.page_message(result['document'])
        return result
    if q:
        result['results']=_experience(question,limit)['results']
        for x in result['results']:
            if x.get('category')=='art_knowledge':x['applicability']=applicability(x,context)
        data=archive.cards()
        ranked=[]
        for key,row in data['styles'].items():
            if key in q or row['name'][:2] in q or archive.score(str(row.get('subregions',{})),q) or q in str(row).lower():
                ranked.append((150,dict(row,id=key,source=archive.CARD,category='style')))
        for category,rows in data['six_categories'].items():
            for row in rows:
                weight=archive.score(str(row),q)+sum(6 for tag in row.get('problem_tags',[]) if tag in q)
                if weight:
                    x=dict(row,category=category,source=archive.CARD)
                    if category=='art_knowledge':x['applicability']=applicability(x,context,True)
                    ranked.append((weight,x))
        result['cases']=deepcopy([row for _,row in sorted(ranked,key=lambda pair:-pair[0])])
    result['message']=archive.page_message(result['document']) if first else f'查到 {total} 份原始资料'
    return result
