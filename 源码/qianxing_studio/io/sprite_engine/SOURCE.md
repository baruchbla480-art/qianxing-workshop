# 登记图输出静态或动画 GIA

2026-12-28。Interverse，3D Model → GIA Converter，29932424a31e69104a109a94509f330e74866f01，GPL-3.0，完整条款在 ../reduction/模型转千星/LICENSE。
export.mjs 依据 js/sprite-studio.js:1123–1225 的像素尺寸、支点、动作、单次播放和首播语义适配。调用 ../reduction/模型转千星/engine/convert/converter.js，原版 sprite.js、rect-optimizer.js、cap.js 和依赖，及 engine/gia/gia-writer.js、anim-graph-blob.js。除三维分层路径的 pixelperfect.js 改动见 ../surface_engine/SOURCE.md 外，所用原版引擎文件按字节保留。浏览器代码不随包运行。
原程序单位按 0.1 米每倍率，控制图和跟随组件按原版 6.7.0 写入。帧原点是裁后图左上角，支点默认下边中点。输出使用另存策略。工坊独立解出实体、首播、速度和帧表。文件回读不代表游戏播放实测。

新增帧表与 GIF 适配。像素.mjs 复用上述原件 js/sprite-studio.js:68–422，源文件指纹见模块头，改用 RGBA 数组代替浏览器画布。解帧由既有隔离 Python / Pillow 完成。调用解释器和 Node 只使用本机固定配置，不接受外部命令。
