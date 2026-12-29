// Interverse/miliastra-animator 的本机接口。直接调用原 Editor，不收执行代码、模块路径或网址。
// 上游未发现分发许可，原仓库和原文件都不进入工坊源码或发行包。
const commands=new Set('createClip deleteClip renameClip duplicateClip setActiveClip setClipProps setClipRootMotion setWorldLocked setTime frameOf timeOfFrame stepFrames play pause togglePlay tick setTimeDisplay select selectAll deselectAll setActive setSetting setSnap setNodeLocal setNodeWorld currentLocal rotationDiagnostics channelKeyed hasKeyAt toggleAutoKey insertKeyframe keyExists selectKeys deleteSelectedKeys moveSelectedKeys copySelectedKeys pasteKeys duplicateSelectedKeys setKeyInterpolation selectCurvePoints isPointSelected selectedPoints keyOf ensureEulerTrack moveCurvePoints setPointValue setPointTime setPointTangent setKeyHandles flattenTangents pointSlopes simplifyCurves setGraphUI beginKeyDrag restoreKeyDrag updateKeyDrag endKeyDrag setRotateMode setCorrection resetCorrection resetTransform freezeTransform unfreezeTransform addConstraint addPoleFor updateConstraint removeConstraint addWaypath updateWaypath removeWaypath setActiveWaypath setPathPoint addPathPoint removePathPoint selectPathPoint bakeWaypath simplifyWaypath addSlot updateSlot removeSlot moveSlot setExportOption setSlotCompression validate undo redo'.split(' '))
const displayOps=new Set(['addDisplayPart','duplicateDisplayParts','deleteDisplayParts','moveDisplayPart',
  'renameDisplayPart','setPartTransform','setPartProps','setDisplayTransform'])
const modelOps=new Set(['deleteNodes','renameNode','setNodeProps','setNodeHidden',...displayOps,
  'scaleModel','reorientModel','applyPathOffset','removePathOffset','setPoseOverride','clearPoseOverrides'])
for(const op of modelOps)commands.add(op)
const protectedKeys=new Set(['__proto__','constructor','prototype'])
function requireValue(value,message){if(!value)throw new Error(message)}
function plain(value){
  return JSON.parse(JSON.stringify(value,(_k,v)=>{
    if (v instanceof Set || v instanceof Map) return [...v]
    if (typeof v==='number'&&!Number.isFinite(v))throw new Error('动作数据包含非有限数')
    return v
  }))
}

// 只在连接入口检查参数并解析引用。编辑、撤销、选中部件、临时姿态都交给同一份原 Editor。
function modelArgs(ed,op,args,partKinds){
  const [a,b,c,d]=args
  const node=id=>ed.project.nodes.find(n=>n.id===id)
  const record=v=>v && typeof v==='object' && !Array.isArray(v)
  const vec=(v,n=3)=>Array.isArray(v) && v.length===n && v.every(Number.isFinite)
  const world=v=>record(v) && vec(v.pos) && vec(v.rot,4)
  const channel=v=>v==='pos'||v==='rot'
  if(op==='deleteNodes'||op==='clearPoseOverrides'){
    if(op==='deleteNodes'||a!=null)requireValue(Array.isArray(a)&&a.every(node),'请传入有效节点编号数组')
    if(op==='clearPoseOverrides'&&b!=null)requireValue(Array.isArray(b)&&b.every(channel),'通道数组只接受 pos、rot')
    return
  }
  if(op==='applyPathOffset'||op==='removePathOffset'){
    requireValue(world(a) && (b==null || (world(b)&&vec(b.pivot))),'姿态需要 pos 和四元数 rot，路径偏移还要 pivot')
    return
  }
  if(op==='scaleModel'){requireValue(Number.isFinite(a),'缩放倍数需要数字');return}
  if(op==='reorientModel'){requireValue(vec(a,4),'整体转向需要四元数或 $rotation');return}
  const owner=node(a)
  requireValue(owner,'没有这个节点')
  if(op==='setNodeProps')requireValue(record(b),'请填写节点属性对象')
  if(op==='setNodeHidden')requireValue(typeof b==='boolean','隐藏状态请填 true 或 false')
  if(op==='setPoseOverride'){
    requireValue(channel(b)&&vec(c,b==='pos'?3:4)&&(d==null||vec(d)),'需要 pos 三维位置或 rot 四元数，可附加三维欧拉角')
  }
  if(op==='renameNode'||op==='renameDisplayPart')requireValue(typeof (op==='renameNode'?b:c)==='string','名称需要文本')
  if(!displayOps.has(op))return
  requireValue(owner.type==='object','只有物件能编辑显示部件')
  if(op==='addDisplayPart'){
    requireValue(partKinds.includes(b),'部件形状可选 '+partKinds.join('、'))
    return
  }
  if(op==='setDisplayTransform'||op==='setPartTransform'){
    const patch=op==='setDisplayTransform'?b:c
    requireValue(record(patch)&&(patch.pos==null||vec(patch.pos))&&(patch.rot==null||vec(patch.rot,4))&&
      (patch.scale==null||vec(patch.scale)),'pos、scale 需要三个数，rot 需要四元数或 $rotation')
    if(op==='setDisplayTransform')return
  }
  if(op==='setPartProps')requireValue(record(c),'请填写部件属性对象')
  if(op==='moveDisplayPart')requireValue(Number.isInteger(c),'移动部件请用整数方向')
  // 编号属于某个物件。每一步重新读原编辑器的当前顺序，复制和删除不传列表时沿用原选区。
  const multi=op==='duplicateDisplayParts'||op==='deleteDisplayParts'
  if(multi&&b==null)return
  const ids=ed.displayParts(a).map(p=>p.id)
  const part=value=>{
    const found=typeof value==='string'&&/^@part:(\d+)$/.exec(value)
    const id=found?ids[Number(found[1])]:value
    requireValue(ids.includes(id),'此物件没有部件 '+value)
    return id
  }
  if(multi)requireValue(Array.isArray(b),'请传入部件编号数组，或省略以使用选中部件')
  args[1]=multi?b.map(part):part(b)
}

export async function openEditor(load,request,bytes){
  const {Editor}=await load('ui/editor')
  const ed=new Editor()
  // 原浏览器把自动恢复写进 IndexedDB。后台不触碰浏览器数据库，显式另存用 projectFileJSON。
  ed.scheduleSave=()=>{}
  if(request.document){
    const raw=request.document
    requireValue(raw.app==='miliastra-animator' && raw.version===1,'需要 Miliastra Animator 1 工程')
    ed.openProjectFile(JSON.stringify(raw))
    if(!ed.giaBytes && bytes?.length)ed.giaBytes=bytes
  }else{
    requireValue(ed.importGia(bytes,request.filename_gia),'原动画器无法打开这个 GIA')
  }
  if(request.project_name!==undefined)ed.projectName=request.project_name
  return ed
}

export function saveDocument(ed,raw){
  const doc=JSON.parse(ed.projectFileJSON())
  // UI 读取器只认识本版本的字段。保留第三方与后续版本在容器中增加的信息。
  if(!raw)return doc
  const ui={...raw.ui,...doc.ui,graph:{...raw.ui?.graph,...doc.ui?.graph}}
  return {...raw,...doc,ui}
}

export async function timeline(ed,request,load){
  const {activeClip,allKeys,keyRef,INTERPOLATIONS}=await load('anim/clips')
  const {pointRef,HANDLE_MODES}=await load('anim/curves')
  const {quat}=await load('core/math')
  const {PART_KINDS}=await load('scene/display-parts')
  const {makeView,VIEW_COMMANDS}=await import('./animator_view.mjs')
  const views=new Set(VIEW_COMMANDS)
  const events=[]
  let view=null
  function ref(value){
    if(Array.isArray(value))return value.map(ref)
    if(value && typeof value==='object'){
      for(const k of Object.keys(value))requireValue(!protectedKeys.has(k),'不支持该字段')
      const names=Object.keys(value)
      if(names.length===1 && names[0]==='$key')return keyRef(...ref(value.$key))
      if(names.length===1 && names[0]==='$point')return pointRef(...ref(value.$point))
      if(names.length===1 && names[0]==='$rotation')return quat.fromEulerDeg(value.$rotation)
      return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,ref(v)]))
    }
    if(value==='@clip')return activeClip(ed.project)?.id??null
    if(value==='@selection')return [...ed.selection]
    if(value==='@keys')return [...ed.selectedKeys]
    if(value==='@time')return ed.time
    if(typeof value==='string'){
      const found=/^@(node|clip|waypath|constraint|guid):(\d+)$/.exec(value)
      if(found){
        const [_,kind,key]=found
        const n=kind==='guid'?ed.project.nodes.find(x=>String(x.guid)===key):ed.project[kind+'s']?.[Number(key)]
        requireValue(n,'找不到 '+value)
        return n.id
      }
    }
    return value
  }
  const ensureClip=new Set(['deleteClip','renameClip','duplicateClip','setActiveClip','setClipProps','setClipRootMotion','addSlot'])
  const localOps=new Set(['setNodeLocal','setNodeWorld','currentLocal','rotationDiagnostics','hasKeyAt','channelKeyed',
    'ensureEulerTrack','addConstraint','setActive','setCorrection','resetCorrection'])
  ed.history.reset(ed.snapshotState())
  for(const [i,event] of (request.timeline||[]).entries()){
    const op=event.op
    try{
      const args=ref(event.args??[])
      requireValue(Array.isArray(args),'args 应为原方法的位置参数列表')
      let result
      if(views.has(op)){
        if(!view)view=await makeView(ed,load)
        result=await view(op,args)
      }else{
        requireValue(commands.has(op) && typeof ed[op]==='function','没有这项时间轴操作 '+op)
        if(modelOps.has(op))modelArgs(ed,op,args,PART_KINDS)
        if(ensureClip.has(op))requireValue(ed.project.clips.some(c=>c.id===args[0]),'没有这个动作')
        if(localOps.has(op))requireValue(ed.project.nodes.some(n=>n.id===args[0]),'没有这个节点')
        if(op==='setClipProps' && args[1]?.duration!=null)requireValue(args[1].duration>0,'时长必须为正')
        if(op==='setKeyInterpolation')requireValue(INTERPOLATIONS.includes(args[0]),'不存在的插值类型')
        if(op==='setKeyHandles')requireValue(HANDLE_MODES.includes(args[0]),'不存在的切线类型')
        if(op==='setSetting')requireValue(typeof args[0]==='string'&&!protectedKeys.has(args[0]),'无效设置名')
        if(op==='setGraphUI'){
          for(const k of ['hidden','collapsed'])if(k in args[0])args[0][k]=new Set(args[0][k])
        }
        if(op==='insertKeyframe'){
          const ids=args[0]||[...ed.selection]
          requireValue(activeClip(ed.project)&&ids.length&&ids.every(id=>ed.project.nodes.some(n=>n.id===id)),'需要活动动作和有效节点')
        }
        if(op==='setNodeLocal' && args[1]?.rotE && !args[1].rot)args[1].rot=quat.fromEulerDeg(args[1].rotE)
        result=await ed[op](...args)
      }
      events.push(result==null?{op}:{op,result:plain(result)})
    }catch(e){throw new Error('第 '+(i+1)+' 步 '+op+' · '+e.message)}
  }
  const clip=activeClip(ed.project)
  const keys=clip?allKeys(clip).map(k=>keyRef(k.nodeId,k.channel,k.t)):[]
  return plain({events,time:ed.time,fps:ed.fps,frame:ed.frameOf(ed.time),timeDisplay:ed.timeDisplay,playing:ed.playing,
    activeClip:clip?.id,activeNode:ed.active,selection:[...ed.selection],selectedKeys:[...ed.selectedKeys],keys,
    selectedPoints:ed.selectedPoints(),autoKey:ed.project.settings.autoKey,ui:ed.outlinerState(),
    commands:request.list_commands?[...commands,...views]:undefined})
}
