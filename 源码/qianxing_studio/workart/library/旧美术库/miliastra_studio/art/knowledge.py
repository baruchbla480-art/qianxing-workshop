"""本项目旧作经验与反例。原作者全文见疯狂世界 references/（058267536，GPL-3.0）
及旧美术库/ag_studio/art_styles.py。来自本机评图的提醒和判断条件保留。"""
from __future__ import annotations

from typing import Any
from pathlib import Path

# Asymmetric native asset counterexamples & MCP 5 real-world reminders (9_Gemini Section 4.4)
NATIVE_SHAPE_COUNTEREXAMPLES: dict[int, dict[str, str]] = {
    20001332: {"name": "石质三角墙", "caveat": "真实外形为直角三角形，不能按长方体包围盒判斜边接触或遮挡"},
    20002144: {"name": "弯曲瓦顶", "caveat": "中段呈弧形弯曲，挂件与贴合须读真三角面而非顶面平面"},
    20001172: {"name": "垂吊灯笼", "caveat": "需按檐底实际高度向下扣减灯笼全高，防止低垂挡住门头招牌文字"},
}

MCP_REALWORLD_REMINDERS: list[dict[str, str]] = [
    {"id": "MCP-R1", "rule": "千星原生网格地板实机表面可能低约 0.3m，关键入口/地基需保留实机复核余量"},
    {"id": "MCP-R2", "rule": "高度 <= 1.56m 的围栏在原神中可能被角色直接翻越，禁入边界不可只靠低矮栏杆"},
    {"id": "MCP-R3", "rule": "空模型宿主 10005018 仍可携带碰撞组件，导出时按需显式开关碰撞"},
    {"id": "MCP-R4", "rule": "接近纯白高明度墙面（如 #F4F3F7）在千星正午强日光下极易死白过曝，建议压低亮度至 <= 0.85"},
    {"id": "MCP-R5", "rule": "MCP addShapePrefab 替换模板不会自动更新场景中已摆放的旧实例，须单独刷新实例"},
    {"id": "PROVENANCE-404", "rule": "注：qianxing-format-docs 原仓已 404，与其同源的 11 体名义尺寸表仅算单一来源，不作独立双证"},
]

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
    "assembly_recipes": [
        {"id": "AR-01", "name": "无布尔开洞门墙+窗套", "module": "modeling.architecture.split_wall_with_openings"},
        {"id": "AR-02", "name": "双层挑檐硬山/歇山屋顶", "module": "modeling.architecture.build_roof_structure"},
        {"id": "AR-03", "name": "民用车 Basic/Classic/Van 分段结构", "module": "modeling.recipes.build_civil_vehicle_recipe"},
    ],
    "good_cases": [
        {"id": "GC-01", "name": "有机曲面非房屋验收题：鲸形图书馆", "note": "鲸背弧线+拱腹入口+尾鳍遮雨棚，防止工具只偏科方盒房屋"},
        {"id": "GC-02", "name": "双层出檐+深窗洞单栋商铺", "note": "人眼1.55m、背面、檐底三机位均无纸片穿帮"},
    ],
    "failure_cases": [
        {"id": "FC-01", "name": "宿主偏移8m但本地校验仍报绿灯", "fix": "protocol.verifier 强制校验最终世界坐标"},
        {"id": "FC-02", "name": "体素超预算合并压成1mm薄片", "fix": "convert.mesh_ops 严格区分 full_volume 体积块与薄片"},
        {"id": "FC-03", "name": "只看斜上方英雄镜头导致背面空壳漏缝", "fix": "art.deep_checks 强制生成背面与檐底验货机位"},
        {"id": "FC-04", "name": "近白墙面正午强光死白过曝", "fix": "art.deep_checks 黑白灰阶与过曝阈值自动预警"},
    ],
    "tools_algorithms": [
        {"id": "TA-01", "name": "Atrium 无布尔矩形分板开洞", "license": "MIT", "module": "modeling.architecture"},
        {"id": "TA-02", "name": "Blender 5.3 Sample Curve 三维曲面排件", "license": "GPL-3.0", "module": "modeling.arrays"},
        {"id": "TA-03", "name": "CPU/NumPy 可退回混合图元拟合 F06", "license": "GPL-3.0", "module": "convert.fitting"},
    ],
}


def query_art_knowledge(
    *,
    problem: str = "",
    region: str = "",
    asset_id: int | None = None,
) -> dict[str, Any]:
    """保留旧作查询。原文只读，不执行案例里的代码。"""
    q = problem.strip().lower()
    library = Path(__file__).resolve().parents[3]
    region_file = library / "旧美术库/ag_studio/art_styles.py"
    originals = library / "疯狂世界/references"
    matched_knowledge = [
        item for item in SIX_CATEGORY_KNOWLEDGE["art_knowledge"]
        if not q or any(tag in q or q in tag for tag in item["problem_tags"]) or q in item["title"].lower() or q in item["action"].lower()
    ]
    matched_failures = [
        fc for fc in SIX_CATEGORY_KNOWLEDGE["failure_cases"]
        if not q or q in fc["name"].lower() or q in fc["fix"].lower()
    ]
    asset_note = NATIVE_SHAPE_COUNTEREXAMPLES.get(asset_id) if asset_id else None
    return {
        "query": {"problem": problem, "region": region, "asset_id": asset_id},
        "region_styles": region_file.read_bytes().decode("utf-8-sig") if region else "",
        "art_knowledge": matched_knowledge,
        "crazyworld_originals": [str(p) for p in sorted(originals.glob("*.md"))],
        "assembly_recipes": SIX_CATEGORY_KNOWLEDGE["assembly_recipes"],
        "good_cases": SIX_CATEGORY_KNOWLEDGE["good_cases"],
        "failure_cases": matched_failures,
        "tools_algorithms": SIX_CATEGORY_KNOWLEDGE["tools_algorithms"],
        "native_counterexample": asset_note,
        "mcp_reminders": MCP_REALWORLD_REMINDERS,
    }


def evaluate_applicability(entry_id: str, scene_context: dict[str, Any]) -> dict[str, Any]:
    """Applicability/refusal gate returning APPLY or REJECT with verifiable reason."""
    entry = next((e for e in SIX_CATEGORY_KNOWLEDGE["art_knowledge"] if e["id"] == entry_id), None)
    if entry is None:
        return {"entry_id": entry_id, "decision": "REJECT", "reason": f"未知知识条目 {entry_id}"}
    for stop_k, stop_v in (entry.get("stop_conditions") or {}).items():
        if scene_context.get(stop_k) == stop_v:
            return {
                "entry_id": entry_id,
                "decision": "REJECT",
                "reason": f"触发禁用/停止条件 {stop_k}={stop_v}，尊重创作者设计意图不强套规则",
            }
    app = entry.get("applicable_conditions") or {}
    if "min_wall_thickness_m" in app and float(scene_context.get("wall_thickness_m", 0.25)) < app["min_wall_thickness_m"]:
        return {
            "entry_id": entry_id,
            "decision": "REJECT",
            "reason": f"墙厚不足 {app['min_wall_thickness_m']}m，先加厚墙体再开进深窗洞",
        }
    if "wall_luminance_gt" in app and float(scene_context.get("wall_luminance", 0.0)) <= app["wall_luminance_gt"]:
        return {
            "entry_id": entry_id,
            "decision": "REJECT",
            "reason": f"当前墙面明度未超过过曝阈值 {app['wall_luminance_gt']}，无需压暗",
        }
    return {
        "entry_id": entry_id,
        "decision": "APPLY",
        "action": entry["action"],
        "cost_note": entry["cost_note"],
    }
