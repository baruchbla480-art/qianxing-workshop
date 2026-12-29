# Miliastra Studio — GPL-3.0 合规来源与修改总表（NOTICE.md）

本工具本体（`源码/miliastra_studio/` 与 `源码/studio.py`）按 **GNU General Public License v3.0 (GPL-3.0-or-later)** 许可组织：个人本机修改自用无公开义务；若对外分发工具本体，须向接收者一并提供对应源码、GPL-3.0 许可副本及本来源与修改声明。

**版权与数据边界声明**：
1. 创作者使用本工具产出的 3D 模型、建筑、千星关卡与 `.gia` 成品归创作者自身，不受 GPL-3.0 限制。
2. 《原神》游戏官方模型（`.glb`）与缩略图（`.webp`）版权归米哈游所有，严格存放在 `.gitignore` 忽略的本机独立目录（`本地素材库/7.3.0/`）仅供离线预览，**绝不写入工具源码或随源码分发**。
3. 所有无许可/闭源仓（`千星官方知识库`、`素材AI描述`、`素材搜索skill`、`渊星工具箱`、`GenshinUGC_Blender_Bridge`、`动画`、`程序化造车`、`miliastra-ugc`）及研究受限仓（`SuperFit`、`ShapeAssembly`、`ShapeMOD`、`Hunyuan3D-2`）**一行代码未搬运**，仅借鉴公开设计原理独立重写。

## 合规移植与参考算法清单（逐仓记录提交哈希、许可与改动）

| 上游仓库 | 固定提交哈希 | 上游许可 | 落入本工具模块 | 移植内容与核心修改 |
|---|---|---|---|---|
| `Nahida-GIAStudio`（纳西妲） | `59216889c` | GPL-3.0 | `protocol/appearance.py`, `protocol/gia_codec.py`, `assets/library.py`, `assets/data/template_overrides.json`, `convert/mesh_ops.py`, `art/lighting.py` | 移植 7.3.0 槽位 22 `f1–f14` 规则、197 条 `template_overrides.json`、检索评分与防闪烁微移；剥离 Vue/Three.js，修复空点回落地面与天花板 `canStand` 误判，正名 `color_strength` |
| `XingGou`（星构） | `5e05593e1` | GPL-3.0 | `project/migrate.py`, `modeling/recipes.py` | 只读迁入 `starscene/1` 与草案流程；未采用其缺欧拉序转换的多轴旋转公式 |
| `miliastra-crazyworld-3d-modeling`（疯狂世界） | `058267536` | GPL-3.0 | `art/knowledge.py`, `qa/scene_audit.py`, `protocol/specs.py` | 整合 36 篇美术规则、悬空/穿模/共面/视线检查与三棱柱 W 口径；去除整场清场与外部绝对路径依赖 |
| `Miliastra-Blender-Toolkit`（千星Blender工具包） | `97402a1e4` | GPL-3.0 | `modeling/primitives.py`, `protocol/gia_codec.py` | 移植 11 体生成、动态根组件与自动组装节点图；**修复**三棱柱 `/0.075` 错算、棱柱/棱锥 `+Y/+X` 朝向矛盾及 `opacity` 误接 BSDF Alpha |
| `miliastra-3d-model-to-gia`（模型转千星） | `29932424a` | GPL-3.0 | `convert/mesh_ops.py`, `protocol/specs.py` | 移植直角三角片 `100/13` & `100/27`、矩形配对、体素+内部剔除+Marching Cubes、缩放 50 切分与贴花分层；**修复** L635 体素误压 1mm 薄片 bug，废除按面积静默丢小件 |
| `miliastra-decoration-splitter`（拆件） | `11f13de64` | GPL-3.0 | `protocol/math3d.py`, `protocol/wire.py`, `protocol/gia_codec.py` | 移植父子世界变换与逆换根算法（统一处理父缩放 0.1/1.0）及未知 protobuf 字段保序透传 |
| `Miliastra-Tools` | `44db6abd0` | GPL-3.0 | `protocol/wire.py`, `convert/mesh_ops.py` | 移植线稿转矩形带与 protobuf 线级读写规则 |
| `GameArchitect` | `fca9e7f0e` | GPL-3.0 | `modeling/architecture.py`, `modeling/recipes.py`, `assets/layout.py` | 移植分段载具/道具/家具/人形架构与黑白户型图墙/门弧识别；砍掉城市大地图模块 |
| `Tumblify` | `cc37f2d3c` | GPL-3.0 | `assets/placement.py`, `convert/fitting.py` | 借鉴静态试落与基础体几何识别，纯 Python/NumPy 实现，未搬运 Windows DLL |
| `fSpy-Blender` | `eec40b085` | GPL-3.0 | `art/reference.py` | 移植 `.fspy` 二进制头解析与主点 `shift_x/shift_y` 换算公式 |
| `TrenchBroom` | `6b68189a4` | GPL-3.0 | `project/schema.py`, `project/undo.py` | 移植关联组属性锁与 `deleted_by_user` 刻意删除例外保护思路 |
| `CGAL Shape_detection` / `Sverchok` / `CAD_Sketcher` | 上游稳定版 | GPL-3.0+ / GPL-3.0 | `convert/fitting.py`, `modeling/surfaces.py` | 借鉴圆锥轴线拟合、车削截面与二维约束公式，纯 Python/NumPy 独立封装 |
| `genshin-miliastra-mcp`（千星MCP） | `70470757d` | MIT（尺寸表注 CC BY 4.0） | `protocol/specs.py`, `bridge/delivery.py` | 移植 11 体名义外框（含 M 口径与未标定说明）与交付清单核对（突破 2000 名称截断上限，投送默认关） |
| `Pascal` | `e5520a9f2` | MIT | `modeling/expressions.py`, `project/undo.py`, `assets/layout.py` | 移植白名单安全公式求值、铰链滑轨、参数扫值自检、三方合并与室内布局约束 |
| `BOSL2` | `e3d33174a` | BSD-2-Clause | `modeling/anchors.py`, `modeling/arrays.py`, `modeling/surfaces.py`, `modeling/recipes.py` | 移植命名锚点占用、全类阵列、截面放样与渐开线直齿轮精确中心距公式 |
| `Atrium` | `33b4b5413` | MIT | `modeling/architecture.py` | 移植无布尔矩形分板开洞与锁定重排算法 |
| `BuildingTools` | `021653464` | MIT | `modeling/architecture.py` | 移植平顶/硬山/歇山屋顶、门窗芯与楼梯参数化构造 |
| `blender-agent-studio`（Blender助手） | `3f4fc0a26` | MIT | `art/reference.py`, `ui/viewport_api.py` | 移植 3–32 点 PnP 相机拟合、剪影 IoU 校验与带帧号视口协议（对 AI 开放只读拾取） |
| `meshoptimizer` / `Manifold` / `restruct` / `pyRANSAC-3D` / `Khronos glTF-Validator` / `TripoSR` | 详见 6 号表 | MIT / Apache-2.0 | `convert/mesh_ops.py`, `modeling/surfaces.py`, `art/reference.py`, `convert/fitting.py`, `convert/importer.py` | 借鉴保边界/UV 减面、流形检验、缺面残差定位、圆柱拟合、glTF 诊断与可选单图外挂接口 |
| `miliastra-image-to-primitive-shape-ui`（图片转图元新版） | `20aa5cb86` | 混合开源（仅取纯算法思路） | `convert/mesh_ops.py` | 仅取三维贴牌底到顶覆盖次序纯算法，未打包任何子组件权重 |
| 本方既有模块（`miliastra_scene`/`stage4_layout`/`harbor`/`AG`） | 本地仓库 | GPL-3.0 | 全包 | 整合真三角面净空、双路独立 GIA 校验、8 类地区风格与逐脚贴合，彻底剥离作品名特判与外部路径依赖 |
