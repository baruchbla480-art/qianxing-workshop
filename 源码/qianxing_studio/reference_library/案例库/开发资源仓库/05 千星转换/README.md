# 05 千星转换

[总导航与标记](../README.md) · [转换需求](../../最后讨论/千星转换/千星转换.md) · [坐标与支点](../06%20共用程序/README.md#axis) · [汽车和提灯的真实结果](../07%20已有成功案例/README.md) · [画面差异](../01%20美术/README.md#check)

**遇到“已手改网格”先查 [exchange.collect](../../源码/qianxing_studio/io/exchange.py)**。这里会拦住没转好的部件，避免把开孔板按实心原件导出。已知形状沿用工坊读写。要找能把自由曲面拼成零件的实现，看 [geometry.mesh_part](../../源码/stage3_fallback/geometry.py) 和 [stage4_convert](../../源码/stage4_convert.py)。它们使用旧请求格式，现场网格、颜色、保护状态和部位对应关系还没有完整接通。

<a id="native"></a>
## 原件保留和形状识别

|需要什么 · 程序|主要入口|怎样取用、主要依赖|复用 · 证据 · 问题|
|---|---|---|---|
|原生模型和白模直出|工坊 [exchange.collect / split_large / build / export](../../源码/qianxing_studio/io/exchange.py) [specs.get_primitive_spec / plan_scale50_splits](../../源码/qianxing_studio/protocol/specs.py)|Blender、NumPy、本机 GLB。保留编号、实际变换与外观，先按已知形状处理超倍率|A · [本地原件和四种输出](../../草稿/工坊独立验收/独立实测.md)。不能无损拆同种原件的情况会停下|
|从未知网格猜基础体|旧工作台 [fit_part_hybrid_cpu](../../源码/miliastra_studio/convert/fitting.py)。提灯 [oriented_box / section / check_solid](../../源码/stage4_glb/parts.py)|Python、NumPy。前者按点集试平面、盒、球、圆柱和圆锥，后者提供封闭截面、对称棱柱和棱台实例|B · 前者源码，后者[本地仅提灯](../07%20已有成功案例/README.md#lamp)。单体拟合误差小也可能封洞，多色需另处理。上游 [fit.js](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/fit.js) 不能当成完整识别器|
|轮圈、框、细条少件替代|工坊 [wireframe_recipe](../../源码/qianxing_studio/protocol/specs.py) [线框知识](../../源码/qianxing_studio/protocol/primitive-recipes.md)，MiliastraTools [GPT2GIA 说明](../../草稿/参考仓库/上游最新/MiliastraTools/docs/gpt2gia.md) [model](../../草稿/参考仓库/上游最新/MiliastraTools/miliastra_core/gpt2gia/model.py)|Python。按环、框的开口和边厚选原件。上游接基元 JSON，机械拆解见[建模](../02%20建模/README.md#shape)|C · 资料与源码。线框在本地只比过端点和边数，远处显示、实际线厚与承托不能由此推断|

<a id="mesh"></a>
## 曲面转片、矩形合并与方块堆叠

|资源 · 程序|具体入口|能取什么、依赖|复用 · 证据 · 注意|
|---|---|---|---|
|已用过的通用转片|自家第三阶段 [geometry.direct_part / mesh_faces / mesh_part / _right_pieces](../../源码/stage3_fallback/geometry.py) [旧网格读取](../../源码/miliastra_scene/external_model.py)|Python、NumPy、Pillow、旧场景包。输入分部位 GLB 或直接件，任意三角面拆成直角片，保留颜色和来源|B · [汽车](../07%20已有成功案例/README.md#car)和[茶铺](../07%20已有成功案例/README.md#tea)本地有实物。20001925 是有实际厚度的屋顶件。跨色面、透明和薄边有损失风险|
|拼装、缓存、映射和回读|自家 [convert._compile / _records / _mapping / _readback](../../源码/stage3_fallback/convert.py)。[第四阶段 convert / _build](../../源码/stage4_convert.py) [随包编码器](../../源码/stage4_vendor/offline_gia/使用说明.md)|Python、NumPy、Pillow、旧场景模块及编码器，交叉读取用 Node。按部位收请求，再生成清单与回读。第四阶段复用了第三阶段核心|B · 本地。优先看第四阶段怎样换编码输入。原入口限定工作目录、摘要和请求格式。汽车 [export_scene](../../源码/stage3_car/export.py) 只作车型前处理|
|三角片配对成薄矩形|旧工作台 [convert_mesh_to_right_triangles / pair_right_triangles_to_rects](../../源码/miliastra_studio/convert/mesh_ops.py)，模型转千星 [right-triangles](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/right-triangles.js) [squares](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/squares.js)|Python、NumPy 版便于对接。JS 补查共斜边、颜色、法线和边长判断|B · 源码。只并可以拼成矩形的两片，孔边、厚度、归属要保留。未找到全题材实测排名|
|积木风格体素化|旧工作台 [voxelize_mesh_with_interior_culling / marching_cubes_voxel_surface](../../源码/miliastra_studio/convert/mesh_ops.py)，上游 [voxelize](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/voxelize.js) [marchingcubes](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/marchingcubes.js) [coalesce](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/coalesce.js)|Python、NumPy 或 JS。前者有外部洪泛和盒合并，后者补体素表面重建。老版 [外模桥接](../../源码/miliastra_scene/external_glb_to_gia.mjs)另依赖 Node 和[固定旧库](../../草稿/参考仓库/miliastra-3d-model-to-gia/)|B · 源码。轴对齐盒有台阶，细孔和薄边可能消失。[提灯比较](../07%20已有成功案例/README.md#lamp)只证明该例|
|外模入口备查|旧场景 [convert_external_glb_to_gia](../../源码/miliastra_scene/external_model.py)，模型转千星 [converter](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/converter.js) [抽取网格](../../草稿/参考仓库/上游最新/模型转千星/js/extract.js)|前者 Python、Node，后者 JavaScript、Three.js。补看姿态展开、贴图抽样和预估|C · 源码。原版有按面积删小件的路径。不能把该限件策略带入工坊，见[既有源码摘记](../../草稿/开源功能总查/3_模型转千星_拟合_Blender助手.md)|

<a id="look"></a>
## 图片、花纹、分色和外观

|资源 · 类型|到哪里取|复用方法、依赖|复用 · 证据 · 局限|
|---|---|---|---|
|徽记和分层大色块 · 程序|提灯 [regions.runs / islands / layers / raster_plan](../../源码/stage4_glb/regions.py) [pipeline.request_for](../../源码/stage4_glb/pipeline.py) [compare_pixels](../../源码/stage4_glb/inspect_gia.py)|Python、NumPy、Pillow。先按真实色界合矩形，再复核采样点。取算法，去掉对固定徽记和面组的依赖|C · [本地提灯](../07%20已有成功案例/README.md#lamp)。独立平面可接受微小分层，弯曲表面未解决|
|矩形压缩和颜色损失 · 程序|图片转图元新版 [pixel-perfect](../../草稿/参考仓库/上游最新/图片转图元新版/js/pixel-perfect.js) [rectangle-optimize](../../草稿/参考仓库/上游最新/图片转图元新版/js/rectangle-optimize.js) [rectangle-compression](../../草稿/参考仓库/上游最新/图片转图元新版/js/rectangle-compression.js) [compression-quality](../../草稿/参考仓库/上游最新/图片转图元新版/js/compression-quality.js) [importance-analysis](../../草稿/参考仓库/上游最新/图片转图元新版/js/importance-analysis.js)|浏览器 JS、像素数组，部分流程用 Worker。主要补看件数、颜色差异和重要区域。模型转千星另有 [rect-optimizer](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/rect-optimizer.js)|B · 源码。局部关注权重不能代表真实曲面视觉损失，无同输入可靠排名|
|平面转片、线稿和折画 · 程序|图片转千星 [imagePlan](../../草稿/参考仓库/上游最新/图片转千星/src/lib/imagePlan.ts) [optimizer](../../草稿/参考仓库/上游最新/图片转千星/src/lib/optimizer.ts)，MiliastraTools [raster.merge](../../草稿/参考仓库/上游最新/MiliastraTools/miliastra_core/raster/merge.py) [sketch](../../草稿/参考仓库/上游最新/MiliastraTools/miliastra_core/sketch.py)，疯狂世界 [折画](../../草稿/参考仓库/上游最新/疯狂世界/scripts/build_folded_painting.py)|TypeScript 或 Python、Pillow，[线稿依赖](../../草稿/参考仓库/上游最新/MiliastraTools/requirements.txt)。重复矩形合并可略，重点取线条提取、骨架转细条与折面|C · 源码。二维图元拟合另见 [shaper_core](../../草稿/参考仓库/上游最新/图元拟合/shaper_core.py)，不能用来推断三维实体形状|
|按纹理边界切片 · 程序|模型转千星 [color-regions](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/color-regions.js) [pixelperfect](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/pixelperfect.js) [sprite](../../草稿/参考仓库/上游最新/模型转千星/engine/convert/sprite.js)，旧工作台 [build_pixel_perfect_3d_decal_layers](../../源码/miliastra_studio/convert/mesh_ops.py)|JS 或 Python、NumPy。矩形对齐贴图用色块，跨色三角形参考沿 UV 分割|C · 源码。深度细分会大幅增加件数。任意曲面、接缝、薄片背面仍需处理|
|可写外观、共面闪烁 · 程序|工坊 [appearance_guard.check](../../源码/qianxing_studio/io/appearance_guard.py) [appearance_fields.export_appearance_fields](../../源码/qianxing_studio/protocol/appearance_fields.py) [appearance](../../源码/qianxing_studio/protocol/appearance.py)。纳西妲 [anti_z_fight](../../草稿/参考仓库/上游最新/纳西妲/backend/core/anti_z_fight.py) 与 [GPT2GIA 几何](../../草稿/参考仓库/上游最新/MiliastraTools/miliastra_core/gpt2gia/geometry.py)|Blender、NumPy。先核实际使用的表面和外观字段。在输出副本处理异色共面，GPT2GIA 另用 SciPy|B · 工坊部分本地，防闪烁补充仅源码。原生染色和白模底色不同。微移可能开缝，透明、反光、发光看[汽车损失](../07%20已有成功案例/README.md#car)|

<a id="reduce"></a>
## 减件、保护和局部重转

|操作 · 程序|主入口|可取部分、依赖|复用 · 证据 · 限制|
|---|---|---|---|
|锁住轮廓再精简|[simplify.simplify_mesh](../../源码/stage4_car/simplify.py) [车板调用](../../源码/stage4_car/panels.py) [茶铺调用](../../源码/stage4/reduce.py)|精简核心仅需 NumPy。输入米制三角面，锁开放边、异常接边和指定点，先按材质、UV、色界、碰撞及归属分开|A · [车与茶铺均有本地记录](../../文档/第四阶段交接/第四阶段本地验收.md)。不自动理解哪些小装饰重要。车顶可按[restore_roof](../../源码/stage4_car/refine.py)查看换回细节的做法|
|同色、同截面合长板|渡口 [pack.merge](../../源码/harbor/pack.py) 和旧场景 [merge_export_copy](../../源码/miliastra_scene/merge_export.py)|Python、NumPy、各自记录结构。先用渡口版的同属、同色、同碰撞、同朝向和紧贴条件，跳过锁、手改和接口件|B · [本地渡口](../07%20已有成功案例/README.md#pier)。旧版补旋转盒。实心块、薄片和三角配对是三种不同操作|
|局部重算、件数上限|旧工作台 [build_unified_budget_plan / reconvert_single_part_delta](../../源码/miliastra_studio/convert/budget.py)，第三阶段 [previous / _load_cache](../../源码/stage3_fallback/convert.py)|Python。用 `source_part_id` 换入已算好的新片，旧总数减旧部位加新部位，再核整组。旧请求可复用未变化的批次|B · 预算函数源码，旧实例有[招牌换回](../07%20已有成功案例/README.md#tea)。重新分组可能改变归属。它不能自动定位手改面或保证未动组逐字节不变|
|估算和三档取舍|茶铺 [forecast.preview_count](../../源码/stage4/forecast.py) [reduce.arrange](../../源码/stage4/reduce.py) [distant.fold_wing](../../源码/stage4/distant.py)，汽车 [ledger.totals](../../源码/stage4_car/ledger.py)|Python、旧请求。取分部位预估、实际开销和回退差额|C · 本地。旧作品按部件名前缀选省法。高精度、均衡、轻量还未形成任意模型通用设置。每组、总件数与游戏负担分开看|

<a id="file"></a>
## 文件、分组、碰撞、灯光和还原

|环节 · 程序|工坊优先入口与重复实现|用法和依赖|复用 · 证据 · 注意|
|---|---|---|---|
|写读 GIA、碰撞和攀爬|[gia_codec.GiaDocument / export_gia_bytes / import_gia_bytes / _collider_payload](../../源码/qianxing_studio/protocol/gia_codec.py) [wire](../../源码/qianxing_studio/protocol/wire.py) [direct_export](../../源码/qianxing_studio/protocol/direct_export.py)|Python、工坊协议包。直接用当前字段与编码。旧 [纳西妲静态导出](../../草稿/参考仓库/上游最新/纳西妲/backend/core/static_gia.py)和[工具包写入](../../草稿/参考仓库/上游最新/千星Blender工具包/miliastra_blender_toolkit/gia_writer.py)用于查来源|A · [本地](../../草稿/工坊独立验收/独立实测.md)。文件有碰撞字段不能证明站得住。工具包旧版写死版本、只验头尾的路径不作内容核验|
|装饰挂接、整组拆分|[parents.split_by_part / prepare_parent_groups](../../源码/qianxing_studio/protocol/parents.py) [editing.split_model / ungroup](../../源码/qianxing_studio/protocol/editing.py) [组合导出](../../源码/qianxing_studio/protocol/blender_groups/direct_export.py)|Python，现场分组要 Blender。按部位和宿主局部坐标处理，保留来源。上游 [GPT2GIA parents](../../草稿/参考仓库/上游最新/MiliastraTools/miliastra_core/gpt2gia/parents.py)及[疯狂世界 grouped_export](../../草稿/参考仓库/上游最新/疯狂世界/scripts/offline_gia/grouped_export.py)补查包装|B · 本地有分组输出。旧候选每组最多 999 个装饰，不是整稿负载上限|
|旧文件局改后保留其他内容|[reedit.load / repack](../../源码/qianxing_studio/io/reedit.py) [preserve.update_asset](../../源码/qianxing_studio/protocol/preserve.py) [difference.compare_bytes](../../源码/qianxing_studio/io/file_tools/difference.py) [pose.preview / commit](../../源码/qianxing_studio/io/file_tools/pose.py)|Blender、协议包。按稳定编号只更新相关字段，检查改前改后。补查[拆件](../../草稿/参考仓库/上游最新/拆件/js/gia-splitter.js)和[疯狂世界保留式导出](../../草稿/参考仓库/上游最新/疯狂世界/scripts/offline_gia/preserving_export.py)|B · 源码。旧 [extract_gia_to_recipe](../../源码/miliastra_scene/decompose_gia.py) 适合提配方，不能代替完整保留未知字段|
|场景灯与环境|[scene_lights.add_to / sync_links](../../源码/qianxing_studio/project/scene_lights.py) [lighting.make_light / make_environment / curve_at](../../源码/qianxing_studio/protocol/lighting.py) [千星 MCP 字段出处](../../草稿/参考仓库/上游最新/千星MCP/src/scene-save.mjs)|工坊 Python 和 Blender。区分灯记录、天空曲线及关联编号。上游 Node 模块只查字段|B · [本地部分场景光](../../草稿/工坊实测/场景光/)。静态路径支持范围有别，天气和亮度未做游戏校准|
|从落盘文件还原|[exchange.inspect_file / reconstruct / check_geometry / verify](../../源码/qianxing_studio/io/exchange.py) [verifier.verify_gia_dual](../../源码/qianxing_studio/protocol/verifier.py) [独立 JS 读法](../../源码/qianxing_studio/protocol/crosscheck.mjs) [对照预期](../../源码/qianxing_studio/protocol/expected.py)|Python、NumPy、[本机实物](../03%20素材/README.md)，第二读法要 Node。按解码结果重新取原件、组装并检查。缺模型不能用原稿代替|A · [本地](../../草稿/工坊独立验收/独立实测.md)。无 Node 时看 `L3_node_crosscheck` 是否为空，不能把一次读回说成双路成立|
|画面对照、点回源件|[工坊 restored / inspect_views](../../源码/qianxing_studio/preview/render.py) [汽车 live_compare.collect](../../源码/stage3_car/live_compare.py) [茶铺 replay.readback](../../源码/stage4/replay.py)|Blender、NumPy，交互对照用浏览器。取同机位画面、部位映射和双侧高亮|B · [汽车可点两侧](../../成品/第三阶段/旋转对照.html)。整套“点差异 → 找原件 → 只重转这一块 → 复查整稿”仍缺通用衔接|
