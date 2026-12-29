# 03 素材

[总导航与标记](../README.md) · [素材需求和数量出处](../../最后讨论/素材/素材.md) · [材质与估色](../01%20美术/README.md#light) · [精确测量](../06%20共用程序/README.md#space) · [原件能否导出](../05%20千星转换/README.md#native) · [组合存成配方](../02%20建模/README.md#param)

**找一盏灯**　[目录](../../本地素材库/7.3.0/library/catalog.json)查名称或编号 → [缩略图](../../本地素材库/7.3.0/library/thumbs/)看同名的区别 → [实物读取](../../源码/qianxing_studio/assets/native.py)找真实顶端 → [斜挂案例](../07%20已有成功案例/README.md#pier)查朝向与穿梁。只想查中文，直接开[描述表](../../源码/qianxing_studio/assets/data/asset_descriptions.json)。

## 底库、编号与预览

按 7.3.0 既有记录，3,412 个模型、2,877 张小图、3,412 条中文描述。原有 2,811 个模型带编号，修正补 197 个，合计 3,008 个，余 404 个未绑定。与渊星比对时按**不同编号**数，2,813 个共有、197 个纳西妲独有、137 个渊星独有，合计 3,147 个。两处 197 的含义不同。不能把 3,147 写成可导出的造型数。数量引用专项，本轮未逐件盘点。

|资源 · 类型|来源与实际文件|怎么用、依赖|复用 · 证据 · 限制|
|---|---|---|---|
|原生模型和小图 · 数据|本机纳西妲 [来源与格式](../../本地素材库/7.3.0/library/SOURCES.md) [catalog.json](../../本地素材库/7.3.0/library/catalog.json) [models](../../本地素材库/7.3.0/library/models/) [thumbs](../../本地素材库/7.3.0/library/thumbs/)|读相对路径、别名、尺寸和三角数。自包含 GLB 用 Blender 或本地读取器|A · 本地。模型、图标、贴图留在本机。小图有缺口，不能当作多角度或碰撞数据|
|中文、标签与编号 · 数据|工坊 [asset_descriptions](../../源码/qianxing_studio/assets/data/asset_descriptions.json) [template_overrides](../../源码/qianxing_studio/assets/data/template_overrides.json) [root_offsets](../../源码/qianxing_studio/assets/data/root_offsets.json)|JSON。按 `internalName` 关联描述和补号，支点例外按文件名查。用下行的载入逻辑|A · 本地。补号、同名别名、模型支点是三回事。`local-*` 不可直接充当千星模板号|
|本机文字搜索和预览 · 程序|工坊 [Catalog.load / search_page / search / thumb_path / read_thumbnail_b64](../../源码/qianxing_studio/assets/catalog.py) 与 [AI 查询入口](../../源码/qianxing_studio/bridge/api.py)|Python、本地目录。统一读名字、描述、分类和标签。纳西妲 [catalog](../../草稿/参考仓库/上游最新/纳西妲/backend/core/catalog.py) 是同源补查|A · 本地有目录和选件记录。关键词标签可能误分，别靠名字判断形状|
|规格与外部编号 · 数据和程序|千星 MCP [asset-catalog](../../草稿/参考仓库/上游最新/千星MCP/src/scene/asset-catalog.json) [assets](../../草稿/参考仓库/上游最新/千星MCP/src/scene/assets.mjs) [shapes](../../草稿/参考仓库/上游最新/千星MCP/src/scene/shapes.mjs) [图鉴](../../草稿/参考仓库/上游最新/千星MCP/src/scene/image-library/) [署名](../../草稿/参考仓库/上游最新/千星MCP/THIRD_PARTY_NOTICES.md)|JSON 可直接查，程序用 Node。核面板分组、尺寸和形状，姿态需与实物对照|A · 资料。标为候选的条目不能直接算可摆。专项提到的 21 种材质方块、机关初姿未在此确认完整独立表|
|额外编号 · 既有比对|渊星 1.2.7 的[数量与范围](../../最后讨论/素材/素材.md)及[已有功能摘记](../../草稿/开源功能总查/2_纳西妲_星构_千星MCP_渊星.md)|只查已有记录。交叉核对可看自家 [cross_check_mcp_catalog](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/catalog.py) 的思路|E · 待核。137 个差集编号的实物与复用条件未定。专有程序和配置不搬|
|收藏、最近和筛选 · 程序|旧工作台 [OfflineAssetLibrary.mark_favorite / mark_recent / search](../../源码/miliastra_studio/assets/library.py)。纳西妲 [ToolboxPanel](../../草稿/参考仓库/上游最新/纳西妲/frontend/src/editor/ToolboxPanel.vue)|Python 取收藏与筛选。Vue 仅补看缩略图列表、条件和最近使用|C · 源码。跨版本、同名异形与个人库迁移未确认|
|补充搜索资料 · 知识|[素材搜索说明](../../草稿/参考仓库/上游最新/素材搜索skill/README.zh-CN.md) [素材 AI 描述说明](../../草稿/参考仓库/上游最新/素材AI描述/README.md)|直接查词汇、卡片和描述方法。现成描述和搜索优先用工坊版|E · 待核。未据此确认脚本和数据许可|

<a id="search"></a>
## 文字、形状与图片找相似

|想找什么 · 程序|具体入口|依赖和取用方式|复用 · 证据 · 容易误判的地方|
|---|---|---|---|
|同类、同尺寸、相近轮廓|反重力 [AssetCatalog.search_by_geometry_similarity](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/catalog.py) [measure.analyse_silhouette / extract_foot_contacts / extract_hanging_tip](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/measure.py)。渡口 [matches / profile](../../源码/harbor/learned.py)|Python、NumPy，现场提取另需 Blender。用实物尺寸和截面筛候选，替换原目录来源|C · 渡口[本地仅八件](../../文档/能力吸收交接/本地验收.md)，通用脚本仅作源码看。原工程含机器路径。几何相似不代表以图搜图|
|输入照片或一句话找模型|找相似模型 [中文说明](../../草稿/参考仓库/上游最新/找相似模型/README_zh.md) [search_text / search_image](../../草稿/参考仓库/上游最新/找相似模型/backend/app.py) [embed_query](../../草稿/参考仓库/上游最新/找相似模型/backend/embedding_service.py) [VectorSearch](../../草稿/参考仓库/上游最新/找相似模型/backend/vector_search.py)|Python、PyTorch、Transformers、PostgreSQL 和 pgvector。[建索引脚本](../../草稿/参考仓库/上游最新/找相似模型/scripts/)可查图片向量如何入库|B · 源码。原库是其他资产。SigLIP 需权重，Qwen 路径调用 DashScope 外部服务。未确认本地千星向量库或整库检索效果|
|接已有查询结果|旧工作台 [VectorRetrieverInterface / OfflineAssetLibrary.search](../../源码/miliastra_studio/assets/library.py)|Python。可取结果合并和无向量时的文字、尺寸筛选。配工坊目录复核编号|C · 源码。接口里的 `query_by_image` 不能替代实际识图服务|

<a id="place"></a>
## 实测、摆放、悬挂与替换

|操作 · 程序|主入口与补充|复用办法与依赖|复用 · 证据 · 限制|
|---|---|---|---|
|量实物、记结果|工坊 [native.actual / indexed](../../源码/qianxing_studio/assets/native.py)，旧工作台 [measure_glb_file / MeasuredCache](../../源码/miliastra_studio/assets/measure.py)，疯狂世界 [prefab_shape](../../草稿/参考仓库/上游最新/疯狂世界/scripts/prefab_shape.py) [旧测量表](../../草稿/参考仓库/上游最新/疯狂世界/data/measured_bounds_seed.json)|Python、NumPy、GLB。真实顶点优先，按模型版本复用测量，旧表补查缺项|B · 工坊本地，缓存源码。别拿目录尺寸、原点或旧种子表替代真实脚底|
|拖放、贴墙、对齐表面|疯狂世界 [blender_editor_drag](../../草稿/参考仓库/上游最新/疯狂世界/scripts/blender_editor_drag.py) [scene_builder](../../草稿/参考仓库/上游最新/疯狂世界/scripts/scene_builder.py)，工坊 [place_on_surface](../../源码/qianxing_studio/modeling/recipes/generate.py)|Blender。前者取视口命中，后者参考表面挂接。对齐后再查承托|C · 源码。旧拖动只对支点，原素材栏依赖旧库。贴墙转角和手改后重新贴合未确认|
|逐脚落地和试摆取消|工坊用[承托计算](../06%20共用程序/README.md#space)，旧工作台 [seat_multi_foot_on_surface / static_drop_trial / swap_asset_in_place](../../源码/miliastra_studio/assets/placement.py)|Python、NumPy。对每个脚算间隙，在副本试落与换件。真实替换结合[工坊换件](../02%20建模/README.md#image)|B · 源码。静态竖落和水平避叠有适用范围，不能保证任意物体安稳落筐|
|换斜梁上的灯|渡口 [hanging_face / lamp_fit / check_nearby](../../源码/harbor/model.py) 和茶铺 [pin_hanging](../../源码/stage4_native/contact.py)|Python、NumPy、实际网格。取顶端接触带、穿梁、侧边和邻件检查。替换后重算挂点|B · [本地两种灯](../07%20已有成功案例/README.md#pier)。茶铺可补挂点。反重力 [placement](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/placement.py) 曾漏报转动穿梁，见[复核](../../文档/能力吸收交接/本地验收.md)，不直接沿用旧侧栏|
|沿路排列、避门、桌椅分布|工坊 [line_fittings / plan_region](../../源码/qianxing_studio/spatial/placement.py)，旧茶铺 [solve_seating / door_clearances](../../源码/stage4_layout/seating.py) [原排布](../../源码/stage4_layout/placement.py)|Python、NumPy。工坊版按米、Z 向上，输入边界和禁入区域。茶铺补椅子拉出和门扇范围|B · [本地空间记录](../../文档/第四阶段交接/第四阶段本地验收.md)。平面占地需配高度和通路检查|
|堆叠、装筐|Tumblify [snap.SurfacePicker](../../草稿/参考仓库/上游最新/Tumblify/src/Tumblify/snap.py) [collision](../../草稿/参考仓库/上游最新/Tumblify/src/Tumblify/collision.py) [bridge.World / DropBakeJob](../../草稿/参考仓库/上游最新/Tumblify/src/Tumblify/bridge.py)|Blender、Box3D 本机库。补表面吸附、碰撞形体和多物体落下。简单试摆优先用旧工作台的静态算法|C · 源码。本机二进制可用性和工坊逐件撤销未核实|

**保存搭配**　现成的[手搭配方](../02%20建模/README.md#param)可留成员关系。[成组联动](../../源码/qianxing_studio/project/linked.py)可看局部例外。未确认个人收藏、组合、图片索引和新版本编号已能一起迁移。
