// 本机 Miliastra Animator 的固定离线入口。只读标准输入内的数据，不加载用户指定的模块。
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
const core=process.argv[2]
const load=n=>import(pathToFileURL(join(core,'js',n+'.js')))
const {importGia}=await load('gia/gia-import')
const {exportGia,exportSlots}=await load('gia/gia-export')
const {createClip,insertKey}=await load('anim/clips')
const {createNode,reparent,setWorldTransform}=await load('scene/scene')
const {createConstraint,constraintIssues}=await load('anim/ik')
const {evaluatePose}=await load('anim/evaluate')
const {quat,v3}=await load('core/math')
let raw=[]
for await(const buf of process.stdin)raw.push(buf)
const req=JSON.parse(Buffer.concat(raw).toString('utf8'))
let src=new Uint8Array(Buffer.from(req.data,'base64'))
function check(v,why){if(!v)throw Error(why)}
let editor,editorTools,p,info,editing
const loadEditor=n=>import(pathToFileURL(join(process.argv[3],'js',n+'.js')))
if(req.animator){
  editorTools=await import('./animator_project.mjs')
  editor=await editorTools.openEditor(loadEditor,req,src)
  p=editor.project
  src=editor.giaBytes||src
  info=editor.importInfo || {objects:p.nodes.filter(n=>n.type==='object').length,graphs:[],controllerFound:null}
}else{
  const opened=importGia(src)
  p=opened.project
  info=opened.info
  check(info.headerOk&&info.objects,'原文件无有效主物件')
}
function localInput(project){
  for(const clip of project.clips)for(const n of project.nodes){
    for(const key of clip.tracks[n.id]?.pos||[])
      key.v=v3.add(n.pos,quat.rotate(n.rot,v3.sub(key.v,n.pos)))
  }
}
if(req.input_frame==='local')localInput(p)
const summary=({project,info})=>({objects:info.objects,graphs:info.graphs,controller:info.controllerFound,clips:project.clips.map(c=>({name:c.name,duration:c.duration,loop:c.loop,tracks:c.tracks}))})
const source=structuredClone(summary({project:p,info}))
const aliases=new Map(p.nodes.map(n=>[String(n.guid),n.id]))
if(editor)for(const n of p.nodes)aliases.set(n.id,n.id)
function node(k){check(aliases.has(k),'未找到节点 '+k);return aliases.get(k)}
let rigInfo
if(req.autorig){
  const {proposeRig,applyRig,BASE_POSES}=await load('rig/autorig')
  const opt=req.autorig
  const proposal=proposeRig(p,{...opt,objectIds:opt.ids?.map(node)})
  check(proposal.bones.length,'无法根据当前物件生成骨架')
  if(opt.pose)check(BASE_POSES[proposal.type]?.includes(opt.pose),'预设姿态与骨架类型不符')
  const added=applyRig(p,proposal,{createNode,reparent,createConstraint,setWorldTransform})
  const names={}
  for(const n of p.nodes.filter(n=>n.type!=='object')){
    const name=aliases.has(n.name)?n.id:n.name
    aliases.set(name,n.id)
    names[name]=n.id
  }
  rigInfo={names,added,type:proposal.type,confidence:proposal.confidence,unassigned:proposal.unassigned,notes:proposal.notes}
}
for (const a of req.rig||[]){
  check(!aliases.has(a.id),'重复节点 '+a.id)
  const n=createNode(p,a.type,{name:a.id,parent:a.parent?node(a.parent):null,pos:a.pos,rot:quat.fromEulerDeg(a.rot||[0,0,0]),length:a.length})
  aliases.set(a.id,n.id)
}
for(const a of req.parents||[])check(reparent(p,node(a.id),node(a.parent)),'不能循环挂接')
for(const a of req.ik||[]){
  const b=node(a.bone)
  check(p.nodes.find(n=>n.id===b).type==='bone','逆向运动需要骨骼')
  const constraint=createConstraint(p,b,node(a.target),{poleId:a.pole?node(a.pole):null,chainLength:a.chain||2})
  const issues=constraintIssues(p,constraint)
  check(!issues.length,'逆向运动约束无效 '+issues.join(','))
  constraint.influence=a.influence??1
  constraint.iterations=a.iterations??12
}
if(req.clips?.length){
  p.exportConfig.slots=[]
  const names=new Set()
  for(const a of req.clips){
    a.name=a.name.trim()
    check(a.name,'动作名不能为空')
    check(!names.has(a.name),'动作名重复')
    names.add(a.name)
    const clip=createClip(p,a.name,a.duration)
    clip.loop=a.loop??true
    for(const key of a.keys){
      check(key.t<=a.duration&&(key.pos||key.rot),'关键帧超时或缺少变换')
      const id=node(key.id)
      if(key.pos)insertKey(clip,id,'pos',key.t,key.pos,key.interp,null,key.pos_tangent)
      if(key.rot)insertKey(clip,id,'rot',key.t,quat.fromEulerDeg(key.rot),key.interp,key.rot,key.rot_tangent)
    }
    p.exportConfig.slots.push({name:a.name,clipId:clip.id,outputYaw:a.yaw||0,compress:a.compress??false})
  }
}
let retarget
if(req.retarget){
  const {remap}=await import('./motion.mjs')
  retarget=await remap(req,p,node,load,core,check)
}
function editable(slot){
  const id=exportSlots(p)[slot]?.clipId
  const clip=p.clips.find(c=>c.id===id)
  check(clip,'未找到要编辑的动作槽')
  return clip
}
for(const a of req.paths||[]){
  const {createWaypath,bakeWaypathKeys}=await load('anim/waypath')
  const clip=editable(a.slot),id=node(a.id)
  check(Boolean(a.points)!==Boolean(a.direction),'路径请单选折线或方向')
  p.waypaths??=[]
  const wp=createWaypath(p,a.points?'manual':'direction')
  Object.assign(wp,{duration:clip.duration,faceDirection:!!a.face,loop:clip.loop})
  if(a.points){
    check(a.points.slice(1).every((v,i)=>v3.dist(v,a.points[i])>1e-7),'相邻路径点不能重合')
    wp.points=a.points
  }else{
    check(Math.hypot(...a.direction)>1e-7,'方向不能为零')
    wp.direction=a.direction;wp.velocity=a.velocity??1
  }
  if(clip.tracks[id]){clip.tracks[id].pos=[];if(a.face)clip.tracks[id].rot=[]}
  const base=p.nodes.find(n=>n.id===id).pos
  for(const k of bakeWaypathKeys(wp)){
    insertKey(clip,id,'pos',k.t,a.points?k.pos:v3.add(base,k.pos))
    if(a.face)insertKey(clip,id,'rot',k.t,k.rot)
  }
}
for(const k of req.auto_keys||[]){
  const clip=editable(k.slot),id=node(k.id)
  check(k.t<=clip.duration&&(k.pos||k.rot),'自动关键帧时间或变换无效')
  if(k.pos)insertKey(clip,id,'pos',k.t,k.pos,k.interp,null,k.pos_tangent)
  if(k.rot)insertKey(clip,id,'rot',k.t,quat.fromEulerDeg(k.rot),k.interp,k.rot,k.rot_tangent)
}
if(!req.document||req.precision!==undefined)p.exportConfig.precision=req.precision||'normal'
if(!req.document||req.initial!==undefined)p.exportConfig.initialSlot=req.initial??0
if(!req.document||req.frame)p.settings.relativeFrame=req.frame||'world'
if(editor){
  editing=await editorTools.timeline(editor,req,loadEditor)
  p=editor.project
}
const slots=exportSlots(p)
const ix=p.exportConfig.initialSlot??0
if(!editor||req.write||req.playback||req.times?.length)check(!ix||ix<slots.length,'起始动作序号超过动作数')
const nodes=p.nodes.map(({guid,name,pos,rot,id,type,parent})=>({guid,name,pos,rot,id,type,parent}))
const result={nodes,source,retarget,rigInfo,slots:slots.map(s=>({name:s.name,clipId:s.clipId})),poses:[]}
if(editor){
  result.editing=editing
  result.project_format='animator'
  result.project_name=editor.projectName
  result.active_clips=p.clips.map(c=>({id:c.id,name:c.name,duration:c.duration,playhead:c.playhead,loop:c.loop}))
  if(req.save_project||req.return_project)result.document=editorTools.saveDocument(editor,req.document)
}
let times=req.times||[]
if(req.playback){
  const clip=p.clips.find(c=>c.id===slots[ix]?.clipId)
  check(clip&&clip.duration>0,'请先指定有效动作')
  const fps=editor?editor.fps:24
  const frames=Math.ceil(clip.duration*fps)
  check(frames<=86400 && (frames+1)*p.nodes.length<=200000,'动作采样太大，请分段或拆组')
  times=Array.from({length:frames+1},(_,i)=>Math.min(clip.duration,i/fps))
  result.timeline={name:clip.name,fps,duration:clip.duration,loop:clip.loop}
}
for(const time of times){
  const {world}=evaluatePose(p,slots[ix]?.clipId,time)
  result.poses.push({time,world:Object.fromEntries(world)})
}
if(req.write){
  check(src.length,'工程内没有 GIA，无法另存游戏运动器')
  check(slots.length,'没有要导出的动作')
  const {bytes,report}=exportGia(p,src)
  check(report.devices,'没有产生运动器，请检查关键帧和绑定')
  const again=importGia(bytes)
  check(again.info.headerOk&&again.info.objects===info.objects&&again.info.controllerFound&&again.info.graphs.length,'回读缺少物件、动作控制器或节点图')
  if(p.settings.relativeFrame==='local')localInput(again.project)
  result.readback=summary(again)
  result.report=report
  result.data=Buffer.from(bytes).toString('base64')
}
process.stdout.write(JSON.stringify(result))
