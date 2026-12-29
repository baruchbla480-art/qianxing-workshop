# 潮汐渡口 · 代码与显示素材来源

2026-12-26　继续核验反重力的斜挂方法及三表。model.py、app.js 改用本地灯具的接触带、三角形切边和邻近箱体复核。bundle.py 独立核对来件与实物，保留原件。没有新引入对方脚本、贴图或原工具依赖。

2026-12-26　构件库 forms 采用本项目持续建模专项的四份构造和核验方法。主对话改用 stage4.kit、共用的直角厚板、独立工程身份、单件材质、原有离线编码与双读链。未接入来件的启动器、导出器、工程身份或覆盖手改的逻辑。上游版本与使用范围据批内出处及保留的代码头，未再次联网核定全部参考图。

- [拱窗出处](../../草稿/持续建模研究/交付/拱窗等厚真孔·石券步桥/源码/来源.md)中的 Ian Karanja，Building Tools 0216534645b15b3f8aac0bd1d7e6674e2972b9b3。arch.py 的 arc_samples 和 split 保留[MIT 署名与许可](forms/BuildingTools-MIT.txt)。
- [齿轮出处](../../草稿/持续建模研究/交付/机械轮真轴孔·立轴绞盘/源码/来源.md)中的 meadiode，cq_gears e73874cf17a25447a99b1e7c22a4d5af38560e9c。cq_ref.py 为数值校核尺，保留改动说明与 [Apache 2.0](forms/CQ-Gears-Apache-2.0.txt)。成品卷轴只作观察。
- [木作出处](../../草稿/持续建模研究/交付/透榫斜背椅·斜撑站桌/源码/来源.md)中的 Zach Steindler 椅子据结构另写。Joseph Paul 的 standesk 7781a4c871b196728ccc48c04dd3f3a831f1612b 声明公共领域，joints.py 转写斜撑四点和桌板、脚踏、孔位关系。没有复制上游照片。
- [舟作出处](../../草稿/持续建模研究/交付/雪松舟型线·卷边浴缸/源码/来源.md)中的 Simeon Warner 的 Fran 图纸用于校形和尺寸对照。hull.py 的斜率计算移自 SciPy 1.15.3 e29dcb65a2040f04819b426a04b60d44a8f69c04，保留[BSD 三条款和修改说明](forms/hull.py)。本地预览只嵌入几何数据和查看代码。

2026-12-26。本目录按随附 [GNU GPL 第三版](LICENSE) 保留开源移植及改动的源代码。仅本地使用。许可正文适用相应代码，未给游戏显示素材另行授予分发权。

- [疯狂世界](../../草稿/参考仓库/miliastra-crazyworld-3d-modeling/README.md) 的本地提交为 98f0f7709376951dde9bfc4ba67ee86de717d7b6。learned.py 移入 scripts/prefab_shape.py 的 profile，改写 scripts/blender_editor.py 的 matches、examples/road-bend/build.py 的 route。移掉插件上下文，增加挂法、三向尺寸过滤、半径检查及可调转角。model.py 用同一条线的内外偏移算桥栏，用端点而非名称建支撑。代码修改于 2026-12-26，原仓库无改动。
- 同库 scripts/blender_editor_drag.py 的 drop_point 只返回位置。新实现用命中三角面、法线和宿主局部坐标。examples/room-entry/build.py 的 fit_rect 以外框对齐。新实现按接触顶点找偏心，落座检查按真实脚底多点。examples/skyfin/build.py 的 strut 已有 stage4.kit.Kit.beam 等价计算。examples/kits/assemblies.py 和 scene_builder.py 提供参考，复制后新建身份，跨组挂点不允许随意移走。
- [Interverse](../../草稿/参考仓库/miliastra-3d-model-to-gia/README.md) 本地版本 29932424a31e69104a109a94509f330e74866f01，GPL-3.0。参考 js/editor/picking.js 的可见像素集合、history.js 的作用域、stats.js 的分项、engine/convert/coalesce.js 和 rect-optimizer.js 的分色原则。已按现有 WebGL2 和实体箱体重写。未引入 Three.js、原应用、颜色近似删除或 reduceToTarget 的丢件路径。view.js 从项目第四阶段 orbit.js 适配，改为按测量数据选灯及开间控制。批注、交接和编辑由本地代码实现。
- 编码沿用项目 stage4_convert._build、stage3_fallback、[锁定清单](../stage4_vendor/versions.json)及 [offline_gia 说明](../stage4_vendor/offline_gia/使用说明.md)，复核走 miliastra_scene/verifier_gia.py 和 gia_crosscheck.mjs。来源与模板边界见 [SOURCES](../../资产/SOURCES.md)。未调用旧命令、外部转换器或参考库进程。原始组件的版本号记录编码链，渡口输入另有 harbor.source.1。
- 原生模型取 [项目内已验证显示依赖](../../样板/第四阶段/小店/显示依赖/)，只读取 model.IDS 中八个编号。来源渊星 1.2.7，以 stage4_native/verified.py 固定摘要核实。显示网格带合并底色图和部分透明裁切，原生编号单独进入包。未复制插件或整库。贴图改形输入为项目样板 同源两灯.glb，底层只读静态 GLB 解析和材质分离沿用 stage4_glb/source.py。
- 星构、渊星工具箱、纳西妲、千星游戏 MCP 在本轮主对话中只有项目拆解与已有本地使用证据。未独立直读这四套完整源码，未作原工具同题速度、美术优劣或全面追平判断。
- 2026-12-26　复核[反重力四批](../../草稿/能力吸收/反重力/交付/交付说明.md)的 measure.py、placement.py、visual_qa.py、三表及本地实物。layout.py 在现有八个显示网格、MeshIndex 和 sightline 上独立实现底带分组、逐点间隙、双机位遮挡和受保护的局部试改。仅借用方法和反例。未引入协作者的启动器、运行脚本、星构代码、外部素材库、任何新素材授权或运行依赖。详见[复验范围](../../文档/能力吸收交接/本地验收.md#recheck)。
