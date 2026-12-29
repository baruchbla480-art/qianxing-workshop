# 04 AI 协作

[总导航与标记](../README.md) · [AI 协作需求](../../最后讨论/AI%20协作/AI%20协作.md) · [人和 AI 共用的操作入口](../06%20共用程序/README.md#ui) · [零件身份](../06%20共用程序/README.md#id) · [画面检查](../01%20美术/README.md#check)

**想接着改用户指的那一件**，先看[给 AI 的命令说明](../../源码/qianxing_studio/bridge/给AI.md)和[截图选件](#pick)。读当前稿用 `scene_get`，查局部用 `scene_query`。画面引用和存盘零件号各有用途。旧截图、同名物体、上次聊天里的描述都不能替代当前选区。

## 连接与当前作品

|能力 · 类型|主要入口|取用办法、依赖|复用 · 证据 · 限制|
|---|---|---|---|
|本机 MCP · 程序|工坊 [mcp_server.serve / dispatch](../../源码/qianxing_studio/bridge/mcp_server.py) → [client.invoke](../../源码/qianxing_studio/bridge/client.py) → [live.Bridge / tick](../../源码/qianxing_studio/bridge/live.py) → [api.call_tool / dispatch](../../源码/qianxing_studio/bridge/api.py)|Python 进程与 Blender 插件。沿用工具分发、窗口识别、本机通道和定时器|A · [本地连接记录](../../草稿/工坊实测/MCP/独立实例.json)。按窗口区分，连接资料不随工程交接。能连接不表示能自主造任意物件|
|上游来源 · 程序|[Blender 助手现场插件](../../草稿/参考仓库/上游最新/Blender助手/plugins/blender-agent-studio/addon/blender_agent_studio_live.py) [纳西妲 MCP](../../草稿/参考仓库/上游最新/纳西妲/backend/mcp_server.py) [场景处理](../../草稿/参考仓库/上游最新/纳西妲/backend/core/scene.py)|前者 Blender、Python，补看活视口。后者 Python、网页工程，补看批量请求和版本处理|C · 源码。前述工坊已有适配。同源连接、网页历史和编辑器无需再搭一套|
|看未保存手改 · 程序|工坊 [project.live.observe / diff / sync](../../源码/qianxing_studio/project/live.py) [query.query](../../源码/qianxing_studio/project/query.py) [workspace.summary / manage](../../源码/qianxing_studio/bridge/workspace.py)|Blender。按工程识别当前 Scene，再对照对象、材质、网格和变换。大稿按页读|A · [本地共同改稿](../../草稿/工坊独立验收/独立实测.md)。切场景或用户动过手就重新取数据|
|用文字加一组物件 · 程序|[工坊配方与星构](../02%20建模/README.md#param) [guide.instructions](../../源码/qianxing_studio/bridge/guide.py) [patch.ScenePatch / run](../../源码/qianxing_studio/project/patch.py)|Python、Blender。按已知定义追加节点，白模或原件共用同一批操作|B · 源码。提示和已有模板不能代替拆解陌生物件|

<a id="pick"></a>
## 截图、点选、圈注与判断范围

|操作 · 程序|工坊入口|能复用什么、依赖|复用 · 证据 · 注意|
|---|---|---|---|
|截当前视角、点选和框选|[frames.capture / require / pick / box](../../源码/qianxing_studio/project/picking/frames.py) [geometry.ray / hit / pixel_owners](../../源码/qianxing_studio/project/picking/geometry.py)|Blender 视口、投影矩阵。`viewport_capture` 返回画面后，`viewport_pick` 带回 `seq` 和 `sessionId`，取面、位置、法线与实例|A · [本地指认资料](../../草稿/工坊指认/)。视角或版本过期就重取。空点不能自动当作地面|
|圈画、标号、画尺寸和候选高亮|[notes.annotate / dimension / resolve](../../源码/qianxing_studio/project/picking/notes.py) [overlay.mark_choices / mark_scope](../../源码/qianxing_studio/project/picking/overlay.py) [panel](../../源码/qianxing_studio/project/picking/panel.py)|Blender，标尺另用 [Pascal](../06%20共用程序/README.md#pascal)。保存相对笔迹、镜位和锚点。早期[渡口网页](../../源码/harbor/app.js)补看 `record`|B · 本地有标注记录。批注保存在工程，无法从一张无镜位的截图直接恢复三维点|
|最小修改范围、按色或同类选|[scope.classify](../../源码/qianxing_studio/project/picking/scope.py) [selections.select / visibility](../../源码/qianxing_studio/project/picking/selections.py) [模型转千星原选择](../../草稿/参考仓库/上游最新/模型转千星/js/editor/editor.js)|Blender。先判断选中的是整件、子件还是一片面。已有按色、层级、隔离选择的适配|B · 源码。画面上点到一扇窗不保证那扇窗能单独拆改，见[外模局改](../02%20建模/README.md#image)|

<a id="edit"></a>
## 预演、手改保护与恢复

|操作 · 程序|工坊入口|能直接接的地方、依赖|复用 · 证据 · 不能越过的边界|
|---|---|---|---|
|看改动再采纳|[proposals.preview / offer / commit_plan / merge](../../源码/qianxing_studio/project/proposals.py) [approval.request / decide](../../源码/qianxing_studio/bridge/approval.py)|Blender。`scene_patch` 用工程号、版本、`op_id` 和操作集。`preview_only` 先看范围和数量。只取当前提案|A · [本地预演](../../草稿/工坊实测/共同改稿/预演实测.json)。同号重发要认原请求，现场变了要重新核对|
|批量操作和失败退回|[batches.run / combine](../../源码/qianxing_studio/project/batches.py) [transaction.prepare / apply](../../源码/qianxing_studio/project/transaction.py) [rollback.Original](../../源码/qianxing_studio/project/rollback.py)|Blender。副本上排练，检查依赖、属性锁、循环和缺件，应用失败时恢复原对象|A · [本地共同改稿](../../草稿/工坊独立验收/独立实测.md)。新操作也要走共同入口。渊星的批处理与失败恢复只作功能参照|
|保留颜色或手捏过的形状|[fields.matches / write](../../源码/qianxing_studio/project/fields.py) [fingerprint.difference](../../源码/qianxing_studio/project/fingerprint.py) [rebuild.merge](../../源码/qianxing_studio/project/rebuild.py)|Blender。区分上次生成、当前现场和本次提议。锁按属性核对，实例例外看[联动](../02%20建模/README.md#param)|B · 本地覆盖部分手改。改过网格可识别，不表示能自动合并两套拓扑|
|只撤中间一步、只取回一个属性|[undo.selective_undo_operation / three_way_merge_part / restore_attribute_from_revision](../../源码/qianxing_studio/project/undo.py) [proposals.history_targets](../../源码/qianxing_studio/project/proposals.py)|工坊工程记录。按受影响属性查后续变化，独立修改能保留。优先用工坊已适配的旧工作台算法|A · 本地。冲突需明确处理，手拉顶点或节点树不能一概逐项恢复|
|保存、重开、分支和历史|[恢复说明](../../源码/qianxing_studio/project/recovery/README.md) [archive.write / name_point](../../源码/qianxing_studio/project/recovery/archive.py) [copies.copy_blend](../../源码/qianxing_studio/project/recovery/copies.py) [restore.preview / restore](../../源码/qianxing_studio/project/recovery/restore.py)|Blender、工程历史目录。变化块和清单可追溯，命名点可随稿，恢复也记作一次变更|A · [本地历史](../../草稿/工坊实测/工程历史/)。外部历史和随稿命名点范围不同。旧原型的恢复机制无需并用|
|取消长操作、临时看别的角度|[jobs.start / control](../../源码/qianxing_studio/bridge/jobs.py) [worker.render_views](../../源码/qianxing_studio/bridge/worker.py) [camera.info / change](../../源码/qianxing_studio/bridge/camera.py)|Blender、独立子进程。可取快照、另拍几张、取消后台任务|B · 源码。只覆盖已接入的任务，回写前仍需核对稿件与版本|

## AI 可以查什么、自己检查到哪里

|用途 · 类型|资源位置|怎么用、依赖|复用 · 证据 · 限制|
|---|---|---|---|
|命令、千星规则和搭景 · 知识|工坊 [给 AI](../../源码/qianxing_studio/bridge/给AI.md)，千星 MCP [平台规则](../../草稿/参考仓库/上游最新/千星MCP/docs/PLATFORM_RULES.zh-CN.md) [官方指南目录](../../草稿/参考仓库/上游最新/千星MCP/knowledge/official/guide/INDEX.md) [搭景笔记](../../草稿/参考仓库/上游最新/千星MCP/knowledge/notes/scene-dressing.zh-CN.md) [knowledge.mjs](../../草稿/参考仓库/上游最新/千星MCP/src/knowledge.mjs)|Markdown 可直接看，检索模块用 Node。按问题找规则、编号或布置经验，无需连接服务|A · 资料。作者笔记和官方条目分开引用，资料有版本。不照搬上游流程|
|发现几何或画面问题 · 程序|工坊 [extract_scene_ir](../../源码/qianxing_studio/bridge/validation/extract_scene_ir.py) [relations.measure](../../源码/qianxing_studio/bridge/relations.py) [拓扑诊断](../../源码/qianxing_studio/bridge/validation/diagnose_topology.py) [画面对比](../01%20美术/README.md#check)|Blender、NumPy，关系求解另用上游 Rust 程序。取场景摘要、退化面、遮挡和参考偏差|B · 源码。摘要不含完整几何。自动试改有[渡口移牌实例](../07%20已有成功案例/README.md#pier)，跨作品自动修正未确认|
|换对话继续 · 资料|[实际命令](../../源码/qianxing_studio/bridge/catalogue.py)和[现场历史](../../源码/qianxing_studio/project/recovery/README.md)可定位操作，造型知识看[拆解与转轴](../02%20建模/README.md#shape)|查现稿、引用和修改记录。每件作品还需能找到原图、选中的方案、理由和未解决的问题|D · 资料。尚未确认这些设计决定会随作品完整保存并交给新对话|
