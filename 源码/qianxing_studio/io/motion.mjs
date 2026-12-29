import {registerHooks} from 'node:module'
import {pathToFileURL} from 'node:url'
import {join} from 'node:path'
// Route the original animation library's browser imports to fixed offline modules.
export async function remap(req,p,node,load,core,check) {
  const modules=new Map([
    ['three',new URL('../vendor/pascal/deps/three/build/three.module.js',import.meta.url)],
    ['three/addons/loaders/BVHLoader.js',new URL('bvh.mjs',import.meta.url)],
    ['three/addons/loaders/GLTFLoader.js',pathToFileURL(join(core,'loaders/GLTFLoader.js'))]
  ])
  registerHooks({resolve(spec,ctx,next){return modules.has(spec)?{shortCircuit:true,url:modules.get(spec).href}:next(spec,ctx)}})
  const {loadAnimationData,formatOf,FORMATS}=await load('retarget/anim-import')
  const {autoMap,ROLES}=await load('retarget/bone-map')
  const {retargetClip,validateRetarget}=await load('retarget/retarget')
  const format=formatOf(req.filename),bytes=Buffer.from(req.motion,'base64')
  let data=FORMATS[format].binary?bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.length):bytes.toString('utf8')
  if(format==='gltf'||format==='glb'){
    const info=JSON.parse(format==='gltf'?data:bytes.subarray(20,20+bytes.readUInt32LE(12)).toString('utf8'))
    for(const b of [...info.buffers||[],...info.images||[]])check(!b.uri||/^data:/i.test(b.uri),'只读内嵌资源')
    globalThis.self=globalThis
    globalThis.ProgressEvent??=class extends Event{constructor(name,args){super(name);Object.assign(this,args)}}
    const safeFetch=globalThis.fetch
    globalThis.fetch=(r,...rest)=>{check(/^data:/i.test(r.url||String(r)),'禁止外部资源');return safeFetch(r,...rest)}
  }
  const src=await loadAnimationData(data,req.filename)
  const opt=req.retarget,clip=src.clips[opt.clip??0]
  check(clip?.tracks.size&&clip.duration>0&&clip.duration<=3600,'找不到指定动作或没有骨骼轨道')
  const targets=p.nodes.filter(n=>n.type==='bone')
  const {mapping,roles}=autoMap(src.bones,targets,{humanoidMap:src.humanoidMap})
  for(const m of opt.mapping||[]){
    const id=node(m.id),found=src.bones.filter(b=>b.name===m.source)
    check(targets.some(b=>b.id===id)&&found.length===1,'需要唯一对应的来源和目标骨骼')
    mapping[id]=found[0].index
    if(m.role){check(ROLES.includes(m.role),'未知骨骼用途');roles[id]=m.role}
  }
  check(Object.keys(mapping).length,'没有匹配骨骼，请指定 mapping')
  const issues=validateRetarget(p,src,clip,mapping,roles)
  const result=await retargetClip(p,src,clip,mapping,roles,opt)
  check(result.stats.keysAfter>0,'未生成有效关键帧')
  check(p.exportConfig.slots.length<5,'动作槽已满')
  p.exportConfig.slots.push({name:result.clip.name,clipId:result.clip.id,outputYaw:0,compress:false})
  return {mapping,roles,issues,warnings:result.warnings,stats:result.stats,clips:src.clips.map(c=>c.name)}
}
