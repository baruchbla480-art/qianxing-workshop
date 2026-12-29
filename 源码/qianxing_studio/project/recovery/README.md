# 工坊恢复记录

2026-12-27，GPL-3.0。主稿是当前 Blender 文件。自动留底存在配置中的 QIANXING_WORK 下的“工程历史”。每次写入只新增变过的内容块和一张不可变清单。清单最后发布。读旧文件不整理历史，也不自动写回。八个命名点另把它们用到的内容块带进 .blend，起始版不占名额。

## 调用约定

操作按钮和 AI 命令都经 qx.execute。命令中的 id 指零件编号，project 指稿件编号，revision 是当前版号。按名字恢复用 checkpoint，按内容恢复用 snapshot。一个命名点可以更新到当前版。换名字不会改历史。整版取回会产生新的一步，可以单独撤回。只取回一项不能改手拉的点和节点树。

|命令|参数和用途|
|---|---|
|recovery_status、recovery_start、recovery_stop|查看、开启、暂停自动留底。带窗口的 Blender 默认开。后台默认关，环境变量 QIANXING_AUTOSAVE 可设 0 或 1。|
|check_sources|比较当前 .blend、导入包和各成员。外部路径缺失的旧记录只核内嵌字节。|
|save、recovery_copy|用 path 指定另存文件。原路径不改。后一项另开禁用自动脚本的后台 Blender 打包、重开并核对。传入 project 和 snapshot 可从独立备份建稿。|
|inspect_project|用 path 指定旧的 JSON 工程或 .blend，完全只读。|
|checkpoint、drop_checkpoint|用 name 指定名字。最多八个，同名更新。去掉名字仍保留磁盘历史。|
|list_checkpoints、list_revisions、list_recoveries|命名点、当前分支历史、独立备份。历史默认 20 条，可传 limit。|
|inspect_revision|按 snapshot、checkpoint 或 targetRevision 查看整稿差异，也能用 id 和 attribute 看一个旧值。|
|restore_checkpoint、restore_revision、scene_rollback|按 snapshot、checkpoint、targetRevision 或 steps 取回旧版。|
|restore_attribute|用 id、attribute 取回属性。支持 location、rotation_euler、size、size.0、appearance.color、material_slot、params、locks 等。|

## 出处与合并

|文件|依据及适配|
|---|---|
|archive.py|自家 441f40d 的 miliastra_scene/engine.py 中断保护、版本来源核对和只读验证。去掉按同目录共用版本号命名的镜像。工坊用工程号分目录、内容摘要作不可变文件名，临时落盘与发布共用 protocol/files.py。|
|__init__.py|纳西妲 59216889c06b2b52a7bcbf8a0dcd517d2d2eb1de，GPL-3.0，useEditorStore.ts、core/scene.py 和 mcp_server.py。把网页轮询换成 Blender 主线程的修改事件和定时器。仍跳过正在拖动、渲染和编辑的现场。|
|archive.py 和 __init__.py|Pascal e5520a9f2b8a1bd60132184102d3abfd7f314fb8，MIT，scene-checkpoint.ts。保留八个名字、同名替换，原版 5000 件限制和只记录指纹的方式不沿用。原版实测入口在测试目录。|
|sources.py 和 assets.py|自家 441f40d 的 stage4/live.py、stage3_car/identity.py。原模型、对象、修改器和材质走项目原指纹。无法从参数重建的手改数据另写成经过核对的 Blender 数据库。|
|restore.py|自家 441f40d 的 miliastra_studio/project/undo.py 和 miliastra_scene/engine.py，纳西妲上述提交的 core/scene.py。恢复采用新版本，保留现有历史，经过同一套事务和锁。|
|copies.py 和 worker.py|自家 441f40d 的 stage4/live.py、miliastra_studio/project/store.py。另存、打包和校验单独实现。渊星 recovery.py 只作功能对照，没有使用其代码。|

测试见项目下的“测试/工坊恢复”。没在游戏里看过。
