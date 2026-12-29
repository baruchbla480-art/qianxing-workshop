# 取自纳西妲 59216889c06b backend/core/（GPL-3.0），保留离线流程。工坊使用 Blender 的 Z 向上坐标。
from pathlib import Path
FIELDS = [
    ('idea', '一句话想法', '想做什么场景？玩家进来后会做什么？', True),
    ('gameType', '游戏类型', '是探索，解谜，战斗，跑酷，社交展示，还是其他类型？', True),
    ('camera', '玩家视角', '使用第一人称，第三人称，俯视或固定镜头？镜头能否自由旋转？', True),
    ('theme', '关卡主题', '时代，地点，建筑风格与情绪是什么？最想保留哪三个关键词？', True),
    ('mechanics', '交互与动线', '玩家的目标，核心操作，入口和终点是什么？纯展示也请明确。', True),
    ('scope', '规模与时长', '目标人数，游玩时长和大致占地多大？不确定时让 AI 提议后确认。', True),
    ('references', '参考图或描述', '有参考图吗？请交给支持看图的 AI，并说明要参考布局，风格还是配色。没有图可描述。', False),
    ('mustHave', '必须保留', '哪些空间，地标，建筑和物件必须有？哪些内容不能出现？', False),
    ('mood', '氛围与时间', '晴天，阴天，雨夜还是黄昏？希望安静，热闹，压迫还是温暖？', False),
    ('budget', '目标设备与预算', '面向手机还是电脑？有没有负载目标，物件预算和已经测到的瓶颈？', False),
]
STAGES = [
    dict(id='brief', title='需求分析', output='需求卡，已知约束，待答问题', check='复述玩家体验与边界，用户确认后进入概念。', where='向导 / AI 对话'),
    dict(id='concept', title='概念拆解', output='功能，视觉，结构，资产四张清单', check='区分必须，可选和缺项，不要把四合院直接当四栋随机房屋。', where='AI 分析 / 资产搜索'),
    dict(id='plan', title='二维平面规划', output='有尺寸，入口，分区，动线和视线的平面图', check='提供可比较方案，确认平面与尺度后再写入三维场景。', where='教程示意 / 外部 AI / 编辑器俯视'),
    dict(id='build', title='主体搭建与通行验证', output='少量完整原生建筑，关键路线和主地标', check='先测门洞，转角，镜头遮挡与出生到目标的路线，再增加细节。', where='千星工坊 / 千星实机'),
    dict(id='terrain', title='地形塑造', output='高差，坡路，河道，地形接缝的制作清单', check='沿用已确认地面高度，原生地形编辑在千星中完成。', where='千星原生地形工具'),
    dict(id='procedural', title='程序化布置规则', output='固定种子，白名单，密度，间距，禁区和分层规则', check='先在小区域试布，主路，目标点，交互区保持留白。', where='已有规则布局 / 外部 AI 的坐标布置'),
    dict(id='dressing', title='资产填充与远中近景', output='按玩家镜头组织的轮廓，地标与叙事细节', check='先远景边界，再中景结构，最后近景细节，避免随机撒满。', where='千星工坊 原生资产布景'),
    dict(id='lighting', title='氛围打光', output='时间，主光方向，冷暖，焦点和灯具清单', check='工坊试光只供预览，最终效果须由玩家镜头复核。', where='千星环境与灯光设置'),
    dict(id='validation', title='性能优化与实机验收', output='实机截图，同区域负载对照，问题与版本记录', check='固定布景独立静态导出，按最差镜头测量，不把三角面或组件数当官方负载。', where='GIA 导出 / 千星实机'),
]
UNKNOWN = {'不知道', '不确定', '待定', '未定', 'unknown', 'tbd', '让ai决定'}

def normalize_brief(value):
    if not isinstance(value, dict):
        raise ValueError('需求卡必须为 JSON 对象')
    result = {}
    for key, _, _, _ in FIELDS:
        text = value.get(key, '')
        if not isinstance(text, str):
            raise ValueError('需求字段必须为文字：' + key)
        if len(text) > 3000:
            raise ValueError('需求字段过长：' + key)
        result[key] = text.strip()
    return result


def instructions():
    return (Path(__file__).parent / '给AI.md').read_text(encoding='utf8')

def guide(brief=None, stage='brief'):
    brief = normalize_brief(brief or {})
    current = next((s for s in STAGES if s['id'] == stage), None)
    if current is None:
        raise ValueError('未知流程阶段')
    missing = [dict(field=key, label=label, question=question) for key, label, question, required in FIELDS
               if required and (not brief[key] or brief[key].casefold() in UNKNOWN)]
    return dict(brief=brief, fields=[dict(id=k, label=l, question=q, required=r) for k,l,q,r in FIELDS], stages=STAGES, currentStage=current, missingQuestions=missing,
                readyForConcept=not missing, nextQuestions=missing[:3], instructions=instructions(),
                capabilityNote='本流程整理需求和制作任务。不会自动创建交互，雕刻游戏地形，写入游戏灯光或测量官方负载。')
