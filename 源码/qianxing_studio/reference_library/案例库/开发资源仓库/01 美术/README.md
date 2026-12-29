# 01 美术

[总导航与标记](../README.md) · [美术需求](../../最后讨论/美术/美术.md) · [照图建模](../02%20建模/README.md#image) · [挑素材](../03%20素材/README.md) · [导出外观](../05%20千星转换/README.md#look) · [作品对照](../07%20已有成功案例/README.md)

**想看房子为什么像盒子**，先查建筑正反例和造型语言，再看茶铺的灰模与成稿。**想看颜色为什么变了**，先对比本色和灯下效果，再核对千星能保存的字段。下表的「资料」可以原地读，不能据此断言程序已跑通。

## 风格、配色与参考图

|要查什么 · 类型|来源和打开位置|怎么用、要什么|复用 · 证据 · 注意|
|---|---|---|---|
|轮廓、比例、主次 · 知识|疯狂世界 [造型语言](../../草稿/参考仓库/上游最新/疯狂世界/references/shape-language.md) [建筑指导](../../草稿/参考仓库/上游最新/疯狂世界/references/building-art-direction.md) [案例](../../草稿/参考仓库/上游最新/疯狂世界/references/building-art-cases.md)|用 Markdown 对照屋顶起伏、墙体进深、门窗厚度和大中小形|A · 资料。先定位具体部位，例图比例只适用于相应题材|
|地区、用色 · 知识与图|疯狂世界 [地区风格](../../草稿/参考仓库/上游最新/疯狂世界/references/region-style-guides.md) [建筑配色图](../../草稿/参考仓库/上游最新/疯狂世界/references/building-art-color-study.webp) [光照与氛围](../../草稿/参考仓库/上游最新/疯狂世界/references/lighting-and-atmosphere.md)|对照主色、辅色、点缀色和材质分区。图可直接打开|A · 资料。别把灯光染色当材料底色|
|室内和陈设 · 知识|疯狂世界 [室内](../../草稿/参考仓库/上游最新/疯狂世界/references/interior-art-direction.md) [主道具](../../草稿/参考仓库/上游最新/疯狂世界/references/hero-props.md) [装饰复核](../../草稿/参考仓库/上游最新/疯狂世界/references/decoration-review.md) [防重复](../../草稿/参考仓库/上游最新/疯狂世界/references/dressing-repetition.md) [植物](../../草稿/参考仓库/上游最新/疯狂世界/references/planting.md)|查入口、使用痕迹、成组摆设和重复节奏|A · 资料。场景用途优先，具体摆法见[素材](../03%20素材/README.md#place)|
|构图、取景 · 知识|疯狂世界 [构图](../../草稿/参考仓库/上游最新/疯狂世界/references/scenic-composition.md) [可见性](../../草稿/参考仓库/上游最新/疯狂世界/references/visibility.md) [几何与画面](../../草稿/参考仓库/上游最新/疯狂世界/references/geometry-and-visual-qa.md) [资料全集](../../草稿/参考仓库/上游最新/疯狂世界/references/)|按行进方向和人眼高度查焦点、遮挡、前中后景|A · 资料。大场景的尺度不能照套单件|
|现成参考图 · 图片|疯狂世界 [图库](../../草稿/参考仓库/上游最新/疯狂世界/assets/gallery/) [夜港](../../草稿/参考仓库/上游最新/疯狂世界/assets/gallery/harbour-night.png) [山亭](../../草稿/参考仓库/上游最新/疯狂世界/assets/gallery/hilltop-pavilion.png) [配套例子](../../草稿/参考仓库/上游最新/疯狂世界/examples/)|本地看图，按相同题材找轮廓、色块或镜位依据|A · 资料。是工具示例，未当作官方实景或个人偏好|
|已有作品的图 · 图集|茶铺 [白天](../../成品/第四阶段/小店/固定机位/白天/) [灯下](../../成品/第四阶段/小店/固定机位/灯下/) [沿途](../../成品/第四阶段/小店/固定机位/沿途/) [灰模到还原](../../成品/第四阶段/小店/同角度对照.html)|同机位看照明，再看摆件、檐口和招牌。用浏览器或图片查看器|A · 本地。五对日夜照片见[拍摄记录](../../文档/第四阶段交接/第四阶段本地验收.md)，灯没烘进静态文件|
|同一候船间的三种风格 · 工程与图集|反重力 [璃月挑檐](../../草稿/能力吸收/反重力/交付/03_候船等候间多风格与美术对照/样件/waiting_hall_liyue_eave.blend) [枫丹拱券](../../草稿/能力吸收/反重力/交付/03_候船等候间多风格与美术对照/样件/waiting_hall_fontaine_arch.blend) [稻妻石垣](../../草稿/能力吸收/反重力/交付/03_候船等候间多风格与美术对照/样件/waiting_hall_inazuma_ishigaki.blend) [审图工作台](../../草稿/能力吸收/反重力/交付/04_画面检查闭环与陌生坡地反例/改动/workbench/打开素材与审图工作台.html)|用 Blender 或本地网页对照同一用途下的屋面、柱式和陈设。程序可查 [visual_qa](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/visual_qa.py)|C · 本地试稿。先看[复核限制](../../文档/能力吸收交接/本地验收.md)，原侧栏曾漏报干涉，风格稿也不代表个人选择|
|让 AI 按问题查资料 · 程序|旧工作台 [knowledge.py](../../源码/miliastra_studio/art/knowledge.py) 的 `query_art_knowledge`、`evaluate_applicability`。来源之一是[反重力地区表](../../草稿/能力吸收/反重力/交付/02_素材栏与测量摆放模块/改动/src/ag_studio/art_styles.py)|Python。先查地区轮廓、结构、材料，再回上面原文找依据|B · 源码。已有八组地区资料，固定建议值不代表用户偏好。两份索引有重叠|

<a id="light"></a>
## 材质、灯光与拍摄

|用途 · 类型|主入口与补充|能取什么、依赖|复用 · 证据 · 边界|
|---|---|---|---|
|车漆、金属、玻璃 · 程序|汽车 [geom.materials / finish](../../源码/stage3_car/geom.py) [looks.apply](../../源码/stage3_car/looks.py) [studio.setup](../../源码/stage3_car/studio.py)|Blender。取材质构造、棚灯、反射和机位，将车身部位映射换掉|B · 本地。配色名和玻璃替色属车，原高车进游戏的损失见[案例](../07%20已有成功案例/README.md#car)|
|木瓦、铜边和店内光 · 程序|茶铺 [studio.new_mat / lighting / focus](../../源码/stage4/studio.py) [scene.cameras](../../源码/stage4/scene.py) [render](../../源码/stage4/render.py)|Blender。取材质、固定相机和日夜灯组，机位坐标随场景改|C · 本地。茶铺专用布光不能当通用曝光值|
|灰模、本色、还原同角度 · 程序|工坊 [studio.diagnostic_material / create_camera](../../源码/qianxing_studio/preview/studio.py) [render_set / raw_surface / restored](../../源码/qianxing_studio/preview/render.py) [取景参数](../../源码/qianxing_studio/preview/evidence_settings.py)|Blender、NumPy、本机模型。共用相机和范围，分开看形状、原色与还原件|B · 本地有拍图和回读记录。`raw_colors` 可查遮罩估色。未确认三种画面已能一键同步切换|
|原件贴图和染色 · 程序与数据|工坊 [load_surface / apply_tint / estimate_mask](../../源码/qianxing_studio/assets/surface.py) [岩石表](../../源码/qianxing_studio/assets/data/rock_materials.json) [颜色换算](../../源码/qianxing_studio/project/colors.py)|Blender、本地 GLB 和缩略图。先取原材质，分开显示估色和实际底色|B · 本地。部分叶片是白遮罩，估色只用于预览，见[迁入记录末段](../../源码/qianxing_studio/project/migrate/README.md)|
|气氛和天空 · 程序|工坊 [atmosphere.time_look / panorama / illuminate](../../源码/qianxing_studio/preview/atmosphere.py) [天空原式](../../源码/qianxing_studio/preview/sky/genshinSky.ts)。纳西妲 [场景预设](../../草稿/参考仓库/上游最新/纳西妲/frontend/src/three/scene-effects.ts)|Blender 优先。对照工作室、白天、夕阳、夜晚的色温与强度。上游为 TypeScript、Three.js|B · 本地有天色预览。云、银河、插值和灯亮度未在游戏标定|
|材质细节、描边和光晕 · 程序|纳西妲 [模型材质](../../草稿/参考仓库/上游最新/纳西妲/frontend/src/three/modelLibrary.ts) [填充](../../草稿/参考仓库/上游最新/纳西妲/frontend/src/three/fillMaterials.ts) [后处理](../../草稿/参考仓库/上游最新/纳西妲/frontend/src/three/genshinPost.ts) [第三方说明](../../草稿/参考仓库/上游最新/纳西妲/THIRD_PARTY.md)|Three.js。按效果取参数和混色方法。Blender 自带着色、阴影、雾和合成优先|C · 源码。网页效果不随 GIA 自动保留，无需整套搬入|
|风格化材质备选 · 程序|旧工作台 [lighting.py](../../源码/miliastra_studio/art/lighting.py) 的 `apply_blender53_lighting_preset`、`build_blender53_stylized_material`|Blender 5.3。补看节点搭法，与工坊已有棚灯重合|C · 源码。未确认和现行预览参数一致|

<a id="check"></a>
## 从画面找到要改的零件

|问题 · 程序|直接入口|用法与依赖|复用 · 证据 · 限制|
|---|---|---|---|
|轮廓、留白、灰度、过曝|旧工作台 [deep_checks.py](../../源码/miliastra_studio/art/deep_checks.py) 的 `check_silhouette_and_negative_space`、`check_grayscale_hierarchy_and_overexposure`|Python、NumPy。输入轮廓遮罩或图像，筛出值得再看的角度|C · 源码。明暗阈值不决定好不好看|
|重复、悬空、遮挡|疯狂世界 [audit_scene](../../草稿/参考仓库/上游最新/疯狂世界/scripts/audit_scene.py) [check_visibility](../../草稿/参考仓库/上游最新/疯狂世界/scripts/check_visibility.py) [check_dressing](../../草稿/参考仓库/上游最新/疯狂世界/scripts/check_dressing.py) [assembly_repetition](../../草稿/参考仓库/上游最新/疯狂世界/scripts/assembly_repetition.py)|Python、Blender。补重复和构图提示。当前稿视线先用[共用空间计算](../06%20共用程序/README.md#space)|C · 源码。原脚本按文件和场景组织，结果需对回当前编号|
|同视角对照、局部试改善|疯狂世界 [compare_vistas](../../草稿/参考仓库/上游最新/疯狂世界/scripts/compare_vistas.py) [review_views](../../草稿/参考仓库/上游最新/疯狂世界/scripts/review_views.py)。渡口 [clock_survey / clear_sign](../../源码/harbor/layout.py)|前者用图像和相机资料，后者用 NumPy 和现场网格算移牌前后钟面有多少没被挡|C · 前者源码，后者[本地](../07%20已有成功案例/README.md#pier)。固定目标和移动规则只适合该例，透明面可能误挡|
|参考图差在哪|工坊已收的 Blender 助手 [compare_reference](../../源码/qianxing_studio/bridge/validation/compare_reference.py) [review_likeness](../../源码/qianxing_studio/bridge/validation/review_likeness.py) [render_evidence](../../源码/qianxing_studio/bridge/validation/render_evidence.py)|Blender、NumPy。先[对齐相机](../02%20建模/README.md#image)，用相同参考、构图和前景看修改前后。后一个复核脚本读比较报告|B · 源码。换镜位要重新比较，无法据此猜出背面或整体相似度|

**还缺的连接**　按题材和部位查参考图、保存用户明确认可或否决的理由、把画面差异指回现场零件并[单独撤回试改](../04%20AI%20协作/README.md#edit)，尚未找到串起来的完整实现。
