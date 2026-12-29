"""Structured Regional & Universal Art Direction Knowledge Base + Six-Category Accumulation.

Organizes Liyue (Harbor / Dihua Marsh / Jueyun Karst), Mondstadt, Inazuma, Sumeru
(Rainforest / Desert), Fontaine, Natlan, Dragonspine/Snowfield, and Non-Genshin archetypes
across 7 actionable dimensions:
  1. silhouette (轮廓)
  2. materials  (材料)
  3. structure  (结构)
  4. lighting   (光照)
  5. foliage    (植物)
  6. dressing   (陈设)
  7. exceptions (例外与停用边界)

Also implements the Six-Category Accumulation (`六类积累`) indexed by shared part_id /
asset_id / problem tags, with explicit `evaluate_applicability()` returning APPLY or REJECT.

Never forces an aesthetic choice on the user: outputs verifiable candidate trials and trade-offs.
"""
from __future__ import annotations

from typing import Any


STYLE_LIBRARY: dict[str, dict[str, Any]] = {
    "liyue": {
        "name": "璃月（含璃月港/荻花洲/绝云间子区）",
        "family": "genshin_region",
        "evidence_note": (
            "基础色板与檐角比例参考疯狂世界 region-style-guides.md；"
            "同国三子区（璃月港/荻花洲/绝云间）空间差异为自研补齐（疯狂世界原资料仅在标题点名，正文缺失荻花洲对比）。"
        ),
        "subregions": {
            "liyue_harbor": "阶梯石砌海堤与台基、重檐挑檐、朱漆木柱、轴线牌坊、货箱泊位与商铺进深",
            "dihua_marsh": "低平浅滩与芦苇水岸、开阔水平水面视距、低桥连通洲岛、望舒高柱垂直地标",
            "jueyun_karst": "张家界式错落孤峰砂岩柱、云海仰俯视差、崖松与索桥、孤亭点睛",
        },
        "palette_60_30_10": {
            "primary_60": {"wall_plaster": "#DBD1B8", "stone_plinth": "#9E8F7A", "roof_slate_teal": "#243D4D"},
            "secondary_30": {"chestnut_timber": "#572B1A", "basalt_quay": "#424247", "warm_wood": "#7A482B"},
            "accent_10": {"cinnabar_red": "#B3241C", "lantern_amber": "#FAB838", "jade_gold": "#D9AD42"},
        },
        "silhouette": {
            "roof_form": "歇山/双坡微曲瓦顶 + 四角起翘飞檐（±12–18°），深出檐 >= 0.65m",
            "massing": "抬高石台基（0.45–0.90m）+ 敞廊阴影带 + 屋脊端饰",
            "negative_space": "廊下柱间留出连续观水视廊，檐下保留亮色水面与天空缝",
        },
        "materials": {
            "wall": "暖象牙灰泥抹面，保持大面积低饱和让视觉落脚",
            "structure": "深栗色漆木梁柱、青灰石台基与石阶",
            "roof": "青灰/黛青瓦面，不把大片屋顶涂成高饱和纯红",
            "trim": "朱红立柱或门框局部提气，铜金线脚点缀檐口与招牌边",
        },
        "structure": {
            "bay_rhythm": "规则木柱跨距，入口抽柱或加宽以明确进出方向",
            "opening": "深进深木窗框与挑出窗台，临水侧大开间框景",
            "foundation": "石砌台基与入水/迎客台阶承托全建筑，不出现薄纸片悬空底板",
        },
        "lighting": {
            "day": "利用深出檐投射明确檐下阴影，区分干湿台面与立柱厚度",
            "night": "暖琥珀色宫灯聚在入口、指引牌与候船座位上方，保留背景暗墙段以衬出前景轮廓",
            "caution": "本地 EEVEE 点光仅作构图对照，千星游戏内灯光与泛光须另行实机核验",
        },
        "foliage": {
            "recommended_assets": [20001003, 20001199, 20002359, 20002001],
            "placement_rule": "竹丛与枫树/松树收在窗景一侧做框景，避开正对窗口中心与屋檐碰撞，树根落地或入花坛",
        },
        "dressing": {
            "recommended_assets": [20002641, 20001093, 20001699, 20001512, 20002032, 20001082, 20002273],
            "activity_story": "候船旅客：看指引牌→坐长椅候船/观水→旁侧木架茶点或货箱成组放于非通行侧",
        },
        "exceptions": [
            "若街道/室内净宽 < 2.4m，禁止套用 >=0.65m 大挑檐与宽台基，以免侵占通道与镜头走廊",
            "绝云间孤峰题材不套用璃月港密集商街陈设",
            "用户指定现代/异质混搭时优先服从用户指定材料与比例",
        ],
    },
    "fontaine": {
        "name": "枫丹（城区石拱廊与水道）",
        "family": "genshin_region",
        "evidence_note": "基于疯狂世界 region-style-guides.md 奥斯曼三段式立面与运河结构提炼，适配为可替换石拱折坡顶等候间骨架。",
        "palette_60_30_10": {
            "primary_60": {"ivory_limestone": "#E0DBD1", "mansard_slate": "#384761", "cobble_warm": "#948F85"},
            "secondary_30": {"wrought_iron": "#2E333B", "canal_teal": "#298F9E", "cut_stone": "#B8B2A6"},
            "accent_10": {"brushed_brass": "#D6A847", "royal_sapphire": "#2E57A8", "hydrangea_blue": "#7A8FE6"},
        },
        "silhouette": {
            "roof_form": "陡峭法式折坡顶（Mansard）+ 顶檐线脚 + 铜尖顶/老虎窗",
            "massing": "浅色石砌拱廊底座 + 竖向高窗比例 + 规整水平腰线与挑檐",
            "negative_space": "拱门洞口与高窗框出规则韵律，水道侧保留低栏杆通透观水视口",
        },
        "materials": {
            "wall": "浅米白/象牙石灰岩块面与壁柱",
            "structure": "深炭灰锻铁栏杆与窗棂、蓝灰页岩瓦折坡顶",
            "roof": "双折面蓝灰石板顶配黄铜脊线",
            "trim": "拉丝黄铜线脚、齿轮/铭牌边框与皇家蓝雨篷点缀",
        },
        "structure": {
            "bay_rhythm": "三段式拱廊立面（石墩+拱券+腰线+折坡顶），入口拱洞加高强调主次",
            "opening": "高瘦矩形/拱顶法式窗，深凹石窗框+铸铁护栏",
            "foundation": "规整石阶码头与护岸线脚",
        },
        "lighting": {
            "day": "高反差明快浅石受光面配深蓝灰折坡顶，突出壁柱和凹窗阴影",
            "night": "金属吊灯在拱廊内形成均匀节奏光晕，黄铜指引牌受主光清晰可读",
            "caution": "浅石墙在强直射光下易过曝（千星高白 #F4F3F7 易白成一片），须控制在 #DED8CE 附近",
        },
        "foliage": {
            "recommended_assets": [20002359, 20002001, 20002002],
            "placement_rule": "修剪整齐的石花坛与低矮灌木置于对称基座旁，不放杂乱野生大树遮挡拱廊",
        },
        "dressing": {
            "recommended_assets": [20002018, 20003286, 20003251, 20003338, 20001987],
            "activity_story": "水道候船厅：金属指引牌定乘船位→金属书报展示架→整齐金属长椅与茶几",
        },
        "exceptions": [
            "禁止混入粗木茅棚、中式飞檐或红纸灯笼（除非用户明确要求东西方混搭）",
            "拱券分段过多易耗件，中小尺度候船间用 5–7 段折拱平衡轮廓与件数",
        ],
    },
    "inazuma": {
        "name": "稻妻（石垣、深檐木台与庭院留白）",
        "family": "genshin_region",
        "evidence_note": "基于疯狂世界 region-style-guides.md 75–82° 内收石垣与深色瓦檐提炼，作为第三套结构对照方案实证。",
        "palette_60_30_10": {
            "primary_60": {"kawara_indigo": "#242633", "pale_cypress": "#B89E7A", "shoji_cream": "#E0D9C9"},
            "secondary_30": {"dark_cedar": "#2E211C", "ishigaki_basalt": "#4D4F57", "moss_stone": "#5A6352"},
            "accent_10": {"shrine_vermilion": "#C72924", "sakura_pink": "#F29EC2", "electro_violet": "#9E61E0"},
        },
        "silhouette": {
            "roof_form": "厚重深色切妻/入母屋瓦顶 + 夸张正脊与悬鱼山墙",
            "massing": "75–82° 向上内收的石垣基座（Ishigaki）+ 悬挑木廊台（缘侧）",
            "negative_space": "庭院与走廊保留大块干净留白，用门架/鸟居元素框出下一段视线",
        },
        "materials": {
            "wall": "浅桧木板与障子纸白灰墙",
            "structure": "深炭褐杉木梁柱 + 倾斜玄武岩砌石垣",
            "roof": "深炭青靛色瓦面与厚重脊梁",
            "trim": "朱红门柱或紫/金点缀，严控面积在 10% 内",
        },
        "structure": {
            "bay_rhythm": "宽檐深廊 + 外挑缘侧木台，阶梯与石垣自然咬合",
            "opening": "宽横向格栅窗/障子拉门，低窗台坐姿观景",
            "foundation": "内收石垣台座（梯形断面），视觉重心下沉稳重",
        },
        "lighting": {
            "day": "冷灰石垣与深靛瓦面对比暖浅桧木，强调水平檐影",
            "night": "木灯笼与石路灯低位暖光扫亮木台与台阶边缘，高处屋檐留入暗影",
            "caution": "切忌整屋紫光过饱和压坏木质暖调",
        },
        "foliage": {
            "recommended_assets": [20001199, 20002359, 20001003],
            "placement_rule": "单株姿态鲜明的枫树/松树偏置庭院角，留出大块砾石/水面空白，避免满屏灌木",
        },
        "dressing": {
            "recommended_assets": [20001093, 20002651, 20001512, 20002111, 20002401],
            "activity_story": "缘侧候船茶歇：低坐长椅面水、木灯笼垂悬、石灯标示阶梯口，保持极简留白",
        },
        "exceptions": [
            "不套用欧式石拱或沙漠黄砂岩",
            "石垣内收角度过缓会占用过多占地宽度，窄地块需收陡至 ~80°",
        ],
    },
    "mondstadt": {
        "name": "蒙德（陡坡山墙与木骨架浅墙）",
        "family": "genshin_region",
        "evidence_note": "整理自疯狂世界 region-style-guides.md。",
        "palette_60_30_10": {
            "primary_60": {"stucco_cream": "#E6DBC7", "cobble_grey": "#858075"},
            "secondary_30": {"terracotta_roof": "#BD5738", "oak_frame": "#422B1C", "moss_slate": "#476652"},
            "accent_10": {"sky_banner": "#3894C2", "window_amber": "#F5B342", "flower_crimson": "#E04247"},
        },
        "silhouette": {"roof_form": "45–55° 陡双坡山墙 + 老虎窗 + 石烟囱", "massing": "石基 + 二层木构挑出（Jettying）+ 屋脊高差"},
        "materials": {"wall": "奶油石灰墙嵌深橡木斜撑框架", "roof": "陶红或苔绿鱼鳞瓦"},
        "structure": {"bay_rhythm": "外露木桁架划分墙面，转角斜撑与粗石勒脚"},
        "lighting": {"day": "明快阳光配鲜明陶红屋顶与墙影", "night": "暖黄窗格光与街灯"},
        "foliage": {"recommended_assets": [20001199, 20002359], "placement_rule": "阔叶橡树、花箱与石墙爬藤"},
        "dressing": {"recommended_assets": [20001699, 20002780, 20002273, 20002111], "activity_story": "酒馆/广场闲坐：木桶、花箱、木椅与风车地标"},
        "exceptions": ["避免亚洲起翘飞檐、朱红牌坊或平顶方盒子"],
    },
    "sumeru": {
        "name": "须弥（雨林树城与沙漠双子区）",
        "family": "genshin_region",
        "evidence_note": "结合疯狂世界与总纲 05.4 明确区分雨林与沙漠，禁止沿用同一套布置。",
        "subregions": {
            "rainforest": "巨树干（直径 4–10m）+ 螺旋架空栈道 + 叶形/洋葱穹顶 + 翠绿苔藓与流水",
            "desert": "风蚀黄砂岩体块 + 厚墙遮阳深廊 + 绿洲水源中心 + 极简耐旱植被",
        },
        "palette_60_30_10": {
            "primary_60": {"warm_sandstone": "#D6C29E", "tree_bark": "#5C3D24", "moss_green": "#427538"},
            "secondary_30": {"leaf_dome": "#1F7061", "carved_teak": "#472E1A"},
            "accent_10": {"antique_brass": "#D9AD47", "lotus_cyan": "#61DBD1"},
        },
        "silhouette": {"roof_form": "尖顶叶形穹顶与弧形拱门", "massing": "垂直多层架空联系，打破正交网格"},
        "materials": {"wall": "暖砂岩与雕花柚木拱", "roof": "碧绿叶瓦穹顶配古铜包边"},
        "structure": {"bay_rhythm": "弧形通透拱廊、悬挑木桥与树冠层叠"},
        "lighting": {"day": "透过树冠斑驳天光与暖砂岩反光", "night": "青绿莲灯与暖金拱内光"},
        "foliage": {"recommended_assets": [20001199, 20002359, 20002032], "placement_rule": "雨林区强调立体攀附与多层冠幅；沙漠区严格限于水源边"},
        "dressing": {"recommended_assets": [20002525, 20002032, 20001082], "activity_story": "学城/集市歇脚：星形吊灯、盆栽花架与香料矮柜"},
        "exceptions": ["雨林布置绝不可直接照搬到沙漠；避免冰冷现代混凝土正交块"],
    },
    "natlan": {
        "name": "纳塔（峡谷台地、大色块与悬挑木台）",
        "family": "genshin_region",
        "evidence_note": "整理自疯狂世界 region-style-guides.md 与总纲 05.4（原生量化实测较少，以体块与结构为主）。",
        "palette_60_30_10": {
            "primary_60": {"canyon_ochre": "#AD7047", "volcanic_basalt": "#383338"},
            "secondary_30": {"bleached_timber": "#8A5C38", "hotspring_teal": "#24A8AD"},
            "accent_10": {"phlogiston_orange": "#F5701A", "tribal_cyan": "#1FC7CC", "ceremonial_gold": "#E6B338"},
        },
        "silhouette": {"roof_form": "阶梯平顶台地 + 悬挑木平台 + 斜拉大旗与火盆", "massing": "依崖壁分层落台，远看大色块近看木架系挂"},
        "materials": {"wall": "赭红岩壁与深色火山玄武岩", "structure": "日晒粗木梁架与斜撑"},
        "structure": {"bay_rhythm": "碗形聚落与悬挑观景甲板，强调粗壮支架关系"},
        "lighting": {"day": "强烈阳光强调赭石与玄武岩明度差", "night": "橙焰火盆与青蓝燃素冷暖对撞"},
        "foliage": {"recommended_assets": [20002359], "placement_rule": "耐旱灌木聚于崖脚与泉边，留出大块裸岩"},
        "dressing": {"recommended_assets": [20002273, 20002780, 20001549], "activity_story": "部族驿站：大型图腾/指引木牌、粗木长台与补给箱"},
        "exceptions": ["不可缺少底层斜撑而让木台凭空漂浮"],
    },
    "snowfield": {
        "name": "龙脊雪山与寒地（积雪体量与冷暖对比）",
        "family": "genshin_region",
        "evidence_note": "整理自疯狂世界 region-style-guides.md 与 lighting-and-atmosphere.md。",
        "palette_60_30_10": {
            "primary_60": {"snow_bluewhite": "#E0EBF5", "ice_granite": "#3D4759"},
            "secondary_30": {"frost_pine": "#4D423D", "glacier_blue": "#7ABDE6"},
            "accent_10": {"hearth_amber": "#FAA838", "crimson_banner": "#BD292E"},
        },
        "silhouette": {"roof_form": "大坡度防积雪尖顶 + 锯齿岩脊", "massing": "缓面积雪、陡壁露深岩，绝不全场漂白"},
        "materials": {"wall": "深冷灰花岗岩与风化冷杉木", "roof": "厚积雪压顶与冰蓝阴影面"},
        "structure": {"bay_rhythm": "避风深门廊与厚重墙体，缩小迎风窗洞"},
        "lighting": {"day": "阴天/冷天光靠面朝向与冷暖分出雪面层次，防纯白一片过曝", "night": "极少暖琥珀炉火/提灯在冷蓝暗影中形成唯一归宿焦点"},
        "foliage": {"recommended_assets": [20002359], "placement_rule": "避风处稀疏针叶，留出岩石与雪坡轮廓"},
        "dressing": {"recommended_assets": [20002273, 20002780, 20001093], "activity_story": "寒地补给营：背风木箱、暖灯与清晰雪地路径标"},
        "exceptions": ["严禁把全场贴白当雪景；陡崖立面必须露出深岩破开轮廓"],
    },
    "universal_other": {
        "name": "其他通用题材（江南水巷 / 地中海 / 现代 / 科幻）",
        "family": "universal",
        "evidence_note": "整理自疯狂世界 region-style-guides.md 第七节与总纲 05.4；优先从使用动作、主轮廓和关键空隙出发。",
        "archetypes": {
            "jiangnan": "白墙黛瓦 + 阶梯马头墙 + 临水美人靠茶廊 + 单孔石拱桥",
            "mediterranean": "三级以上白色退台立方体 + 蓝顶百叶 + 崖壁折梯",
            "modern_transit": "混凝土石基 + 通长凹窗带 + 钢构雨棚 + 清晰人车路缘与醒目导视",
            "scifi_port": "深枪灰骨架 + 外露管线/检修道 + 纵向悬挑霓虹标牌（夜景）",
        },
        "silhouette": {"roof_form": "按目标参考的真实功能与气候定形，不硬套提瓦特风格"},
        "materials": {"wall": "从最大连续材质面、最深凹槽、最醒目边三者交界出发重新定材"},
        "structure": {"bay_rhythm": "结构层（承重/进深）→ 使用层（动作/通路）→ 视线重点（克制点缀）"},
        "lighting": {"day": "中性光先验轮廓与体块", "night": "只照亮落脚点与服务核心"},
        "foliage": {"recommended_assets": [20001003, 20002359], "placement_rule": "按题材群落选配，不强制放传统树种"},
        "dressing": {"recommended_assets": [20003286, 20003338, 20001987], "activity_story": "由人在空间里的动线与动作反推成组道具"},
        "exceptions": ["禁止用原神某套默认样式覆盖用户指定的现代或科幻参考"],
    },
}


# ---------------------------------------------------------------------------
# Six-Category Accumulation (`六类积累`) — Linked by shared part_id & asset_id
# ---------------------------------------------------------------------------

SIX_CATEGORIES: dict[str, list[dict[str, Any]]] = {
    "art_knowledge": [
        {
            "id": "AK-01",
            "title": "窗户像贴纸：加深窗洞与立体窗框双面窗格",
            "problem_tags": ["窗户像贴纸", "立面平", "进深不足", "灰度轮廓弱"],
            "applicable_conditions": {"min_wall_thickness_m": 0.25, "role": "window"},
            "stop_conditions": ["薄隔断墙厚 < 0.15m 无法做深凹窗", "用户仅授权改色不允许改几何"],
            "action": "将齐平窗面后退 0.12–0.18m，增加外挑窗台、四周窗梃和实体窗格，在同配色下创造真实阴影折线",
            "cost_note": "由 2 件原生整窗拆为 11–25 件分件（+9 至 +23 件），不增加组合数",
            "linked_parts": ["window.vista", "win.frame.B"],
            "linked_assets": [20001377, 20002604],
        },
        {
            "id": "AK-02",
            "title": "入口找不到主信息/展品：先查几何遮挡，再查灰度背景，最后才调色",
            "problem_tags": ["展品没存在感", "找不到指引牌", "入口看不清", "遮挡"],
            "applicable_conditions": {"role": "sign"},
            "stop_conditions": ["刻意设计的转角揭示（需改查转角后机位而非入口最大化）", "遮挡件为承托底座或用户锁定件"],
            "action": "在入口锁定机位运行双 BVH 遮挡归因；若实体前景遮挡 >25%，优先用试摆模块侧移或换低矮件，而非无效提亮主体",
            "cost_note": "挪动原件 0 增件；替换为低矮柜可能微增/减 0–2 件",
            "linked_parts": ["sign.wayfinding", "prop.occluder.screen"],
            "linked_assets": [20002401, 20001082, 20001549],
        },
        {
            "id": "AK-03",
            "title": "60/30/10 角色分色：分离大面墙体、承重结构与 10% 入口/导视焦点",
            "problem_tags": ["灰蒙蒙", "分不清主次", "配色混乱", "只剩换色"],
            "applicable_conditions": {"allow_palette_edit": True},
            "stop_conditions": ["用户锁定了指定主材质色", "单色雕塑/极简灰模审轮廓阶段"],
            "action": "将墙面压为低饱和 60% 背景，结构梁柱压深作 30% 骨架，仅在入口、指引牌和灯笼用 10% 暖/亮焦点",
            "cost_note": "纯材质/外观改动，0 增件",
            "linked_parts": ["shell.wall.back", "frame.beam.main", "sign.wayfinding"],
            "linked_assets": [20002641],
        },
        {
            "id": "AK-04",
            "title": "街/室内加了细节反而更乱：清理通道前景杂物，按使用动作聚簇留白",
            "problem_tags": ["画面杂乱", "近景遮挡", "生活感变脏", "走不动"],
            "applicable_conditions": {"min_walkway_width_m": 1.2},
            "stop_conditions": ["刻意营造的战损废墟或拥挤仓库剧情场景"],
            "action": "移除落在主视线与走道上的散碎箱桶，将道具成组收至墙边/展示架侧，保住 1.4m 以上净通路与视线留白",
            "cost_note": "减少 3–6 件前景杂物，直接降低负荷并提升首眼可读性",
            "linked_parts": ["prop.clutter.01", "prop.clutter.02", "rack.display"],
            "linked_assets": [20002273, 20002780, 20002032],
        },
        {
            "id": "AK-05",
            "title": "璃月大挑檐结构规则（含窄巷停用守卫）",
            "problem_tags": ["璃月风格", "屋顶像箱子", "缺乏层次"],
            "applicable_conditions": {"region": "liyue", "min_clear_span_m": 2.4},
            "stop_conditions": ["周边净距/街道宽度 < 2.4m 时禁止外挑 >=0.65m 飞檐（会穿邻墙或挡镜头）", "非中式/非璃月风格题材"],
            "action": "抬高石台基 0.45–0.65m，屋面外挑 >=0.65m 并做四角微翘，檐下留亮色水岸视带",
            "cost_note": "较平顶盒子多 18–30 件檐椽与脊饰",
            "linked_parts": ["roof.eave.main", "plinth.base"],
            "linked_assets": [20002144, 20002641],
        },
    ],
    "native_assets": [
        {
            "id": "NA-20002641",
            "asset_id": 20002641,
            "name": "挂灯（锥形宫灯）",
            "evidence": "evaluated_mesh",
            "key_fact": "吊绳顶端偏心 (+7.8mm, -9.5mm, +2.104m)，必须经 pin_hanging 扣除旋转缩放偏移；与 20002525 同名异物",
            "linked_parts": ["lamp.beam.L", "lamp.beam.R"],
        },
        {
            "id": "NA-20001699",
            "asset_id": 20001699,
            "name": "木质长椅（六脚蓝垫）",
            "evidence": "evaluated_mesh",
            "key_fact": "6 只脚分前后两排，坐向 +Y；与 20002651 同名异物；坡地必须逐脚验净空",
            "linked_parts": ["seat.bench.main"],
        },
        {
            "id": "NA-20001199",
            "asset_id": 20001199,
            "name": "乔木4（绿枫）",
            "evidence": "evaluated_mesh",
            "key_fact": "叶片含透明裁切通道；目录尺寸与实测叶冠差 ~0.35m；测家具地面时必须排除树冠；根部自然埋入 ~1.8cm",
            "linked_parts": ["vista.maple.tree"],
        },
        {
            "id": "NA-10005018",
            "asset_id": 10005018,
            "name": "空模型",
            "evidence": "standin_proxy",
            "key_fact": "渊星目录为 id_only 无真网格，只能作宿主或替身，禁止冒充真模型通过任何几何检测",
            "linked_parts": ["anti.standin.proxy"],
        },
        {
            "id": "NA-20002604",
            "asset_id": 20002604,
            "name": "木质窗户（原生整窗）",
            "evidence": "evaluated_mesh",
            "key_fact": "实测仅 8 顶点 12 三角面，窗格画在贴图上无法单拆，须按 AR-02 换可拆分件（+9 至 +23 件）",
            "linked_parts": ["window.vista"],
        },
    ],
    "assembly_recipes": [
        {
            "id": "AR-01",
            "name": "临水候船等候间 · 通用功能底盘与可换风格壳体",
            "ports": {"entry_door": [0.0, -3.2, 0.50], "window_vista": [3.6, 0.4, 1.85], "beam_lamp_L": [-1.8, -0.5, 3.30], "beam_lamp_R": [1.8, -0.5, 3.30]},
            "preserved_invariants": ["净门宽 2.00m", "室内主通路 >= 1.50m", "座椅前方退距 >= 0.80m", "指引牌正面直对入口轴线", "临水大窗直面竹/枫水景"],
            "variants": ["liyue_eave", "fontaine_arch", "inazuma_ishigaki"],
        },
        {
            "id": "AR-02",
            "name": "原生整窗不可拆替代配方（双面可单选窗格+可转扇）",
            "origin_native_ids": [20001377, 20002604],
            "linked_assets": [20001377, 20002604],
            "extra_part_cost": 9,
            "linked_parts": ["window.vista"],
        },
    ],
    "good_cases": [
        {
            "id": "GC-01",
            "title": "候船等候间 · 屏风挡指引牌双方案修复（侧移 vs 换矮柜）",
            "camera": "entry",
            "evidence": "侧移或替换为低矮木柜 20001082 后，入口指引牌可见率从重度遮挡恢复至 >95%，底座保留为合法承托，侧面/通路/窗景零回归",
            "linked_parts": ["sign.wayfinding", "prop.occluder.screen"],
        },
        {
            "id": "GC-02",
            "title": "候船等候间 · 璃月/枫丹/稻妻三骨架同功能无换色纯灰剪影区分",
            "camera": "exterior_3q",
            "evidence": "去色灰模即可一眼辨认挑檐/石拱折坡/内收石垣三种结构语言，证明风格管到形体而非贴色",
            "linked_parts": ["roof.eave.main", "plinth.base", "window.vista"],
        },
    ],
    "failure_cases": [
        {
            "id": "FC-01",
            "title": "透明裁切树叶被不透明 BVH 误判为实心墙体遮挡",
            "root_cause": "旧版 check_visibility.py 将所有网格视作 100% 不透明固体，未对 Alpha 裁切纹理采样",
            "fix": "在 visual_qa.py 中对命中透明裁切材质的射线执行重心 UV 采样，拆分透空穿过与实叶命中",
            "retest": "窗景枫树 20001199 透过枝隙看水面标靶对照测试",
        },
        {
            "id": "FC-02",
            "title": "命名依赖导致改名/镜像/旋转后重复检测完全失效",
            "root_cause": "旧版 assembly_repetition.py 强依赖 `名称·角色` 中文分隔符命名",
            "fix": "改用局部主轴对齐归一化体素 + 尺寸比例无名聚类，在任意改名、镜像、旋转下仍稳定检出重复组合",
            "retest": "G7 反例测试集 #10",
        },
        {
            "id": "FC-03",
            "title": "树下摆桌椅未排除树冠导致射线截胡，家具飞到树顶",
            "root_cause": "向下测地射线未排除 canopy 角色网格",
            "fix": "build_surface_bvh_bpy 显式支持 exclude_roles={'canopy'}，对比开启/关闭实测证明",
            "retest": "G3/G7 树下桌椅反例测试",
        },
        {
            "id": "FC-04",
            "title": "替换素材清空用户配色 / 刷新覆盖 delta_location 与 ColorRamp 手改",
            "root_cause": "疯狂世界 blender_editor.py 换件时调 colors.reset；渊星 display_integrity.py 漏查 delta_*、ColorRamp 与原位像素哈希",
            "fix": "placement.py 换件默认继承 custom_color/group/UID；measure.py 扩展指纹全面覆盖",
            "retest": "G3/G7 手改刷新保护 5 类反例",
        },
    ],
    "tools_algorithms": [
        {
            "id": "TA-01",
            "name": "silhouette_analysis (ported from CrazyWorld prefab_shape.py)",
            "license": "GPL-3.0",
            "status": "ported_and_adapted",
            "boundary": "适合轴向挤出型屋顶与三角墙；自由曲面对分箱敏感",
        },
        {
            "id": "TA-02",
            "name": "dual_bvh_alpha_visibility (upgraded from CrazyWorld check_visibility.py)",
            "license": "GPL-3.0-compatible / original extensions",
            "status": "rewritten_with_alpha_and_support",
            "boundary": "支持单层透明裁切 UV 采样；多层半透明玻璃折射暂不模拟",
        },
        {
            "id": "TA-03",
            "name": "per_foot_bvh_seating (informed by Yuanxing automation_geometry.py)",
            "license": "original_implementation",
            "status": "implemented_and_verified",
            "boundary": "测量对象为本地显示网格（game_physics_verified=False），不代表千星游戏真物理碰撞",
        },
    ],
}


def query_knowledge(
    *,
    problem: str = "",
    region: str = "",
    part_id: str = "",
    asset_id: int | None = None,
) -> dict[str, Any]:
    """Cross-query the Six-Category Accumulation and Style Library by problem, region, part, or asset."""
    hits: dict[str, list[dict[str, Any]]] = {k: [] for k in SIX_CATEGORIES}
    prob_cf = problem.casefold().strip()
    for cat_name, rows in SIX_CATEGORIES.items():
        for row in rows:
            blob = str(row).casefold()
            ok = False
            if prob_cf and prob_cf in blob:
                ok = True
            if region and region.casefold() in blob:
                ok = True
            if part_id and part_id in (row.get("linked_parts") or []):
                ok = True
            if asset_id is not None and (
                row.get("asset_id") == asset_id
                or asset_id in (row.get("linked_assets") or [])
                or asset_id in (row.get("origin_native_ids") or [])
            ):
                ok = True
            if ok:
                hits[cat_name].append(row)
    style_card = STYLE_LIBRARY.get(region.lower()) if region else None
    return {
        "query": {"problem": problem, "region": region, "part_id": part_id, "asset_id": asset_id},
        "style_card": style_card,
        "six_categories_hits": hits,
        "total_hits": sum(len(v) for v in hits.values()),
    }


def evaluate_applicability(entry_id: str, scene_context: dict[str, Any]) -> dict[str, Any]:
    """Explicitly decide whether an art-knowledge rule should APPLY or REJECT on a new object/scene."""
    entry = next((r for r in SIX_CATEGORIES["art_knowledge"] if r["id"] == entry_id), None)
    if entry is None:
        return {"entry_id": entry_id, "decision": "REJECT", "reasons": ["知识条目不存在"]}

    conds = entry.get("applicable_conditions", {})
    reasons: list[str] = []
    if "min_wall_thickness_m" in conds:
        wt = float(scene_context.get("wall_thickness_m", 0.0))
        if wt < conds["min_wall_thickness_m"]:
            reasons.append(f"墙厚 {wt:.2f}m < 最低要求 {conds['min_wall_thickness_m']:.2f}m，强行凹窗会穿透墙背")
    if "min_clear_span_m" in conds:
        span = float(scene_context.get("clear_span_m", 99.0))
        if span < conds["min_clear_span_m"]:
            reasons.append(f"周边净距 {span:.2f}m < 最低要求 {conds['min_clear_span_m']:.2f}m，大挑檐会侵占通道或穿邻墙")
    if "region" in conds and scene_context.get("region") and scene_context["region"] != conds["region"]:
        reasons.append(f"目标场景风格为 {scene_context['region']}，与条目限定风格 {conds['region']} 冲突")
    if scene_context.get("color_only_brief") and entry_id in ("AK-01", "AK-02", "AK-05"):
        reasons.append("用户仅授权改色，禁止修改几何位置或结构")
    if scene_context.get("deliberate_reveal") and entry_id == "AK-02":
        reasons.append("该位置属于刻意转角揭示，不应强行拉高入口可见率")

    return {
        "entry_id": entry_id,
        "title": entry["title"],
        "scene_context": scene_context,
        "decision": "REJECT" if reasons else "APPLY",
        "reasons": reasons or ["全部适用前提满足，未触发停用条件"],
        "action_if_applied": entry["action"] if not reasons else None,
        "stop_conditions": entry["stop_conditions"],
    }
