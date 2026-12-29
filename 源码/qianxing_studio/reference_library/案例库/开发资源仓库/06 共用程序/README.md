# 06 共用程序

[总导航与标记](../README.md) · [整体需求](../../最后讨论/整体.md) · [建模](../02%20建模/README.md) · [素材](../03%20素材/README.md) · [协作](../04%20AI%20协作/README.md) · [转换](../05%20千星转换/README.md)

**遇到两份同名程序时**，编辑当前稿先找 [qianxing_studio](../../源码/qianxing_studio/)。另一个 [miliastra_studio](../../源码/miliastra_studio/) 是旧工作台，里面的算法值得单拿。更早的 [miliastra_scene](../../源码/miliastra_scene/) 主要认场景 JSON。三套数据结构不同。以下 A 指在原有包和主稿环境中继续使用。

<a id="id"></a>
## 身份、工程和来源

|资源 · 程序|位置与函数|复用方法与主要依赖|复用 · 证据 · 边界|
|---|---|---|---|
|工程、零件、操作记录|工坊 [schema.ProjectDocument / PartRecord / OperationRecord / reissue_identity_on_copy](../../源码/qianxing_studio/project/schema.py)|Python。工程号、零件号、模板号和导出文件内编号分开保存。复制分新号，原件信息另留|A · [本地](../../草稿/工坊独立验收/独立实测.md)。同名、同模板都不等于同一件。布尔切割后一对多归属不能只看旧号|
|现场变化与归属|工坊 [fingerprint.mesh_arrays / difference](../../源码/qianxing_studio/project/fingerprint.py) [ownership](../../源码/qianxing_studio/protocol/blender_groups/ownership.py) [identity](../../源码/qianxing_studio/protocol/blender_groups/identity.py)|Blender。比较网格、材质和变换，沿组找到所属物体。已吸收[汽车身份](../../源码/stage3_car/identity.py)和[茶铺快照](../../源码/stage4/live.py)|A · 本地。优先用现行字段，避免重复依赖旧稿的专用标记。保护与撤销见[协作](../04%20AI%20协作/README.md#edit)|
|读回旧工程|工坊 [支持范围和实测](../../源码/qianxing_studio/project/migrate/README.md) [旧模板](../../源码/qianxing_studio/project/migrate/scene.py) [星构与纳西妲](../../源码/qianxing_studio/project/migrate/web.py) [渡口茶铺](../../源码/qianxing_studio/project/migrate/blender.py) [原件清单](../../源码/qianxing_studio/project/migrate/capture.py)|Blender、NumPy。按来源和登记号并入当前工程，保留原件、材质和层级。已有 `migrate_preview` 与 `migrate_project`|B · 本地。旧参数重算只覆盖部分模板。`maplemw/1` 未见独立实例。迁入成功不保证整稿能导出|
|文件位置、发布和资源核对|工坊 [config](../../源码/qianxing_studio/config.py) [files.stage / publish / atomic_write](../../源码/qianxing_studio/protocol/files.py) [alternate.check / report](../../源码/qianxing_studio/project/alternate.py) [recovery.sources](../../源码/qianxing_studio/project/recovery/sources.py)|Python、pathlib。复用根目录、工作区、素材库配置，先暂存核对，再在同卷发布|A · 源码。只负责资源和文件写出，完整分支与版本恢复看[工程历史](../04%20AI%20协作/README.md#edit)|
|方案、参数和数量范围|工坊 [limits.capacity / check_budget / fit](../../源码/qianxing_studio/project/limits.py) [variants](../../源码/qianxing_studio/project/variants.py) [batches](../../源码/qianxing_studio/project/batches.py)|Python、Blender，变体另用 Node。共享空间和输入约束，不合适时给可行范围|B · 源码。编辑器内部件数、千星组装上限和运行负担不能混用|

<a id="axis"></a>
## 坐标、几何、模型和尺寸

|资源 · 程序|直接入口|怎样共用、依赖|复用 · 证据 · 易错处|
|---|---|---|---|
|世界、局部与千星轴向|工坊 [math3d.blender_matrix_to_native_trs / native_to_blender_pos / blender_to_native_rot_deg / world_to_host_local_native / shear_risk](../../源码/qianxing_studio/protocol/math3d.py)|Python、NumPy。Blender 是右手系、Z 向上，千星是左手系、Y 向上，glTF 是右手系、Y 向上。长度用米，工坊命令用度，Blender 欧拉角用弧度。转宿主局部坐标时先合成整条父子矩阵|A · [本地旋转和镜像](../../草稿/工坊独立验收/独立实测.md)。剪切或负倍率不要只交换 XYZ。旧星构、纳西妲与工具包各有坐标约定，避免串用|
|原件尺寸和支点|[specs.primitive_local_scale_from_size_blender / split_box_for_scale50](../../源码/qianxing_studio/protocol/specs.py) [primitive_placement_from_object](../../源码/qianxing_studio/protocol/math3d.py) [实物读取](../../源码/qianxing_studio/assets/native.py)|Python、NumPy、7.3.0 模型。查名义尺寸和支点，再用真实顶点定位。形状来源查[千星 MCP](../03%20素材/README.md)|A · 本地。轴倍率不是米数。原件中心与支点可能不同，三角片不属于 11 个基础白模|
|GLB 顶点、节点与材质|[raw_glb.load / acc / walk](../../源码/qianxing_studio/assets/raw_glb.py) [native.actual](../../源码/qianxing_studio/assets/native.py) [surface.primitives / raw_mesh](../../源码/qianxing_studio/assets/surface.py)|Python、NumPy，构造材质需 Blender。读本机实物走这里。外部文件要保节点及 UV 用[外模入口](../02%20建模/README.md#image)|A · 本地。按本机库格式读取，不能假定完整支持所有 glTF 扩展|
|通用几何、参数表达式|旧工作台 [safe_eval_formula / resolve_derived_parameters / HingeJoint / SliderJoint](../../源码/miliastra_studio/modeling/expressions.py)，茶铺 [kit.geometry / extrusion / cylinder_rings](../../源码/stage4/kit.py)|Python、NumPy。取派生尺寸、铰接和挤出轮廓。复杂截面看[曲面与拼接](../02%20建模/README.md#shape)|C · 表达式源码，茶铺本地。不要把茶铺坐标约定或铰链参数当成游戏物理|
|有来源的多表核对|渡口 [bundle.references / transforms / audit](../../源码/harbor/bundle.py) [核对结果](../../文档/能力吸收交接/本地验收.md)|Python、原素材表、摆放表、画面引用。查跨表编号、矩阵符号、来源和变更代次|C · 本地。原例有镜像符号写反的记录，来源路径依赖旧工作区。只取一致性核对|

<a id="space"></a>
## 空间、承托和通路

|程序|位置|使用条件|复用 · 证据 · 限制|
|---|---|---|---|
|实际接触和穿插|工坊 [bearing.support_patches / bearing_points / fit / obb_overlap](../../源码/qianxing_studio/spatial/bearing.py) [collisions.support / overlaps / report](../../源码/qianxing_studio/spatial/collisions.py)|Python、NumPy，现场操作要 Blender。按世界网格和脚底分带，区分孔洞和真正承托面|B · [本地记录](../../草稿/工坊实测/承托与通行/)。包围盒只用于筛查。挂环另查[斜梁](../03%20素材/README.md#place)|
|视线、净空、行走和镜头|工坊 [clearance.MeshIndex / sightline / audit_route](../../源码/qianxing_studio/spatial/clearance.py) [overlay.mark / route](../../源码/qianxing_studio/spatial/overlay.py)，旧[茶铺版本](../../源码/stage4_layout/clearance.py)|Python、NumPy，显示标记用 Blender。传入实际网格、路线和观察点。渡口、茶铺各自的路线可换掉|B · 本地。显示网格和本地量尺无法证明游戏碰撞、相机收缩或透明遮挡|
|空间关系比较|工坊 [relations.runtime / measure](../../源码/qianxing_studio/bridge/relations.py) 与 Blender 助手 [runtime](../../草稿/参考仓库/上游最新/Blender助手/plugins/blender-agent-studio/runtime/)|Blender 导出场景摘要，交给 `bas-runtime` 进程。[本机生成目录](../../草稿/运行环境/工坊Rust/生成/release/)里有 `bas-runtime.exe`。与单纯射线检查用途不同|E · 待核。找到了接口，未核本机可执行文件与当前版本的兼容性|

<a id="pascal"></a>
## Pascal 和界面共用入口

<a id="ui"></a>

|程序|直接入口|怎么取用、依赖|复用 · 证据 · 限制|
|---|---|---|---|
|随包 Pascal 尺寸与联动|[适配说明](../../源码/qianxing_studio/vendor/pascal/README.md) [runtime.Worker](../../源码/qianxing_studio/vendor/pascal/runtime.py) [core](../../源码/qianxing_studio/vendor/pascal/core.mjs) [dimensions](../../源码/qianxing_studio/vendor/pascal/dimensions.mjs) [variants](../../源码/qianxing_studio/vendor/pascal/variants.mjs) [recipes](../../源码/qianxing_studio/vendor/pascal/recipes.mjs)|Node 24、随包 TypeScript 及依赖，Python 收发 JSON。标尺从三维点投影到标注面，再回到现场。查[上游 core](../../草稿/参考仓库/上游最新/Pascal/packages/core/src/)可追原算法|B · [标尺有本地记录](../../草稿/工坊实测/标尺与天色/核验.json)。生成配方接口[另有缺口](../02%20建模/README.md#param)，不要把全部 Pascal 视作现成插件|
|手动按钮与 AI 操作|工坊 [ui.QX_OT_execute / invoke_button](../../源码/qianxing_studio/ui.py) → [commands.execute](../../源码/qianxing_studio/commands.py) ← [catalogue.inventory / button](../../源码/qianxing_studio/bridge/catalogue.py)|Blender、bpy。面板和 AI 共用命令，按已注册的按钮找调用方。按功能查[协作](../04%20AI%20协作/README.md)|A · 本地。文件存在、登记过和能从面板调用是三件事|
|选中件属性、画面和提示|[editorial.describe / panel](../../源码/qianxing_studio/project/editorial.py) [参数入口](../../源码/qianxing_studio/bridge/parameters.py) [指认叠加层](../../源码/qianxing_studio/project/picking/overlay.py) [连接面板](../../源码/qianxing_studio/bridge/panel.py)|Blender 侧栏。重用现有属性显示、参数传递、轮廓和候选标记|B · 源码。叠加标记不改变物件材质。旧网页交互只补看具体手法|
