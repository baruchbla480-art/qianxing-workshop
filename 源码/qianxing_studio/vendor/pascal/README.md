# Pascal 的尺寸、图纸和共享计算入口

工坊在本机用 Node 24 执行 Pascal 原版 TypeScript。版本和文件逐条列在 [来源.md](来源.md)，变体和围栏见 [变体来源.md](变体来源.md)。原始许可留在相应包内。网页面板和工具定义一并保留作核对，Blender 面板由工坊绘制。

- `register.mjs` 只给本目录下的脚本解析原包、相对导入和 TypeScript 类型。支持 `@pascal-app/core`、已收录的 core 子路径、zod、dedent 和 three。增加子路径时应先追踪并核对其源码。
- `core.mjs` 汇集已接入的原版导出。尺寸和图纸、建墙和更新墙面、围栏、编辑规则和 `settleSceneEdit` 等共用一份注册表。使用方可从同一目录导入 `./core.mjs`，原版文件仍用原始导入语句。
- `runtime.py` 从工坊设置读 Node 路径。Python 用 `Worker('dimensions.mjs').call(参数字典)` 启动本机子进程。每行收发一个 JSON，入口固定为本包里的文件。插件注销时调用 `close()`。没有网络服务，也无需现场安装包。
- `dimensions.mjs` 把 Blender 的三维锚点投影到标注平面。原版负责校验、线段和圆弧计算、图纸联动和排版。结果再变回世界坐标，交由 `project/picking` 在视口画线、箭头和文字。标注只随稿件保存。
- `packages` 保留上游相对目录。zod 取其 v4 的全部 ESM 运行模块，dedent 保留原发行包。两个包的版本和归档摘要均核对上游 `bun.lock`。

在项目根目录执行 `python -X utf8 -B 测试/工坊指认/来源.py` 可逐项核对 Git 文件和依赖归档。加 `--copy` 只补缺少的原文件，如现有文件不符便停止。上游自带的 Bun 测试可用 `测试/工坊指认/原测入口.mjs` 预载，在当前目录运行。测试环境在项目草稿里，日常使用无需 Bun。
