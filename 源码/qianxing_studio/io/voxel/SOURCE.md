# 体素输出来源

2026-12-27 由千星工坊改写为 Python 和 NumPy，沿用 GNU GPL 第 3 版。许可证全文见同目录 LICENSE。

上游为 Interverse 的 3D Model → GIA Converter，离线仓库「模型转千星」修订 29932424a31e69104a109a94509f330e74866f01。项目内保留其原始目录 草稿/参考仓库/上游最新/模型转千星。

- engine/convert/voxelize.js 的逐面插值、格内平均色、外部六连通洪泛、首个近色聚类和三轴贪心合盒移至 grid.py。
- engine/convert/marchingcubes.js 的占有场、平滑、等值偏移、角点与边插值移至 surface.py。table.py 取自该文件标明的 Paul Bourke 256 项经典三角化表。采用负值表示内部，调整输出顶点顺序使法线朝外。
- engine/convert/color.js 的重复纹理采色、透明阈值与 RGB 距离改为工坊的图像方向和实际材质输入，兼容镜像、延展、裁切。默认阈值 0 仅对完全透明留空。
- engine/convert/converter.js 第 358 至 413 行的两种输出在 build.py 和上层 shell.py 接入。新输出使用工坊米制与实际宿主限长。保留原件及来源，近似须先预览并确认。
- 旧工程第三阶段反重力 stage3_mesh_convert.mjs 的同厚合并改写为网格整数坐标核销。仅合并共用完整端面、厚度和高度一致的水平相邻格，不跨间隙。保留每个来源面的编号，可限定色差与最大边长。
- openings.py 新增沿三轴的通孔抽查。斜孔、细孔和视角相关损失仍需用指定射线及同机位对照检查。
