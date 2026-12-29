# 02 建模

[总导航与标记](../README.md) · [建模需求](../../最后讨论/建模/建模.md) · [同一零件与尺寸](../06%20共用程序/README.md#id) · [放置与换件](../03%20素材/README.md#place) · [造型转千星](../05%20千星转换/README.md#mesh) · [现有构件实物](../07%20已有成功案例/README.md#forms)

**先按输入找。** 已知尺寸的白模看第一表。要做管线、异形板、拱窗或齿轮看第二表。用户给旧模型或照片看末表。Blender 自带网格编辑、布尔切割、曲线、倒角、镜像和阵列可直接用。切完要保留实际形状，旧编号不再保证能表达它。

<a id="param"></a>
## 白模、参数和组合

|要做什么 · 类型|主要程序或资料|怎么取用、主要依赖|复用 · 证据 · 注意|
|---|---|---|---|
|按真实支点做基础体 · 程序|工坊 [primitives.make_mesh / scaled](../../源码/qianxing_studio/modeling/primitives.py) [校准](../../源码/qianxing_studio/modeling/calibration.py) [原件规格](../../源码/qianxing_studio/protocol/specs.py)|Blender、bmesh、NumPy。用同一规格生成和反查尺寸，起点按原件支点|A · [本地](../../草稿/工坊独立验收/独立实测.md)。11 种白模有既有记录，平面厚度和线框粗细需分开看|
|分组、镜像、根和旋转中心 · 程序|工坊 [组变换](../../源码/qianxing_studio/protocol/blender_groups/transforms.py) [建组](../../源码/qianxing_studio/protocol/blender_groups/prefab_setup.py)。上游千星 Blender 工具包 [primitives](../../草稿/参考仓库/上游最新/千星Blender工具包/miliastra_blender_toolkit/primitives.py) [prefabs](../../草稿/参考仓库/上游最新/千星Blender工具包/miliastra_blender_toolkit/prefabs.py) [conversion](../../草稿/参考仓库/上游最新/千星Blender工具包/miliastra_blender_toolkit/conversion.py)|Blender。优先工坊已有组和世界矩阵，查上游 Mirror 展开与根选择|B · 工坊局部本地，上游源码。切半镜像和任意修改器不能按整件复制|
|手搭整组变成可调配方 · 程序|工坊 [assembly.capture / evaluate / generate / recompile](../../源码/qianxing_studio/project/assembly.py) [rebuild.connect / regenerate / merge](../../源码/qianxing_studio/project/rebuild.py)|Blender。记录成员、接口、尺寸和相对位置，用上次结果和当前手改比对|B · [本地有手搭记录](../../草稿/工坊实测/手搭复用/)。已有接口才知道邻件怎么动。自由网格存配方有限制|
|多组联动、单件例外 · 程序|工坊 [linked.propagate / protected](../../源码/qianxing_studio/project/linked.py) [variants.generate](../../源码/qianxing_studio/project/variants.py) [变体几何](../../源码/qianxing_studio/modeling/variant_geometry.py)|Blender，变体用 Node 与 Pascal。保留单件颜色、局部变换和锁。联动已参考 TrenchBroom|B · [本地联动](../../草稿/工坊实测/联动/)。有例外记录不代表能重建手塑拓扑|
|参数表和生成接口 · 程序|工坊 [controls.evaluate / feasible](../../源码/qianxing_studio/modeling/recipes/controls.py) [generate / mount / place_on_surface](../../源码/qianxing_studio/modeling/recipes/generate.py) [网格替换](../../源码/qianxing_studio/modeling/recipes/mesh.py) [面板](../../源码/qianxing_studio/modeling/recipes/panel.py)|Blender、NumPy、[随包 Pascal](../06%20共用程序/README.md#pascal)。保留表达式、参数范围、成员编号和表面挂接|B · 仅源码。[旧记录开头](../../文档/最终开发/进度.md)明确接口未接通。[总命令](../../源码/qianxing_studio/commands.py)里手搭装配和此目录要分开看|
|墙洞、楼梯、模板变化 · 程序|早期场景 [parametric](../../源码/miliastra_scene/parametric.py) → 工坊已收 [v1 模板](../../源码/qianxing_studio/project/migrate/v1/parametric.py) [旧场景入口](../../源码/qianxing_studio/project/migrate/scene.py)|Python、NumPy，进入工坊需 Blender。旧稿参数和单实例覆盖优先用迁入版|B · [本地院落与街巷](../07%20已有成功案例/README.md#old)。只认已有模板。旧场景版本管理不用重搬|
|墙洞排布、门面、斜撑 · 程序|旧工作台 [split_wall_with_openings / reflow_facade_bays_preserving_locked](../../源码/miliastra_studio/modeling/architecture.py) [connect_two_points_brace / attach_child_to_anchor](../../源码/miliastra_studio/modeling/anchors.py)|Python、NumPy。已知洞口拆墙，两点算撑杆方向和长度。适合补装配接口|B · 源码。矩形开口和锚点有前提，任意布尔洞另看实际网格|
|线、圆、网格和路径阵列 · 程序|旧工作台 [linear_array / arc_array / grid_array / sample_curve_3d_array](../../源码/miliastra_studio/modeling/arrays.py)。疯狂世界 [scene_builder](../../草稿/参考仓库/上游最新/疯狂世界/scripts/scene_builder.py)，纳西妲 [scene](../../草稿/参考仓库/上游最新/纳西妲/backend/core/scene.py)|前者 Python、NumPy，曲线节点需 Blender。补用疯狂世界的避让与镜像、纳西妲批量绕轴。沿路留空已有[工坊实现](../03%20素材/README.md#place)|B · 源码。上游旋转后非等比缩放有风险，手挪一件需结合联动例外|
|按文字布局和追加 · 程序|工坊 [recipe / native_candidates / custom_recipe](../../源码/qianxing_studio/bridge/recipes.py) [patch.run](../../源码/qianxing_studio/project/patch.py)。星构 [offline_plan / offline_scene](../../草稿/参考仓库/上游最新/星构/core/generator.py) [前端](../../草稿/参考仓库/上游最新/星构/web/app.js)|Python、场景数据。先用工坊追加已有定义，星构补看组合、拖动和布局草案|C · 源码。离线样式有限，不能据此声称任意文字生成|

<a id="shape"></a>
## 曲面、拼接与物件生成

|用途 · 类型|到哪里取|可复用部分与依赖|复用 · 证据 · 限制|
|---|---|---|---|
|圆管、圆环、板件、倒角 · 程序|汽车 [geom.Shop](../../源码/stage3_car/geom.py) 的 `tube / ring / panel / bevel / grid`，另有 `rounded / offset / connect`|Blender、mathutils。换掉车的分组、命名和材质输入，保留截面和连接|B · [本地成车](../07%20已有成功案例/README.md#car)。车身比例与调顶逻辑留在车内|
|自由壳面与轮廓 · 程序|汽车 [surfaces.shell_surface / trim_paths / connected_patches](../../源码/stage3_car/surfaces.py) [wheels.build_wheels](../../源码/stage3_car/wheels.py)|Blender。可取共边、轮廓和轮辐构造。车顶、轮眉采点和轴位依车稿|C · 本地。已手雕对象不能用旧控制线恢复。省件另查[锁边精简](../05%20千星转换/README.md#reduce)|
|旋转成型、截面放样、扫掠 · 程序|旧工作台 [lathe_profile / loft_sections / sweep_profile_along_path / shell_thick_polygon](../../源码/miliastra_studio/modeling/surfaces.py)|Python、NumPy。给截面、路径或厚度，取面和顶点。补看 `cross_section_boolean_rects`|B · 源码。矩形截面布尔能力有限，复杂自交、任意孔洞不能直接推断|
|拱窗、石券步桥 · 程序|渡口构件 [arch.arc_samples / offset / voussoir / dress_window / bridge_rails](../../源码/harbor/forms/arch.py) [楔块](../../源码/harbor/forms/wedge.py) [孔洞检查](../../源码/harbor/forms/arch_check.py)|Python、NumPy、构件 Kit。弧段等厚、楔块收口、空档留洞。把窗棂和桥栏分开取|B · [本地真孔与桥](../07%20已有成功案例/README.md#forms)。可改参数有范围，重建不保任意手雕|
|有轴孔的齿轮、绞盘 · 程序|渡口 [gear.tooth_profile / build / anchors](../../源码/harbor/forms/gear.py) [测齿和孔](../../源码/harbor/forms/gear_check.py)。旧工作台 [gear_center_distance](../../源码/miliastra_studio/modeling/recipes.py)|Python、NumPy、构件 Kit。以现成厚环和齿形为主，补轴距计算|B · 构件本地，轴距补充仅源码。未验证真实传动|
|榫卯、斜撑桌椅、船壳、浴缸 · 程序|渡口 [joints.Frame / Slot / peg](../../源码/harbor/forms/joints.py) [hull.stations / fit](../../源码/harbor/forms/hull.py) [配方总入口](../../源码/harbor/forms/__init__.py)|Python、NumPy，出工程用 Blender。取真实榫孔、截面站位和卷边。部件名与配方绑定|B · [本地实物](../07%20已有成功案例/README.md#forms)。固定题材配方并不覆盖任意家具|
|复杂过渡和接合 · 后备源码|BOSL2 [skin](../../草稿/参考仓库/上游最新/BOSL2/skin.scad) [rounding](../../草稿/参考仓库/上游最新/BOSL2/rounding.scad) [attachments](../../草稿/参考仓库/上游最新/BOSL2/attachments.scad) [joiners](../../草稿/参考仓库/上游最新/BOSL2/joiners.scad)|OpenSCAD、BOSL2。工坊现有放样处理不了的截面过渡再查这些库|C · 源码。SCAD 依赖不能直接当 Blender Python 调用|
|拆造型、选基元、转轴 · 知识|疯狂世界 [白模拼装](../../草稿/参考仓库/上游最新/疯狂世界/references/primitive-building-and-dressing.md) [拆解案例](../../草稿/参考仓库/上游最新/疯狂世界/references/modeling-cases.md) [预制组合](../../草稿/参考仓库/上游最新/疯狂世界/references/prefab-assemblies.md)。[GPT2GIA 压缩包](../../草稿/参考仓库/上游最新/MiliastraTools/GPT2GIA_skill_Y_up_v2.4.0.zip)|在包内 `gpt2gia/references/` 查 `mechanical-decomposition.md`、`modeling-strategy.md`、`reference-reconstruction.md`。另有[已取出的少件拼法](../../源码/qianxing_studio/protocol/primitive-recipes.md)|A · 资料。查结构和转轴时读，包内 Y 向上，换到工坊看[坐标](../06%20共用程序/README.md#axis)|

<a id="image"></a>
## 外部模型、切割和照图辅助

|用途 · 类型|主入口|怎么取用、依赖|复用 · 证据 · 边界|
|---|---|---|---|
|读旧模型、定位最小部位 · 程序|旧工作台 [import_external_mesh / sample_uv_color](../../源码/miliastra_studio/convert/importer.py)，Blender 助手 [inspect_asset](../../源码/qianxing_studio/bridge/validation/inspect_asset.py) [diagnose_topology](../../源码/qianxing_studio/bridge/validation/diagnose_topology.py)|Python、NumPy，图像用 Pillow，检查网格需 Blender。先按节点、面组和连通块标出范围|B · 源码。GLB、OBJ、STL 有读取分支。FBX 只查头，几何要交给 Blender|
|共享网格只改一处 · 程序|渡口 [reuse.edit_glb](../../源码/harbor/reuse.py) 和提灯 [source.surfaces / patch_texture](../../源码/stage4_glb/source.py) [edit_one](../../源码/stage4_glb/edit.py)|Python、NumPy、Pillow。分离目标节点共用的网格、贴图和材质，保持其余节点|C · [本地提灯](../07%20已有成功案例/README.md#lamp)。静态子集，旧选择范围和纹样位置写死，无法自动分出连成一体的车门|
|切割后换入自己的件 · 程序|工坊 [own.swap / replace](../../源码/qianxing_studio/project/own.py) [实际变化](../../源码/qianxing_studio/project/live.py) [导出拦截](../../源码/qianxing_studio/io/exchange.py)|Blender。使用本机切割、挖孔后保留原点、子件和装配编号，非标准网格单独处理|B · 源码。还缺切割、合并后新旧面的归属和[按真实形状重转](../05%20千星转换/README.md#mesh)|
|照图找相机 · 程序|工坊 [fit_reference_camera](../../源码/qianxing_studio/bridge/validation/fit_reference_camera.py)。旧工作台 [fit_reference_camera_pnp / import_fspy_bytes](../../源码/miliastra_studio/art/reference.py) 和 [fSpy 解析](../../草稿/参考仓库/上游最新/fSpy-Blender/fspy_blender/fspy.py)|Blender、NumPy，旧工作台也有 NumPy 解算。明确对应点后调焦距或相机姿态，再[比画面](../01%20美术/README.md#check)|B · 源码。要给对应点或已有相机资料。旧稿中的单图重建接口缺模型时退回轮廓近似|
|从图取截面 · 矢量图与程序|[茶招 SVG](../../样板/第四阶段/小店/茶招草图.svg) → [fittings.sketch / sign](../../源码/stage4/fittings.py)，[檐口 SVG](../../源码/harbor/檐口参考.svg) → [roof_profile](../../源码/harbor/model.py)|Python、Blender。复用轮廓拆分、手柄留孔、截面放样|C · 本地。两份自绘图对应两种固定做法，背面与厚度另定，未证明从普通照片自动建模|
