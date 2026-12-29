T=dict(type='string',minLength=1,maxLength=256)
V=dict(type='array',items=dict(type='number',minimum=-1e6,maximum=1e6),minItems=3,maxItems=3)
def rows(fields,required,n=512):
    return dict(type='array',maxItems=n,items=dict(type='object',additionalProperties=False,properties=fields,required=required.split()))
H=dict(type='object',additionalProperties=False,properties={'m':dict(T,enum=['flat','auto','aligned','free']),'in':V,'out':V},required=['m','in','out'])
PARAMS=dict(path=dict(type='string',description='本地 GIA 副本，按 guid 指定物件。原动画器显示坐标 Y 向上，米、YXZ 度。'),
    rig=rows(dict(id=T,type=dict(T,enum=['bone','target','proxy','pole']),pos=V,rot=V,parent=T,length=dict(type='number',exclusiveMinimum=0)),'id type pos'),
    parents=rows(dict(id=T,parent=T),'id parent'),
    ik=rows(dict(bone=T,target=T,pole=T,influence=dict(type='number',minimum=0,maximum=1),iterations=dict(type='integer',minimum=1,maximum=100),chain=dict(type='integer',minimum=1,maximum=128)),'bone target'),
    clips=rows(dict(name=T,duration=dict(type='number',minimum=.03,maximum=3600),loop=dict(type='boolean'),compress=dict(type='boolean',description='超过49点时允许按原算法有损压缩'),yaw=dict(type='number'),
        keys=rows(dict(id=T,t=dict(type='number',minimum=0),pos=V,rot=V,pos_tangent=H,rot_tangent=H,interp=dict(T,enum=['linear','ease','step'])),'id t',50000)),'name duration keys',5),
    precision=dict(T,enum=['low','normal','high'],description='原版位置容差依次 0.01、0.003、0.001 米，角度容差 1.5、0.5、0.2 度'),
    input_frame=dict(T,enum=['world','local'],description='输入运动器的位移基准，缺省 world，已知是本地轴时填 local'),
    initial=dict(type='integer',minimum=0,maximum=4),frame=dict(T,enum=['world','local']),
    times=dict(type='array',items=dict(type='number',minimum=0),maxItems=1024,description='按秒求初始动作世界姿态'),
    playback=dict(type='boolean',description='按所选动作时间轴在独立 .blend 中烘焙物件，不能和 write 同用'),
    write=dict(type='boolean',description='确认另存运动器与控制图，不覆盖输入。省略仅试算'))

KEY=PARAMS['clips']['items']['properties']['keys']['items']['properties']
PARAMS.update(
    autorig=dict(type='object',additionalProperties=False,properties=dict(
        type=dict(T,enum=['auto','humanoid','quadruped','bird','segmented']),ik=dict(type='boolean'),
        pose=dict(T,enum=['tpose','apose','detected','standing','spread','straight']),
        ids=dict(type='array',items=T,minItems=1,maxItems=512,uniqueItems=True))),
    auto_keys=rows(dict(KEY,slot=dict(type='integer',minimum=0,maximum=4)),'slot id t',50000),
    paths=rows(dict(id=T,slot=dict(type='integer',minimum=0,maximum=4),direction=V,
        velocity=dict(type='number',exclusiveMinimum=0,maximum=1e5),face=dict(type='boolean'),
        points=dict(type='array',items=V,minItems=2,maxItems=4000)),'slot id',256),
    retarget=dict(type='object',additionalProperties=False,required=['file'],properties=dict(
        file=dict(type='string',minLength=1),clip=dict(type='integer',minimum=0),name=T,
        rootMotion=dict(T,enum=['keep','inPlace','none']),ik=dict(type='boolean'),scaleToHeight=dict(type='boolean'),
        tolerance=dict(T,enum=['low','normal','high','none']),
        mapping=rows(dict(id=T,source=T,role=T),'id source'))),
    save_project=dict(type='boolean',description='按当前骨架、曲线和动作另存独立参数工程，保留输入指纹'),
    project_path=dict(type='string',minLength=1,description='打开工坊动作工程。可核对同一 GIA 或省略 path 从内嵌原件恢复到工作区新文件。preview_only 时不另存'))
EDITABLE=set(PARAMS)-{'path','playback','write','times','save_project','project_path'}
PARAMS.update(
    project_format=dict(T,enum=['animator','qx-motion-1'],description='animator 调本机原编辑器；未指定时自动识别工程。旧版参数工程保留原行为'),
    project_name=dict(T,description='原版工程内部名称'),
    project_path=dict(type='string',minLength=1,description='原版 .animator.json 或工坊 qx-motion-1 工程。输入文件不覆盖'),
    save_project=dict(type='boolean',description='另存独立工程。project_format=animator 保留上游完整工程，其他沿用旧参数格式'),
    timeline=rows(dict(op=dict(T,description='原版 Editor 方法名或 timeline.*、graph.*。用 list_commands 取完整名单。'
        '节点可用 deleteNodes、renameNode、setNodeProps、setNodeHidden。'
        '显示可用 addDisplayPart、duplicateDisplayParts、deleteDisplayParts、moveDisplayPart、renameDisplayPart、setPartTransform、setPartProps、setDisplayTransform。'
        '整体可用 scaleModel、reorientModel。applyPathOffset、removePathOffset 返回变换。setPoseOverride、clearPoseOverrides 只改临时姿态。'),
        args=dict(type='array',items={},description='原方法的位置参数。@clip、@node:0、@guid:编号、$key、$point 在当前工程中解析。'
            '部件用所属物件下的编号或当前排序 @part:0。原版 setDisplayTransform 重设显示层，请先做再编辑部件。'
            '旋转用四元数或 {"$rotation":[0,90,0]}。临时姿态要在同一批用 insertKeyframe 落键才能保存。')),'op',50000),
    list_commands=dict(type='boolean',description='在 editing.commands 返回可用的原编辑器及时间轴命令名'),
    return_project=dict(type='boolean',description='返回完整工程 document，包含内嵌 GIA。较大工程请改用 save_project'))
